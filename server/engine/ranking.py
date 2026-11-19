"""순위와 플랜 B (PRD 계산 로직 4·6). 순수 함수.

시간과 비용을 점수 하나로 합치지 않는다.
"""

from math import ceil

from .geo import haversine_m
from .models import Baseline, Deadline, Lot, Option, PlanB

FAST = "fast"
CHEAP = "cheap"


def sort_key(option: Option, order: str) -> tuple:
    """빠른 순: 시간 → 비용. 저렴한 순: (요금 정보 있는 것 먼저) 비용 → 시간."""
    t, c = round(option.total_min), option.cost.total
    if order == CHEAP:
        return (not option.cost.complete, c, t, option.station.key)
    return (t, c, option.station.key)


def rank(options: list[Option], order: str, drive_baseline: Baseline | None, limit: int) -> list[Option]:
    """정렬하고, '자가용으로 끝까지'보다 느리면서 비싼 후보를 뺀 뒤 limit개."""
    kept = [o for o in options if not dominated_by_drive(o, drive_baseline)]
    kept.sort(key=lambda o: sort_key(o, order))
    return kept[:limit]


def dominated_by_drive(option: Option, drive: Baseline | None) -> bool:
    if drive is None or drive.total_min is None or drive.cost is None or not drive.cost_complete:
        return False
    if not option.cost.complete:
        return False
    return option.total_min > drive.total_min and option.cost.total > drive.cost


def short_drive_min(a_lat: float, a_lng: float, b_lat: float, b_lng: float, *,
                    detour_factor: float, m_per_min: float) -> float:
    """같은 역 주차장 사이처럼 가까운 거리의 운전 시간 추정 (외부 API를 부르지 않는다)."""
    return max(1.0, ceil(haversine_m(a_lat, a_lng, b_lat, b_lng) * detour_factor / m_per_min))


def plan_b_same_station(option: Option, alt: Lot, alt_deadline: Deadline | None, *,
                        detour_factor: float, m_per_min: float) -> PlanB:
    """① 같은 역 다른 주차장. 추가 시간 = 주차장 사이 운전 + 도보 차이."""
    a, b = option.lot.point, alt.point
    move = short_drive_min(a.lat, a.lng, b.lat, b.lng, detour_factor=detour_factor, m_per_min=m_per_min)
    extra = move + alt.walk_min - option.lot.walk_min
    return PlanB("same_station", f"같은 역 다른 주차장 · {alt.name}", max(extra, 0), alt,
                 option.station, alt_deadline)


def pick_other_station(option: Option, others: list[Option], *, detour_factor: float,
                       m_per_min: float) -> Option | None:
    """플랜 B ②로 옮겨 갈 후보 역. 대표 주차장에서 옮겨 가는 추가 시간(직선거리 추정)이 가장 적은 역.

    목록상 바로 다음 순위를 고르면 반대 방향(예: 원당 → 파주, +70분)으로 되돌아가는 경우가 있어서
    '남은 후보 중 지금 자리에서 가장 빨리 이어지는 역'을 고른다. 같으면 순위가 높은 쪽.
    """
    def est(o: Option) -> float:
        a, b = option.lot.point, o.lot.point
        move = haversine_m(a.lat, a.lng, b.lat, b.lng) * detour_factor / m_per_min
        return move + o.park_min + o.lot.walk_min + o.transit_min

    rest = [(est(o), i, o) for i, o in enumerate(others) if o.station.key != option.station.key]
    return min(rest)[2] if rest else None


def plan_b_next_station(option: Option, nxt: Option, move_min: float) -> PlanB:
    """② 다른 후보 역. 대표 주차장에서 그 역 주차장으로 옮겨 가는 경우의 추가 시간."""
    before = option.lot.walk_min + option.transit_min
    after = move_min + nxt.park_min + nxt.lot.walk_min + nxt.transit_min
    return PlanB("next_station", f"다른 후보 역 · {nxt.station.name}역 {nxt.lot.name}",
                 max(after - before, 0), nxt.lot, nxt.station, nxt.deadline)


def plan_b_drive_through(option: Option, move_min: float, dest_walk_min: float, park_min: float) -> PlanB:
    """③ 자가용으로 끝까지. 대표 주차장에서 도착지까지 운전하는 경우의 추가 시간."""
    before = option.lot.walk_min + option.transit_min
    after = move_min + park_min + dest_walk_min
    return PlanB("drive_through", "자가용으로 끝까지", max(after - before, 0), None, None, None)
