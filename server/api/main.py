"""HTTP API (PRD 시스템 구조 > 서버 API). 앱은 이 서버만 부르고, 외부 API 키는 서버에만 있다.

    cd server
    ..\\.venv\\Scripts\\python -m uvicorn api.main:app --host 0.0.0.0 --port 8000

- GET  /health
- GET  /places?q=명동         F1 장소 검색 (DB 역 이름 + 카카오 로컬)
- POST /plans                 F3~F6 후보 목록·비교 기준·플랜 B·귀가 마감
- POST /plans/{id}/replan     F8 '자리 없어요' → 다음 플랜 B 확정, 귀가 마감 다시 계산 (대중교통 API를 부르지 않는다)
- GET  /parking/{lot_id}      주차장 상세 (요금·운영시간·데이터 기준일)

/health 말고는 모두 앱 토큰(X-App-Token)과 호출 제한을 거친다 (api/guard.py).
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

import config
from adapters import kakao
from adapters.cache import ResponseCache
from adapters.http import ExternalApiError
from adapters.usage import DailyUsage
from engine import ranking
from engine.models import Point
from engine.timeutil import day_type
from service.gateway import Gateway, LiveGateway
from service.plan_store import PlanStore
from service.planner import Planner, PlanRequest

from .guard import guard
from .serialize import lot_out, plan_out, replan_out

log = logging.getLogger("uvicorn.error")  # uvicorn 기본 설정에서 INFO가 보이는 로거
KST = timezone(timedelta(hours=9))
PLANS = PlanStore()  # POST /plans 결과 → replan (서버 메모리, 12시간)


# ---------- 의존성 (테스트에서 get_backend를 가짜로 바꾼다) ----------
def kakao_places(q: str) -> list[tuple[str, Point, str]]:
    return kakao.parse_keyword(kakao.fetch_keyword(q))


@dataclass
class Backend:
    repo: Any
    gateway: Gateway
    search_places: Callable[[str], list[tuple[str, Point, str]]] = kakao_places
    clock: Callable[[], datetime] = datetime.now
    cache: ResponseCache | None = field(default=None)
    plans: PlanStore = field(default_factory=lambda: PLANS)


def get_backend() -> Iterator[Backend]:
    from db import connect
    from service.repo import Repo
    from service.timetables import DbTimetables

    with connect() as conn:
        usage = DailyUsage(conn)
        cache = ResponseCache(conn, usage=usage)

        def search_places(q: str) -> list[tuple[str, Point, str]]:
            usage.take("kakao_local")
            return kakao_places(q)

        yield Backend(repo=Repo(conn), gateway=LiveGateway(cache, DbTimetables(conn)), cache=cache,
                      search_places=search_places)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not config.APP_TOKEN:
        log.warning("APP_TOKEN이 없어 인증 없이 실행합니다. 공개 주소로 열지 마세요.")
    try:
        from db import connect, init_schema

        with connect() as conn:
            init_schema(conn)
    except Exception as e:  # DB가 없어도 /health는 응답하게 둔다
        log.warning("DB 스키마 확인 실패: %s", e)
    yield


# 토큰을 쓰는 공개 서버에서는 API 문서 화면을 닫는다
app = FastAPI(title="환승주차 길찾기 API", version="0.4.0", lifespan=lifespan,
              **({"docs_url": None, "redoc_url": None, "openapi_url": None} if config.APP_TOKEN else {}))


# ---------- 입력 ----------
class PlaceIn(BaseModel):
    label: str = Field("", max_length=100)
    lat: float = Field(ge=33.0, le=39.0)  # 국내 (제주 제외는 데이터 쪽에서)
    lng: float = Field(ge=124.0, le=132.0)


class PlanIn(BaseModel):
    origin: PlaceIn
    dest: PlaceIn
    depart_at: datetime | None = Field(None, description="없으면 지금 출발")
    return_at: datetime | None = Field(None, description="귀가 예정 시각 (도착지에서 떠나는 시각)")
    stay_min: int | None = Field(None, ge=10, le=3 * 24 * 60, description="도착지에서 머무는 시간(분). return_at과 함께 쓰지 않는다")
    km_per_l: float = Field(config.DEFAULT_KM_PER_L, gt=0, le=60)
    fuel: Literal["gasoline", "diesel", "lpg"] = config.DEFAULT_FUEL
    order: Literal["fast", "cheap"] = ranking.FAST
    holiday: bool = False


class ReplanIn(BaseModel):
    rank: int = Field(ge=1, le=20, description="자리 없어요를 누른 후보의 순위 (POST /plans 응답의 rank)")
    full_lot_ids: list[str] = Field(min_length=1, max_length=20,
                                    description="자리 없던 주차장 ID, 확인한 순서대로 (마지막이 지금 위치)")


def to_kst_naive(t: datetime | None) -> datetime | None:
    """엔진은 한국 시간 naive datetime을 쓴다. 시간대가 붙어 오면 한국 시간으로 바꾼다."""
    if t is None:
        return None
    if t.tzinfo is not None:
        t = t.astimezone(KST).replace(tzinfo=None)
    return t.replace(second=0, microsecond=0)


# ---------- 라우트 ----------
@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/places", dependencies=[Depends(guard("places"))])
def places(q: str = Query(min_length=1, max_length=50), be: Backend = Depends(get_backend)) -> dict:
    items: list[dict] = []
    for name, line, p in be.repo.search_stations(q):
        label = name if name.endswith("역") else f"{name}역"
        items.append({"name": label, "address": line, "lat": p.lat, "lng": p.lng, "kind": "station"})
    notice = None
    try:
        for name, p, addr in be.search_places(q):
            items.append({"name": name, "address": addr, "lat": p.lat, "lng": p.lng, "kind": "place"})
    except (ExternalApiError, RuntimeError) as e:
        log.warning("장소 검색 실패: %s", e)
        notice = "장소 검색(카카오 로컬)을 쓸 수 없어 역 이름만 찾았어요."
    return {"items": items, "notice": notice}


@app.post("/plans", dependencies=[Depends(guard("plans"))])
def plans(body: PlanIn, be: Backend = Depends(get_backend)) -> dict:
    now = be.clock()
    depart, ret = to_kst_naive(body.depart_at), to_kst_naive(body.return_at)
    if depart and depart < now - timedelta(minutes=10):
        raise HTTPException(400, "출발 시각이 이미 지났어요.")
    if ret and ret <= (depart or now):
        raise HTTPException(400, "귀가 예정 시각이 출발 시각보다 뒤여야 해요.")
    if ret and body.stay_min is not None:
        raise HTTPException(400, "머무는 시간과 귀가 예정 시각은 하나만 넣어 주세요.")
    req = PlanRequest(
        origin=Point(body.origin.lat, body.origin.lng), dest=Point(body.dest.lat, body.dest.lng),
        origin_label=body.origin.label or "출발지", dest_label=body.dest.label or "도착지",
        depart_at=depart, return_at=ret, stay_min=body.stay_min, km_per_l=body.km_per_l, fuel=body.fuel, order=body.order,
        holiday=body.holiday,
    )
    planner = Planner(be.repo, be.gateway, now=now)
    try:
        result = planner.plan(req)
    except ExternalApiError as e:
        raise HTTPException(502, f"외부 경로 서비스 오류: {e}") from e
    except RuntimeError as e:  # .env 키 없음 등 서버 설정 문제
        raise HTTPException(503, str(e)) from e
    if be.cache is not None:
        log.info("plan %s → %s: 외부 호출 %d건 · 캐시 %d건", req.origin_label, req.dest_label,
                 be.cache.misses, be.cache.hits)
    if result.quota_exceeded:
        log.warning("대중교통 일일 한도 초과(카카오·TMAP): 캐시된 경로만 계산함")
    return plan_out(result, be.plans.put(planner))


@app.post("/plans/{plan_id}/replan", dependencies=[Depends(guard("light"))])
def replan(plan_id: str, body: ReplanIn, be: Backend = Depends(get_backend)) -> dict:
    planner = be.plans.get(plan_id)
    if planner is None:
        raise HTTPException(404, "저장된 계획이 없어요 (서버를 다시 켰거나 12시간이 지났어요).")
    planner.repo, planner.gw = be.repo, be.gateway  # 계획 때의 DB 연결은 닫혔다
    try:
        rp = planner.replan(body.rank, body.full_lot_ids, now=be.clock())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except ExternalApiError as e:
        raise HTTPException(502, f"외부 경로 서비스 오류: {e}") from e
    return replan_out(rp, plan_id, body.rank, planner.req, planner.dt)


@app.get("/parking/{lot_id}", dependencies=[Depends(guard("light"))])
def parking(lot_id: str, be: Backend = Depends(get_backend)) -> dict:
    found = be.repo.lot_detail(lot_id)
    if not found:
        raise HTTPException(404, "주차장을 찾지 못했어요.")
    lot, address = found
    now = be.clock()
    out = lot_out(lot, day_type(now.date()))
    out.pop("walk_m"), out.pop("walk_min")
    h = lot.hours
    out.update({
        "address": address,
        "hours": {"weekday": [h.weekday_open, h.weekday_close], "saturday": [h.saturday_open, h.saturday_close],
                  "holiday": [h.holiday_open, h.holiday_close]},
        "transfer_fee_note": lot.fee.transfer_fee_note,
    })
    return out
