"""공공 지하철 시각표(TAGO, 상행·하행) → 엔진 시각표(다음 정차역 기준 방향). 순수 함수.

엔진은 지하철 구간의 방향을 '다음 정차역'으로 정한다 (TransitStep.timetable_key).
TAGO는 상행(U)·하행(D)으로 주고, 어느 쪽이 그 다음 역으로 가는지는 알려주지 않는다.
열차 번호도 없어서 시각표 자체로 방향을 정한다.

  진행 방향이 맞으면 B역에 서는 열차는 모두 A역을 떠나고 같은 시간 τ 뒤에 B역에 닿는다.
  반대 방향도 배차 간격이 일정한 동안에는 우연히 맞아 보이지만, 하루 중 배차 간격이 바뀌면 어긋난다.
  그래서 방향마다 가장 잘 맞는 τ에서 'B역 도착 중 A역 출발과 정확히(±0.5분) 맞물리는 비율'을 구해 비교한다.
  B역을 건너뛰는 급행(9호선 등)은 B역 도착이 없으므로 비율을 깎지 않는다.

전체 적재한 평일 시각표로 확인한 값: 맞는 방향은 대개 1.00(공항철도처럼 역 사이 시간이 들쭉날쭉하면 0.88),
반대 방향 0.21~0.79 (배차가 일정한 9호선·우이신설선이 높다).
신분당선은 TAGO 상행·하행에 양방향 열차가 섞여 있어 둘 다 0.5대 → 판단하지 않는다.
하루 몇 편뿐인 방향은 우연히 다 맞는다 (문산의 임진강행 2편). 그래서 편수가 적은 쪽의 비율은 덜 믿는다 (_sure).
"""

import re
from bisect import bisect_left

from .models import DayType, Timetable

SERVICE_DAY_START_HOUR = 4  # 0~3시 열차는 전날 운행의 연장으로 본다

MATCH_OK = 0.85  # 맞는 방향은 B역 도착의 이 비율 이상이 맞물려야 한다
MATCH_MARGIN = 0.25  # 반대 방향보다 이만큼 높아야 한다 (아니면 판단하지 않는다)
# 급행만 바로 가는 구간(1호선 평택 → 서정리)은 사이에 서는 보통 열차가 더 걸려 맞는 쪽도 0.7대다.
# 반대쪽과 차이가 뚜렷하면 그래도 고른다 (노선 9개의 2~8역 떨어진 3,570쌍에서 466쌍을 더 찾고 틀린 것은 없었다)
MATCH_SKIP_OK = 0.6
MATCH_SKIP_MARGIN = 0.35
MATCH_TOL_MIN = 0.5  # 맞물림 허용 오차
MAX_HOP_MIN = 30  # 다음 정차역까지 이동 시간 탐색 범위
TAU_STEP_MIN = 0.25
TAU_TIE_RATIO = 0.05  # 이만큼 차이 나는 τ들은 비슷하게 맞는다고 보고 prefer로 고른다


Train = tuple[float | None, float | None, str]  # (출발 분, 도착 분, 종착역). 없으면 None


def hhmmss_to_min(s: str | None) -> float | None:
    """'235730' → 1437.5분, '001500' → 1455분 (전날 운행), '0' → None (출발역이라 도착 시각 없음)."""
    s = (s or "").strip()
    if not s or s == "0":
        return None
    s = re.sub(r"\D", "", s)  # 'HH:MM:SS'처럼 와도 받는다. 공백 등 빈 값은 버린다
    if len(s) not in (4, 6):
        return None
    s = s.ljust(6, "0")
    h, m, sec = int(s[:2]), int(s[2:4]), int(s[4:6])
    if h < SERVICE_DAY_START_HOUR:
        h += 24
    return h * 60 + m + sec / 60


def _ratio_at(a_deps: list[float], b: list[float], tau: float, tol: float) -> float:
    matched: set[int] = set()
    for dep in a_deps:
        target = dep + tau
        j = bisect_left(b, target)
        for x in (j - 1, j):
            if 0 <= x < len(b) and x not in matched and abs(b[x] - target) <= tol:
                matched.add(x)
                break
    return len(matched) / min(len(a_deps), len(b))


def match_ratio(a_deps: list[float], b_times: list[float], *, max_tau: float = MAX_HOP_MIN,
                tol: float = MATCH_TOL_MIN, prefer: float | None = None,
                tie: float = TAU_TIE_RATIO) -> tuple[float, float] | None:
    """가장 잘 맞는 이동 시간 τ에서 B역 도착 중 A역 출발 + τ와 맞물리는 비율, 그리고 τ.

    B역 도착 하나는 한 번만 센다 (갈라지는 역에서 여러 출발이 한 도착에 겹쳐 세지지 않게).
    분모는 두 역 열차 수 중 작은 쪽 (A역 열차 일부만 B역에 서는 급행·분기 노선).
    τ는 1분 단위로 훑은 뒤 가장 좋은 곳 앞뒤 1분을 15초 단위로 다시 본다.
    배차가 일정하면 한 배차 간격만큼 어긋난 τ도 거의 똑같이 맞는다 (급행이 섞이면 오히려 더 잘 맞기도 한다).
    prefer(경로 API의 구간 소요시간)가 있으면 최고 비율에서 tie 이내인 τ들 중 prefer에 가장 가까운 것을 고른다.
    """
    if not a_deps or not b_times:
        return None
    b = sorted(b_times)
    scan = [(_ratio_at(a_deps, b, tau, max(tol, 0.5)), float(tau)) for tau in range(1, int(max_tau) + 1)]
    top = max(r for r, _ in scan)
    near_top = [(r, tau) for r, tau in scan if r >= top - tie]
    if prefer is None:
        center = next(tau for r, tau in scan if r == top)
    else:
        center = min(near_top, key=lambda x: abs(x[1] - prefer))[1]
    best = None
    k = -4
    while k <= 4:
        tau = center + k * TAU_STEP_MIN
        if tau > 0:
            r = _ratio_at(a_deps, b, tau, tol)
            if best is None or r > best[0]:
                best = (r, tau)
        k += 1
    return best


def _deps(trains: list[Train]) -> list[float]:
    return [d for d, _, _ in trains if d is not None]


def _arrivals(trains: list[Train]) -> list[float]:
    """B역에 닿는 시각. 도착 시각이 없으면(그 역 출발 열차) 출발 시각."""
    return [a if a is not None else d for d, a, _ in trains if (a if a is not None else d) is not None]


def _sure(ratio: float, n: int, z: float = 1.96) -> float:
    """열차 n편으로 잰 비율에서 믿을 수 있는 만큼 (윌슨 95% 구간의 아래쪽). 2편이 다 맞으면 0.34, 100편이 다 맞으면 0.96."""
    mid, spread = ratio + z * z / (2 * n), z * ((ratio * (1 - ratio) + z * z / (4 * n)) / n) ** 0.5
    return (mid - spread) / (1 + z * z / n)


def pick_direction(a: dict[str, list[Train]], b: dict[str, list[Train]]) -> str | None:
    """A역에서 다음 정차역 B로 가는 방향 ('U' 또는 'D'). 판단이 애매하면 None.

    a, b: {'U': [...], 'D': [...]} 같은 요일(평일 권장)의 시각표.
    """
    ratios, sure = {}, {}
    for ud in ("U", "D"):
        deps, arrivals = _deps(a.get(ud, [])), _arrivals(b.get(ud, []))
        m = match_ratio(deps, arrivals)
        if m is not None:
            ratios[ud], sure[ud] = m[0], _sure(m[0], min(len(deps), len(arrivals)))
    if not ratios:
        return None
    best = max(sure, key=sure.get)
    gaps = [(ratios[best] - ratios[ud], sure[best] - sure[ud]) for ud in ratios if ud != best]
    if ratios[best] >= MATCH_OK:
        return best if all(max(gap) >= MATCH_MARGIN for gap in gaps) else None
    if ratios[best] >= MATCH_SKIP_OK and gaps and all(min(gap) >= MATCH_SKIP_MARGIN for gap in gaps):
        return best
    return None


def build_timetable(key: tuple, by_day: dict[DayType, list[Train]]) -> Timetable | None:
    """한 방향의 요일별 열차 → 엔진 시각표 (출발 시각이 있는 열차만).

    토요일이 비어 있으면 휴일 시각표를 쓴다 (코레일 구간은 토요일 시각표가 따로 없다).
    """
    days: dict[DayType, list[tuple[float, str]]] = {}
    for dt, trains in by_day.items():
        deps = sorted((d, term) for d, _, term in trains if d is not None)
        if deps:
            days[dt] = deps
    if DayType.SATURDAY not in days and DayType.HOLIDAY in days:
        days[DayType.SATURDAY] = days[DayType.HOLIDAY]
    return Timetable(key, days) if days else None


REACH_MAX_MIN = 150  # 탑승역 → 하차역 최대 이동 시간
REACH_TOL_MIN = 1.0  # 하차역 도착 허용 오차 (멀수록 시각표 오차가 커진다)
REACH_MIN_RATIO = 0.5  # 하차역 시각표가 이만큼은 맞물려야 확인에 쓴다
REACH_TAU_TIE = 0.35  # 하차역까지는 경로 API 소요시간을 더 믿는다 (급행·배차 어긋남과 헷갈리지 않게)
EXPRESS_FASTEST = 0.6  # 급행은 보통 열차 이동 시간의 이 비율까지 빠를 수 있다고 본다


def reaching_trains(a: list[Train], e: dict[str, list[Train]], end_name: str,
                    hint_min: float | None = None) -> list[Train] | None:
    """탑승역 열차 중 하차역(E)까지 실제로 가는 열차 (종착역은 end_name으로 바꾼다).

    TAGO 종착역은 운영사 경계에서 끊겨 적힌다 (3호선 '지축'행으로 적힌 열차가 일산선 삼송·대화까지 간다).
    그래서 종착역 이름 대신 하차역 시각표에 그 열차가 도착하는지로 판단한다.
      1차: 대부분 열차의 이동 시간 τ에서 ±1분 안에 도착이 있으면 간다 (도착 하나는 한 열차만).
      2차: 남은 열차는 급행일 수 있어 [0.6τ, τ) 안의 남은 도착과 맞춘다.
    대곡행처럼 정말 중간에 끝나는 열차는 하차역에 도착 기록이 없어 빠진다.
    hint_min: 경로 API의 구간 소요시간. 한 배차만큼 어긋난 τ와 헷갈리지 않게 τ를 고르는 데 쓴다.
    하차역 시각표가 없거나 잘 맞지 않으면 None (호출하는 쪽이 종착역 이름으로 판단한다).
    """
    trains = sorted((t for t in a if t[0] is not None), key=lambda t: t[0])
    deps = [t[0] for t in trains]
    best: tuple[float, float, list[float]] | None = None
    for ud in ("U", "D"):
        arr = sorted(_arrivals(e.get(ud, [])))
        m = match_ratio(deps, arr, max_tau=REACH_MAX_MIN, tol=REACH_TOL_MIN, prefer=hint_min,
                        tie=REACH_TAU_TIE if hint_min else TAU_TIE_RATIO)
        if m and (best is None or m[0] > best[0]):
            best = (m[0], m[1], arr)
    if best is None or best[0] < REACH_MIN_RATIO:
        return None
    _, tau, arr = best
    claimed: set[int] = set()
    out: list[Train] = []
    left = []
    for t in trains:
        target = t[0] + tau
        j = bisect_left(arr, target)
        cands = [x for x in (j - 1, j) if 0 <= x < len(arr) and x not in claimed
                 and abs(arr[x] - target) <= REACH_TOL_MIN]
        if cands:
            claimed.add(min(cands, key=lambda x: abs(arr[x] - target)))
            out.append((t[0], t[1], end_name))
        else:
            left.append(t)
    for t in left:  # 급행
        lo, hi = t[0] + EXPRESS_FASTEST * tau, t[0] + tau - REACH_TOL_MIN
        j = bisect_left(arr, lo)
        while j < len(arr) and arr[j] < hi:
            if j not in claimed:
                claimed.add(j)
                out.append((t[0], t[1], end_name))
                break
            j += 1
    return sorted(out, key=lambda t: t[0])
