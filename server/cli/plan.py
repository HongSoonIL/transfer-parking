"""2단계 검증 CLI: 출발지 → 도착지 환승주차 경로를 계산해 결과 목록을 출력한다.

    python -m cli.plan --from 37.9147,126.8410 --to 명동
    python -m cli.plan --from 37.9147,126.8410 --to 명동 --depart "2026-11-20 08:00" --return "2026-11-20 18:00"
    python -m cli.plan --from 파평면사무소 --to 명동역 --sort cheap --kmpl 10 --fuel diesel

장소는 '위도,경도', 역 이름(DB), 장소 이름(카카오 로컬, 콘솔에서 카카오맵 사용 설정 필요) 순으로 찾는다.
"""

import argparse
import dataclasses
import json
import re
import sys
from datetime import datetime

import config
from adapters import kakao
from adapters.cache import ResponseCache
from adapters.usage import DailyUsage
from adapters.http import ExternalApiError
from db import connect, init_schema
from engine import ranking
from engine.models import Baseline, Cost, Option, Point
from service.gateway import LiveGateway
from service.planner import Planner, PlanRequest, PlanResult
from service.present import DAY_LABEL as _DAY_LABEL
from service.present import FUEL_LABEL as _FUEL_LABEL
from service.present import (
    cost_missing_text, deadline_text, duration_text, fee_text, first_wait_text, hours_text, parking_basis,
)
from service.repo import Repo
from service.timetables import DbTimetables

_COORD = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
_WEEKDAY = "월화수목금토일"


def resolve_place(text: str, repo: Repo) -> tuple[str, Point]:
    m = _COORD.match(text)
    if m:
        return text.strip(), Point(float(m.group(1)), float(m.group(2)))
    found = repo.find_station(text)
    if found:
        name, p = found
        return f"{name}역" if not name.endswith("역") else name, p
    places = kakao.parse_keyword(kakao.fetch_keyword(text))
    if not places:
        raise SystemExit(f"'{text}'을(를) 찾지 못했어요. '위도,경도'로 입력해 보세요.")
    name, p, addr = places[0]
    return f"{name} ({addr})", p


def _dt(text: str | None) -> datetime | None:
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%H:%M"):
        try:
            t = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt == "%H:%M":
            today = datetime.now()
            t = today.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        return t
    raise SystemExit(f"시각 형식이 맞지 않아요: {text} (예: '2026-11-20 08:00' 또는 '18:00')")


# ---------- 출력 ----------
def hm(minutes: float | None) -> str:
    if minutes is None:
        return "-"
    m = round(minutes)
    return f"{m // 60}시간 {m % 60:02d}분" if m >= 60 else f"{m}분"


def won(amount: int | None) -> str:
    return "-" if amount is None else f"{amount:,}원"


def _fare(c: Cost) -> str:
    """'6,200원', '요금 정보 없음', '16,800원 + 시외버스 요금'."""
    if not c.transit_unknown:
        return won(c.transit)
    return f"{won(c.transit)} + {c.transit_unknown} 요금" if c.transit else "요금 정보 없음"


def _when(t: datetime) -> str:
    return f"{t:%Y-%m-%d}({_WEEKDAY[t.weekday()]}) {t:%H:%M}"


def _route(o: Option) -> str:
    rides = [s.name for s in o.transit.steps if s.kind != "walk"]
    return " → ".join(rides) or "도보"


def _baseline(b: Baseline | None, label: str) -> str:
    if b is None or b.total_min is None:
        return f"  {label:<10} 계산하지 못했어요 ({b.detail if b else ''})"
    missing = cost_missing_text(b.cost_detail.missing) if b.cost_detail else ""
    return f"  {label:<10} {hm(b.total_min)} · 왕복 {won(b.cost)}{f' ({missing})' if missing else ''}  ({b.detail})"


def _wait(o: Option) -> str:
    w = first_wait_text(o.station, o.transit.first_ride, o.first_wait_min)
    return f" ({w})" if w else ""


def render_evaluated(r: PlanResult) -> str:
    shown = {id(o) for o in r.options}
    dominated = set(r.dominated)
    out = [f"정밀 계산한 후보 {len(r.evaluated)}곳 (직선거리 점수 상위 {config.CANDIDATE_PRECISE_LIMIT}곳)"]
    for o in sorted(r.evaluated, key=lambda o: ranking.sort_key(o, r.request.order)):
        state = "표시" if id(o) in shown else ("자가용보다 비싸고 이점이 적음" if o.station.label in dominated else "순위 밖")
        out.append(f"  {o.station.label} ({' · '.join(o.station.lines)}) {hm(o.total_min)} · {won(o.cost.total)}"
                   f" · 운전 {hm(o.drive.duration_min)} + 대중교통 {hm(o.transit_min)} · {o.lot.name} → {state}")
    return "\n".join(out) + "\n"


def render(r: PlanResult) -> str:
    req = r.request
    order = "빠른 순" if req.order == ranking.FAST else "저렴한 순"
    if req.return_at:
        ret = f" · 귀가 예정 {req.return_at:%H:%M}"
    elif req.stay_min is not None:
        ret = f" · 도착지에서 {duration_text(req.stay_min)} 머무름"
    else:
        ret = " · 귀가 예정 없음(주차비는 1일 요금)"
    out = [
        f"{req.origin_label} → {req.dest_label}",
        f"{_when(r.depart_at)} 출발{'' if req.depart_at else ' (지금)'}{ret} · {_DAY_LABEL[r.day_type]} · {order}",
        f"유가 {r.fuel_region} {_FUEL_LABEL[req.fuel]} {r.fuel_price:,.0f}원/L · 연비 {req.km_per_l:g}km/L",
        "",
        "비교 기준",
        _baseline(r.drive_baseline, "자가용으로 끝까지"),
        _baseline(r.transit_baseline, "대중교통만"),
        "",
    ]
    if not r.options:
        out.append("조건에 맞는 환승 지점이 없어요. 위의 비교 기준으로 가는 게 나아요.")
    for i, o in enumerate(r.options, 1):
        c = o.cost
        lines = " · ".join(o.station.lines)
        cost_note = "" if c.complete else f" ({cost_missing_text(c.missing)})"
        out += [
            f"{i}. {o.station.label} 경유 ({lines})",
            f"   총 {hm(o.total_min)} · 왕복 {won(c.total)}{cost_note}"
            f"   [유류 {won(c.fuel)} · 통행료 {won(c.toll)} · 주차 {won(c.parking.amount)}"
            f"({parking_basis(c.parking)}) · 대중교통 {_fare(c)}]",
            f"   운전 {hm(o.drive.duration_min)} ({o.drive.distance_m / 1000:.1f}km) → 주차 {hm(o.park_min)}"
            f" · 도보 {hm(o.lot.walk_min)} → {_route(o)} {hm(o.transit_min)}{_wait(o)}"
            f"   ({o.depart_at:%H:%M} 출발 → {o.arrive_at:%H:%M} 도착)",
            f"   주차장: {o.lot.name} · {o.lot.capacity or '?'}면 · {fee_text(o.lot.fee)} · {hours_text(o.lot.hours, r.day_type)}"
            f" · 기준일 {o.lot.reference_date or '-'}",
        ]
        if o.parking_status:
            out.append(f"   주차 상태: {o.parking_status.text} ({o.parking_status.basis})")
        if o.plan_b:
            b = o.plan_b
            dl = f" · 귀가 {b.deadline.leave_by:%H:%M}까지" if b.deadline and b.deadline.leave_by else ""
            extra = f"+{round(b.extra_min)}분" if round(b.extra_min) > 0 else "추가 시간 거의 없음"
            ps = f" · {b.parking_status.text}" if b.parking_status else ""
            out.append(f"   플랜 B: {b.label} ({extra}){dl}{ps}")
        out.append(f"   귀가: {deadline_text(o.deadline, o.arrive_at)}")
        for w in o.warnings:
            out.append(f"   ! {w}")
        out.append("")
    if r.dominated:
        out.append(f"끝까지 운전하는 것보다 비싸고 별로 빠르지 않아 뺀 곳: {', '.join(r.dominated)}")
    if r.no_ride:
        out.append(f"막차가 끊겨 뺀 곳: {', '.join(r.no_ride)}")
    for name, why in r.skipped:
        out.append(f"계산하지 못한 곳: {name} ({why})")
    for n in r.notices:
        out.append(f"! {n}")
    return "\n".join(out).rstrip() + "\n"


def to_json(r: PlanResult) -> str:
    return json.dumps(dataclasses.asdict(r), ensure_ascii=False, indent=1, default=str)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="origin", required=True, help="출발지: '위도,경도' · 역 이름 · 장소 이름")
    ap.add_argument("--to", dest="dest", required=True, help="도착지")
    ap.add_argument("--depart", help="출발 시각 'YYYY-MM-DD HH:MM' 또는 'HH:MM' (기본: 지금)")
    when_back = ap.add_mutually_exclusive_group()
    when_back.add_argument("--return", dest="return_at", help="귀가 예정 시각 (도착지에서 떠나는 시각)")
    when_back.add_argument("--stay", type=float, help="도착지에서 머무는 시간 (시간 단위, 예: 3.5)")
    ap.add_argument("--kmpl", type=float, default=config.DEFAULT_KM_PER_L, help="연비 km/L")
    ap.add_argument("--fuel", choices=["gasoline", "diesel", "lpg"], default=config.DEFAULT_FUEL)
    ap.add_argument("--sort", choices=[ranking.FAST, ranking.CHEAP], default=ranking.FAST)
    ap.add_argument("--holiday", action="store_true", help="공휴일로 계산 (일요일 시각표·운영시간)")
    ap.add_argument("--no-cache", action="store_true", help="외부 API 캐시를 쓰지 않음")
    ap.add_argument("--json", action="store_true", help="결과를 JSON으로 출력")
    ap.add_argument("--verbose", action="store_true", help="정밀 계산한 후보 전체도 출력")
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    with connect() as conn:
        init_schema(conn)
        repo = Repo(conn)
        try:
            o_label, origin = resolve_place(args.origin, repo)
            d_label, dest = resolve_place(args.dest, repo)
        except ExternalApiError as e:
            raise SystemExit(str(e))
        depart, ret = _dt(args.depart), _dt(args.return_at)
        if args.stay is not None and args.stay <= 0:
            raise SystemExit("머무는 시간은 0보다 커야 해요.")
        if ret and ret <= (depart or datetime.now()):
            raise SystemExit("귀가 예정 시각이 출발 시각보다 뒤여야 해요.")
        req = PlanRequest(origin=origin, dest=dest, origin_label=o_label, dest_label=d_label,
                          depart_at=depart, return_at=ret, stay_min=args.stay * 60 if args.stay is not None else None, km_per_l=args.kmpl, fuel=args.fuel,
                          order=args.sort, holiday=args.holiday)
        cache = ResponseCache(conn, enabled=not args.no_cache, usage=DailyUsage(conn))
        try:
            result = Planner(repo, LiveGateway(cache, DbTimetables(conn))).plan(req)
        except ExternalApiError as e:
            raise SystemExit(f"외부 API 오류: {e}")
    print(to_json(result) if args.json else render(result), end="")
    if args.verbose and not args.json:
        print("\n" + render_evaluated(result), end="")
    if not args.json:
        print(f"(외부 API 호출 {cache.misses}건 · 캐시 사용 {cache.hits}건)")


if __name__ == "__main__":
    main()
