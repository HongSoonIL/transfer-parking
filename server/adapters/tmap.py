"""TMAP 대중교통 API (SK open API).

- POST /transit/routes: 대중교통 경로 최대 10개. searchDttm(yyyymmddhhmi)으로 검색 시각을 넘길 수 있다.
- 소요시간(sectionTime·totalTime)은 초이고 대기 시간이 들어 있지 않다. 배차 간격·탑승 시각은 주지 않는다.
- 약관: 받은 결과를 저장 후 24시간 넘게 쓸 수 없다 (캐시 TTL은 config.CACHE_TTL_TRANSIT_H).
- 무료는 하루 10건, 종량제는 건당 0.88원. 실패해도 한도가 줄 수 있어 다시 시도하지 않는다.
  한도를 넘으면 그날(한국 날짜)은 더 부르지 않고 QuotaExceededError를 낸다 (캐시된 경로는 계속 쓴다).
"""

from datetime import date, datetime, timedelta, timezone

import config
from config import env
from engine.lines import canonical_line
from engine.models import Point, TransitPath, TransitStep

from .http import ExternalApiError, post_json

URL = "https://apis.openapi.sk.com/transit/routes"

SUBWAY_ONLY_PATH_TYPE = 1  # pathType 1 지하철, 2 버스, 3 버스+지하철, 4 고속·시외, 5 기차, 6 항공, 7 해운
NO_ROUTE_CODES = {11, 12, 13, 14}  # 근거리, 출발·도착 정류장 매핑 실패, 경로 없음


KST = timezone(timedelta(hours=9))
QUOTA_MESSAGE = "오늘 TMAP 대중교통 조회 한도를 다 썼어요"


class NoRouteError(ExternalApiError):
    """경로 없음 (출발·도착이 너무 가깝거나 대중교통이 닿지 않음)."""


class QuotaExceededError(ExternalApiError):
    """일일 호출 한도 초과. 실패한 호출도 한도를 쓸 수 있어 그날은 더 부르지 않는다."""


_quota_hit_on: date | None = None  # 한도를 넘은 날 (한국 날짜). 프로세스가 살아 있는 동안 기억한다


def _today() -> date:
    return datetime.now(KST).date()


def quota_exhausted() -> bool:
    return _quota_hit_on == _today()


def fetch_routes(start: Point, end: Point, search_at: datetime | None) -> dict:
    global _quota_hit_on
    if quota_exhausted():
        raise QuotaExceededError(QUOTA_MESSAGE)
    key = env("TMAP_APP_KEY")
    body = {"startX": f"{start.lng}", "startY": f"{start.lat}", "endX": f"{end.lng}", "endY": f"{end.lat}",
            "count": 10, "lang": 0, "format": "json"}
    if search_at is not None:
        body["searchDttm"] = search_at.strftime("%Y%m%d%H%M")
    try:
        raw = post_json(URL, body=body, secret=key,
                        headers={"appKey": key, "accept": "application/json", "content-type": "application/json"})
    except ExternalApiError as e:
        msg = str(e)
        if "HTTP 429" in msg or "QUOTA" in msg.upper() or "LIMIT" in msg.upper():
            _quota_hit_on = _today()
            raise QuotaExceededError(QUOTA_MESSAGE) from e
        if "HTTP 400" in msg and '"code"' in msg:
            _raise_status(msg)
        raise
    _raise_result(raw)
    return raw


def _raise_status(msg: str) -> None:
    for code in NO_ROUTE_CODES:
        if f'"code":"{code}"' in msg.replace(" ", "") or f'"code":{code}' in msg.replace(" ", ""):
            raise NoRouteError(f"TMAP {code}: 경로 없음")


def _raise_result(raw: dict) -> None:
    """경로 없음(14)은 HTTP 200에 result.status로 온다."""
    result = raw.get("result")
    if isinstance(result, dict) and result.get("status") is not None:
        code = int(result.get("status"))
        msg = result.get("message", "")
        if code in NO_ROUTE_CODES:
            raise NoRouteError(f"TMAP {code}: {msg}")
        raise ExternalApiError(f"TMAP {code}: {msg}")


def _get(d: dict, *keys, default=None):
    """샘플 응답의 키 대소문자가 섞여 있다 (Lane/lane, Plan/plan)."""
    for k in keys:
        for kk in (k, k[:1].upper() + k[1:], k.lower()):
            if kk in d:
                return d[kk]
    return default


_KIND = {"WALK": "walk", "SUBWAY": "subway", "BUS": "bus"}


def _bus_name(route: str) -> str:
    """'간선:104' → '버스 104', '직행좌석:9710' → '버스 9710'."""
    no = route.split(":", 1)[1] if ":" in route else route
    return f"버스 {no}".strip()


def _step(leg: dict) -> TransitStep:
    mode = leg.get("mode", "WALK")
    kind = _KIND.get(mode, "other")
    minutes = float(leg.get("sectionTime") or 0) / 60
    if kind == "walk":
        return TransitStep("walk", minutes)
    route = leg.get("route") or ""
    stops = [s.get("stationName", "") for s in (_get(leg, "passStopList") or {}).get("stations", [])]
    start, end = (leg.get("start") or {}).get("name", ""), (leg.get("end") or {}).get("name", "")
    if kind == "subway":
        line = canonical_line(route)
        return TransitStep("subway", minutes, name=line or route, start=start, end=end, line=line, stops=stops)
    if kind == "bus":
        return TransitStep("bus", minutes, name=_bus_name(route), start=start, end=end, stops=stops,
                           interval_min=config.BUS_DEFAULT_INTERVAL_MIN)
    return TransitStep("other", minutes, name=route, start=start, end=end, stops=stops)


def parse_routes(raw: dict, *, subway_only: bool = False) -> list[TransitPath]:
    meta = _get(raw, "metaData") or {}
    plan = _get(meta, "plan") or {}
    paths = []
    for it in _get(plan, "itineraries", default=[]) or []:
        if subway_only and it.get("pathType") != SUBWAY_ONLY_PATH_TYPE:
            continue
        fare = ((it.get("fare") or {}).get("regular") or {}).get("totalFare") or 0
        steps = [_step(leg) for leg in it.get("legs", [])]
        if any(s.kind == "other" for s in steps):
            continue  # 고속·시외버스, 기차, 항공 등은 환승주차 경로에서 뺀다
        paths.append(TransitPath(total_min=float(it.get("totalTime") or 0) / 60, fare=int(fare), steps=steps))
    if not paths:
        raise NoRouteError("TMAP: 경로 없음")
    return paths
