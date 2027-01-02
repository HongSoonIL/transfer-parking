"""후보 역 선정과 역 안의 주차장 순서 (PRD 계산 로직 1). 순수 함수."""

from typing import Callable

from .hubs import distance_m, on_the_way
from .lines import canonical_line
from .models import Lot, Point, StationGroup


def rough_score_m(origin: Point, dest: Point, station: StationGroup) -> float:
    """출발지→역→도착지 직선거리 합. 작을수록 가는 길 위에 있는 역."""
    return distance_m(origin, station.point) + distance_m(station.point, dest)


def select_candidates(origin: Point, dest: Point, stations: list[StationGroup], *, radius_m: float, limit: int,
                      min_from_origin_m: float, behind_ok_m: float) -> list[StationGroup]:
    """1) 주차장이 매칭된 역 2) 출발지 반경 안 3) 출발지보다 도착지에 가까운 역 → 직선거리 점수 상위 limit개.

    그중 한 자리는 출발지에서 가장 가까운 역이다. 점수만 보면 가는 길 위의 먼 역들이 앞서서 운전이 가장 짧은 역이
    빠진다 (평택 → 서울역에서 평택지제역이 15등). min_from_origin_m 안은 걸어가면 되므로 빼고, behind_ok_m 안이면
    조금 뒤쪽이어도 된다. 또 한 자리는 그렇게 고른 GTX 역이다. 다른 전철보다 훨씬 빨라 돌아가도 앞설 때가 많은데,
    가는 길에 노선이 많으면 점수에서 밀린다 (운정 → 판교에서 운정중앙역이 113등).
    """
    d_origin = distance_m(origin, dest)
    near = [s for s in stations if s.lots and distance_m(origin, s.point) <= radius_m]
    ranked = sorted((s for s in near if distance_m(s.point, dest) < d_origin),
                    key=lambda s: (rough_score_m(origin, dest, s), s.key))
    by_distance = sorted((s for s in near if distance_m(origin, s.point) > min_from_origin_m
                          and on_the_way(origin, dest, s.point, behind_ok_m=behind_ok_m)),
                         key=lambda s: (distance_m(origin, s.point), s.key))
    gtx = [s for s in by_distance if any(canonical_line(line).startswith("GTX") for line in s.lines)]
    picked = by_distance[:1]
    picked += [s for s in gtx[:1] if s not in picked]
    return _diverse(ranked, limit, picked)


def _diverse(ranked: list[StationGroup], limit: int, picked: list[StationGroup]) -> list[StationGroup]:
    """먼저 정한 picked에, 노선마다 점수가 가장 좋은 역을 넣고 남은 자리는 점수 순으로 채운다.

    직선거리 점수는 차이가 작아서 한 노선의 역들만 상위를 채우기 쉽다 (예: 파주 농촌 → 명동에서
    경의중앙선·의정부선 역만 남고 GTX-A가 빠짐). 노선이 다르면 대중교통 속도가 크게 달라서 하나씩은 계산해 본다.
    환승역은 노선 전부를 본다. 첫 노선만 보면 3호선·GTX-A 대곡역이 3호선 자리를 화정역에 내주고 빠진다.
    """
    seen_lines = {line for s in picked for line in s.lines}
    for s in ranked:
        if len(picked) >= limit:
            break
        if any(line not in seen_lines for line in s.lines):
            seen_lines.update(s.lines)
            picked.append(s)
    for s in ranked:
        if len(picked) >= limit:
            break
        if s not in picked:
            picked.append(s)
    order = {id(s): i for i, s in enumerate(ranked)}
    return sorted(picked, key=lambda s: order.get(id(s), -1))  # 뒤쪽에 있는 가장 가까운 역은 점수 목록에 없다


def ordered_lots(station: StationGroup, fee_of: Callable[[Lot], int | None], *,
                 min_capacity: int) -> list[Lot]:
    """역 안에서 먼저 안내할 주차장 순서. 첫째가 대표 주차장, 둘째가 플랜 B ①.

    부설(건물 이용자 전용일 수 있음) → 작은 주차장 → 요금 정보 없음 순으로 뒤로 보내고,
    나머지는 체류 시간 기준 주차비 → 도보 시간 순.
    """
    def key(lot: Lot) -> tuple:
        fee = fee_of(lot)
        small = lot.capacity is not None and lot.capacity < min_capacity
        return (lot.lot_type == "부설", small, fee is None, fee or 0, lot.walk_min, lot.lot_id)

    return sorted(station.lots, key=key)
