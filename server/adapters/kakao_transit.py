"""카카오맵 대중교통 경로 조회 (카카오 로컬과 같은 REST API 키). 대중교통 경로의 기본 API.

- GET /v2/routing/publictraffic: 출발·도착 좌표만 받는다. 검색 시각 파라미터가 없어 지금 기준 경로(최대 15개 안팎)를 준다.
  검색 시각은 우리 쪽에서 반영한다. 구간마다 그 구간을 타는 시각을 계산해 '(심야)'·'(평일)'처럼 시간이 한정된
  노선을 거르고, 대기 시간은 엔진이 TAGO 시각표로 더한다 (engine/transit.py).
- 총 시간: 응답의 totalTime은 쓰지 않는다. 구간 목록에 없는 처음·마지막 도보와 대기로 보이는 시간이 섞여 있어서다.
  총 시간 = 구간 시간 합 + 처음·마지막 도보 (요청 좌표 ↔ 첫·마지막 구간 좌표 직선 × 보정 ÷ 도보 속도).
- 요금: {"value"} 하나 또는 {"min", "max"} 범위로 온다. 범위는 한 구간에 탈 수 있는 버스가 여럿이라 생긴다
  (예: 간선 104와 심야 N16). 어느 버스를 탈지 모르므로 높은 쪽을 요금으로 쓰고 낮은 쪽을 fare_min에 남긴다.
  시외버스가 들어간 경로는 요금을 주지 않는다 (fare 없음). 0원이 아니라 '모름'으로 둔다 (TransitPath.unknown_fare).
- 수단: 지하철·광역전철, 시내·광역·직행·시외버스를 준다. 기차(KTX·ITX·무궁화)와 고속버스는 주지 않는다 (2027-01-02 확인).
- 지하철 구간은 역 중심 좌표에서 시작해 출구→승강장 도보가 따로 없다. 정차역 목록의 처음·끝이 승차·하차역이다.
- 무료 하루 1,000건 (개발자 계정에서 카카오맵을 처음 켠 앱). 넘으면 HTTP 400 code -10. 그날은 더 부르지 않는다.
- 운영정책: 캐시는 사용자 환경 개선 목적으로만, 최신 데이터로 유지 (config.CACHE_TTL_KAKAO_TRANSIT_H).
  결과 재배포 금지라 실제 응답을 저장소에 두지 않는다 (테스트는 data/fixtures/kakao_transit의 가짜 응답).
"""

import re
from datetime import date, datetime, timedelta

import config
from engine.buses import INTERCITY, bus_class, is_night_bus
from engine.geo import haversine_m
from engine.lines import canonical_line
from engine.models import DayType, Point, TransitPath, TransitStep
from engine.timeutil import day_type, until_open

from .http import ExternalApiError, NoRouteError, QuotaExceededError, get_json
from .kakao import LOCAL_DISABLED_MESSAGE, auth_headers
from .tmap import KST, is_night

URL = "https://dapi.kakao.com/v2/routing/publictraffic"
NO_ROUTE_STATUS = {"STARTNODES_NULL", "ENDNODES_NULL", "EQUAL_POINTS", "NO_RESULTS"}
QUOTA_MESSAGE = "오늘 카카오 대중교통 조회 한도를 다 썼어요"

_quota_hit_on: date | None = None  # 한도를 넘은 날 (한국 날짜). 프로세스가 살아 있는 동안 기억한다


def quota_exhausted() -> bool:
    return _quota_hit_on == datetime.now(KST).date()


def _is_quota_error(msg: str) -> bool:
    compact = msg.replace(" ", "")
    return "HTTP 429" in msg or '"code":-10' in compact or "limithasbeenexceeded" in compact.lower()


def fetch_routes(start: Point, end: Point) -> dict:
    global _quota_hit_on
    if quota_exhausted():
        raise QuotaExceededError(QUOTA_MESSAGE)
    headers, key = auth_headers()
    params = {"start_x": f"{start.lng}", "start_y": f"{start.lat}", "end_x": f"{end.lng}", "end_y": f"{end.lat}"}
    try:
        # 실패한 호출도 한도를 쓸 수 있어 다시 시도하지 않는다
        raw = get_json(URL, params=params, headers=headers, secret=key, retries=1)
    except ExternalApiError as e:
        msg = str(e)
        if _is_quota_error(msg):
            _quota_hit_on = datetime.now(KST).date()
            raise QuotaExceededError(QUOTA_MESSAGE) from e
        if "OPEN_MAP_AND_LOCAL" in msg:
            raise ExternalApiError(LOCAL_DISABLED_MESSAGE) from e
        raise
    _raise_status(raw)
    return raw


def _raise_status(raw: dict) -> None:
    status = raw.get("status")
    if status in NO_ROUTE_STATUS:
        raise NoRouteError(f"카카오 대중교통 {status}: 경로 없음")
    if status != "OK":
        raise ExternalApiError(f"카카오 대중교통 응답 오류: {status}")


# ---------- 검색 시각 반영: 시간 한정 노선 ----------
_TAG = re.compile(r"\(([^)]*)\)")


def _tag_days(tag: str) -> set[DayType] | None:
    """괄호 표시가 말하는 운행 요일. 요일 말이 없으면 None. '공휴일제외'처럼 빼는 표시도 읽는다."""
    days: set[DayType] = set()
    if "평일" in tag:
        days.add(DayType.WEEKDAY)
    if "토요일" in tag:
        days.add(DayType.SATURDAY)
    if "일요일" in tag or "공휴일" in tag:
        days.add(DayType.HOLIDAY)
    elif "주말" in tag or "휴일" in tag:
        days |= {DayType.SATURDAY, DayType.HOLIDAY}
    if not days:
        return None
    return set(DayType) - days if "제외" in tag else days


def _commute_ok(tag: str, at: datetime) -> bool | None:
    """'출근'·'퇴근'·'출퇴근' 표시가 있으면 그 시간대인지. 표시가 없으면 None."""
    def within(hours: tuple[int, int]) -> bool:
        return hours[0] <= at.hour < hours[1]

    morning, evening = within(config.COMMUTE_MORNING_H), within(config.COMMUTE_EVENING_H)
    if "출퇴근" in tag:
        return morning or evening
    if "출근" in tag:
        return morning
    if "퇴근" in tag:
        return evening
    return None


def available(vehicle_name: str, at: datetime, day: DayType) -> bool:
    """노선 이름의 괄호 표시로 그 시각·요일에 타는 노선인지. 모르는 표시는 탄다고 본다.

    'N16(심야)', '3100N', '7111(평일)', '8002-1(평일 출근)', 'P9201(출근)', '9802(공휴일제외)'처럼 온다.
    """
    if is_night_bus(vehicle_name) and not is_night(at):
        return False
    for tag in _TAG.findall(vehicle_name):
        days, commute = _tag_days(tag), _commute_ok(tag, at)
        if commute is not None and days is None:
            days = {DayType.WEEKDAY}  # 출퇴근 전용은 평일에만 다닌다
        if days is not None and day not in days:
            return False
        if commute is False:
            return False
    return True


# ---------- 파싱 ----------
def _walk(a: Point, b: list | None) -> TransitStep | None:
    """요청 좌표와 구간 끝 좌표([경도, 위도]) 사이 도보. 가까우면 None."""
    if not b or len(b) < 2:
        return None
    straight = haversine_m(a.lat, a.lng, float(b[1]), float(b[0]))
    if straight < config.TRANSIT_WALK_GAP_MIN_M:
        return None
    return TransitStep("walk", straight * config.WALK_DETOUR_FACTOR / config.WALK_SPEED_M_PER_MIN)


def _points(step: dict) -> list:
    return (step.get("path") or {}).get("points") or []


def _step(props: dict, at: datetime, day: DayType, start_at: list | None = None) -> TransitStep | None:
    """구간 하나. 그 시각에 탈 노선이 없거나 다루지 않는 수단이면 None (그 경로를 뺀다). start_at: 타는 곳 [경도, 위도]."""
    kind = props.get("type")
    minutes = float(props.get("time") or 0) / 60
    if kind == "WALKING":
        return TransitStep("walk", minutes)
    if kind not in ("SUBWAY", "BUS"):
        return None  # 문서에 없는 수단. 기차는 코레일 시각표(engine/rail.py)로 따로 계산한다
    types: dict[str, str] = {}  # 노선 이름 → 종류 ('간선', '마을' ...). 처음 나온 것
    for v in props.get("vehicles") or []:
        n = v.get("name") or ""
        if n and available(n, at, day):
            types.setdefault(n, v.get("type") or "")
    names = list(types)
    if not names:
        return None
    if until_open(at.hour * 60 + at.minute, config.BUS_HOURS) is not None:
        names = [n for n in names if is_night_bus(n)] or names  # 새벽에는 같이 적힌 낮 버스를 안내하지 않는다
    stops = [s.get("name", "") for s in props.get("stops") or []]
    start, end = (stops[0], stops[-1]) if stops else ("", "")
    point = Point(float(start_at[1]), float(start_at[0])) if start_at and len(start_at) >= 2 else None
    if kind == "SUBWAY":
        line = canonical_line(names[0])
        return TransitStep("subway", minutes, name=line or names[0], start=start, end=end, line=line, stops=stops,
                           start_point=point)
    # 같은 구간에 탈 수 있는 버스가 여럿이면 세 개까지 보여준다 ('버스 104·463·604'). 색은 첫 버스 종류로
    cls = bus_class(types[names[0]], names[0])
    label = "시외버스 " if cls == INTERCITY else "버스 "
    return TransitStep("bus", minutes, name=label + "·".join(names[:3]), start=start, end=end, stops=stops,
                       bus_type=cls, start_point=point, vehicles=names)


def _fare(fare: dict | None) -> tuple[int, int | None]:
    """(요금, 낮은 쪽). 한 값이면 낮은 쪽은 None, 범위면 (max, min)."""
    fare = fare or {}
    if fare.get("value") is not None:
        return int(fare["value"]), None
    hi, lo = fare.get("max"), fare.get("min")
    if hi is None and lo is None:
        return 0, None
    hi = int(hi if hi is not None else lo)
    lo = int(lo if lo is not None else hi)
    return hi, (lo if lo < hi else None)


def _unpriced(steps: list[TransitStep]) -> str:
    """요금이 오지 않은 경로에서 요금을 모르는 것. 시외버스가 들어가면 함께 타는 지하철·버스 요금도 오지 않는다."""
    return "시외버스" if all(s.bus_type == INTERCITY for s in steps if s.kind != "walk") else "대중교통"


def parse_routes(raw: dict, start: Point, end: Point, at: datetime | None = None,
                 day: DayType | None = None, *, subway_only: bool = False) -> list[TransitPath]:
    """at: 출발지를 떠나는 시각 (없으면 지금). day: 요일 구분 (없으면 at의 날짜로, 공휴일은 모름)."""
    at = at or datetime.now(KST).replace(tzinfo=None)
    day = day or day_type(at.date())
    paths = []
    for route in raw.get("routes") or []:
        rsteps = route.get("steps") or []
        if not rsteps:
            continue
        steps: list[TransitStep] = []
        first = _walk(start, (_points(rsteps[0]) or [None])[0])
        if first:
            steps.append(first)
        t = at + timedelta(minutes=sum(s.minutes for s in steps))
        ok = True
        for rs in rsteps:
            step = _step(rs.get("properties") or {}, t, day, (_points(rs) or [None])[0])
            if step is None:
                ok = False
                break
            steps.append(step)
            t += timedelta(minutes=step.minutes)
        if not ok:
            continue
        last = _walk(end, (_points(rsteps[-1]) or [None])[-1])
        if last:
            steps.append(last)
        props = route.get("properties") or {}
        fare, fare_min = _fare(props.get("fare"))
        paths.append(TransitPath(sum(s.minutes for s in steps), fare, steps, fare_min,
                                 "" if props.get("fare") else _unpriced(steps)))
    if subway_only:
        paths = [p for p in paths if p.subway_only]
    if not paths:
        raise NoRouteError("카카오 대중교통: 그 시각에 탈 수 있는 경로 없음")
    return paths
