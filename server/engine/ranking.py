"""순위와 플랜 B (PRD 계산 로직 4·6). 순수 함수.

시간과 비용을 점수 하나로 합치지 않는다.
"""

from dataclasses import dataclass, replace
from math import ceil

from .geo import haversine_m
from .hubs import drop_same_lot
from .models import RAIL, SUBWAY, Baseline, Deadline, Lot, Option, PlanB, StationGroup

FAST = "fast"
CHEAP = "cheap"

# '자가용으로 끝까지'보다 비싼 후보는 이만큼은 빨라야 보여준다 (2026-12-27, 노들역: 2분 빠르고 1.9만 원 비쌈)
DRIVE_MIN_GAIN_MIN = 5.0
# 더 비싼 후보의 운전 시간이 '자가용으로 끝까지'의 운전 시간의 이 비율 이상이면 사실상 자가용이라 뺀다
# (2026-12-31, 노들역: 운전 56분/72분, 6분 빠르고 1.9만 원 비쌈)
DRIVE_MAX_SHARE = 0.7


def sort_key(option: Option, order: str) -> tuple:
    """빠른 순: 시간 → 비용. 저렴한 순: (요금 정보 있는 것 먼저) 비용 → 시간."""
    t, c = round(option.total_min), option.cost.total
    if order == CHEAP:
        return (not option.cost.complete, c, t, option.station.key)
    return (t, c, option.station.key)


def rank(options: list[Option], order: str, drive_baseline: Baseline | None, limit: int) -> list[Option]:
    """정렬하고, '자가용으로 끝까지'보다 비싸면서 이점이 적은 후보(dominated_by_drive)와 같은 주차장을 쓰면서
    나을 것 없는 후보(hubs.drop_same_lot)를 뺀 뒤 limit개."""
    kept = drop_same_lot([o for o in options if not dominated_by_drive(o, drive_baseline)])
    kept.sort(key=lambda o: sort_key(o, order))
    return kept[:limit]


def dominated_by_drive(option: Option, drive: Baseline | None, min_gain_min: float = DRIVE_MIN_GAIN_MIN,
                       max_drive_share: float = DRIVE_MAX_SHARE) -> bool:
    """자가용보다 비싼데 min_gain_min분 이상 빠르지 않거나(느린 것 포함), 운전 시간이 끝까지 운전할 때의
    max_drive_share 이상이면 뺄 후보. 비용을 모르면 빼지 않는다."""
    if drive is None or drive.total_min is None or drive.cost is None or not drive.cost_complete:
        return False
    if not option.cost.complete:
        return False
    if option.cost.total <= drive.cost:
        return False
    if drive.total_min - option.total_min < min_gain_min:
        return True
    return drive.drive is not None and option.drive.duration_min >= drive.drive.duration_min * max_drive_share


def short_drive_min(a_lat: float, a_lng: float, b_lat: float, b_lng: float, *,
                    detour_factor: float, m_per_min: float) -> float:
    """같은 역 주차장 사이처럼 가까운 거리의 운전 시간 추정 (외부 API를 부르지 않는다)."""
    return max(1.0, ceil(haversine_m(a_lat, a_lng, b_lat, b_lng) * detour_factor / m_per_min))


OTHER_PLACE_LABEL = "다른 환승 지점"  # 플랜 B ②


def same_place_label(station: StationGroup | None) -> str:
    """플랜 B ① 이름. 버스 정류장은 '역'이라고 하지 않는다."""
    return "같은 역 다른 주차장" if station is None or station.kind in (SUBWAY, RAIL) else "근처 다른 주차장"


def move_to_lot_min(a: Lot, b: Lot, *, detour_factor: float, m_per_min: float) -> float:
    return short_drive_min(a.point.lat, a.point.lng, b.point.lat, b.point.lng,
                           detour_factor=detour_factor, m_per_min=m_per_min)


def plan_b_same_station(option: Option, alt: Lot, alt_deadline: Deadline | None, *,
                        detour_factor: float, m_per_min: float, transit_min: float | None = None) -> PlanB:
    """① 같은 역 다른 주차장. 추가 시간 = 주차장 사이 운전 + 도보 차이.

    transit_min: 옮겨 가서 늦게 닿을 때의 대중교통 시간 (기차는 다음 열차까지 기다린다). 없으면 처음과 같다.
    """
    move = move_to_lot_min(option.lot, alt, detour_factor=detour_factor, m_per_min=m_per_min)
    later = option.transit_min if transit_min is None else transit_min
    extra = move + alt.walk_min + later - option.lot.walk_min - option.transit_min
    return PlanB("same_station", f"{same_place_label(option.station)} · {alt.name}", max(extra, 0), alt,
                 option.station, alt_deadline, move_min=move)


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
    # 주차장 이름에 역 이름이 이미 있으면 한 번만 쓴다 ('평택지제역 주차장')
    place = nxt.lot.name if nxt.station.label in nxt.lot.name else f"{nxt.station.label} {nxt.lot.name}"
    return PlanB("next_station", f"{OTHER_PLACE_LABEL} · {place}",
                 max(after - before, 0), nxt.lot, nxt.station, nxt.deadline, move_min=move_min)


def plan_b_drive_through(option: Option, move_min: float, dest_walk_min: float, park_min: float,
                         lot: Lot | None = None, deadline: Deadline | None = None) -> PlanB:
    """③ 자가용으로 끝까지. 대표 주차장에서 도착지(주차장)까지 운전하는 경우의 추가 시간."""
    before = option.lot.walk_min + option.transit_min
    after = move_min + park_min + dest_walk_min
    return PlanB("drive_through", drive_through_label(lot), max(after - before, 0), lot, None, deadline,
                 move_min=move_min)


def drive_through_label(lot: Lot | None) -> str:
    return f"자가용으로 끝까지 · {lot.name}" if lot else "자가용으로 끝까지"


def plan_b_dest_lot(full: Lot, alt: Lot, alt_deadline: Deadline | None, *, detour_factor: float,
                    m_per_min: float) -> PlanB:
    """이미 '자가용으로 끝까지'로 온 도착지 주차장이 차 있을 때: 도착지의 다른 주차장."""
    move = short_drive_min(full.point.lat, full.point.lng, alt.point.lat, alt.point.lng,
                           detour_factor=detour_factor, m_per_min=m_per_min)
    return PlanB("drive_through", drive_through_label(alt), max(move + alt.walk_min - full.walk_min, 0), alt,
                 None, alt_deadline, move_min=move)


# ---------- 플랜 B 전환 (F8) ----------
@dataclass
class Replacement:
    """다음으로 갈 곳. 역 경유면 option은 그 역 후보(주차장을 lot으로 바꾼 사본), 자가용으로 끝까지면 None."""

    kind: str  # same_station | next_station | drive_through
    lot: Lot | None  # 자가용으로 끝까지인데 도착지 주차장 정보가 없으면 None (도착지로 바로 안내)
    option: Option | None


def station_lots(o: Option) -> list[Lot]:
    """후보 역의 주차장 (선호 순): 대표 주차장 + 같은 역 다른 주차장."""
    return [o.lot, *o.other_lots]


def next_replacement(current: Option | None, shown: list[Option], dest_lots: list[Lot], full: set[str], *,
                     detour_factor: float, m_per_min: float) -> Replacement | None:
    """플랜 B 우선순위 ① 같은 역 다른 주차장 → ② 다른 후보 역 → ③ 자가용으로 끝까지.

    처음 계획(full 비어 있음)과 '자리 없어요' 전환(F8)이 함께 쓴다. full(자리 없던 주차장)과 지금 주차장은 뺀다.
    current가 None이면 이미 도착지 주차장(자가용으로 끝까지)이라 도착지의 다른 주차장만 본다.
    ②는 주차장이 모두 찬 역을 빼고, 지금 자리에서 옮겨 가는 추가 시간이 가장 적은 역이다 (pick_other_station).
    """
    skip = set(full) | ({current.lot.lot_id} if current else set())

    def free(lots: list[Lot]) -> list[Lot]:
        return [l for l in lots if l.lot_id not in skip]

    if current is not None:
        same = next((o for o in shown if o.station.key == current.station.key), current)
        if alt := free(station_lots(same)):
            return Replacement("same_station", alt[0], replace(same, lot=alt[0]))
        others = [replace(o, lot=lots[0]) for o in shown
                  if o.station.key != current.station.key and (lots := free(station_lots(o)))]
        nxt = pick_other_station(current, others, detour_factor=detour_factor, m_per_min=m_per_min)
        if nxt is not None:
            return Replacement("next_station", nxt.lot, nxt)
        if not dest_lots:
            return Replacement("drive_through", None, None)
    if lots := free(dest_lots):
        return Replacement("drive_through", lots[0], None)
    return None
