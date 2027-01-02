"""전철역 말고 차를 대고 갈아탈 곳: 광역·M·직행·시외·고속버스를 타는 정류장 (PRD 계산 로직 1). 순수 함수.

정류장 좌표를 모은 데이터가 없어서, 이미 받은 대중교통 경로에 나온 승차 정류장을 후보로 쓴다.
경로마다 멀리 가는 버스(engine.buses.LONG_DISTANCE)를 타는 곳과 거기서 도착지까지의 나머지 경로를 떼어 낸다.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from .buses import INTERCITY, LONG_DISTANCE, clean_stop_name
from .geo import haversine_m
from .models import BUS_STOP, TERMINAL, Lot, Option, Point, StationGroup, TransitPath, TransitStep, station_base


def distance_m(a: Point, b: Point) -> float:
    return haversine_m(a.lat, a.lng, b.lat, b.lng)


def has_station_name(text: str, base: str) -> bool:
    """'일산역 공영주차장'처럼 '역이름+역'이 들어 있는지. 앞에 한글이 붙으면 다른 역('신방화역'≠'방화역'),
    뒤가 '사'면 '역사거리' 같은 지명이다."""
    return bool(base) and re.search(rf"(?<![가-힣]){re.escape(base)}역(?!사)", text) is not None


@dataclass
class BoardingStop:
    """멀리 가는 버스를 타는 정류장."""

    name: str
    kind: str  # bus_stop | terminal
    point: Point
    rest: TransitPath  # 여기서 도착지까지 (받은 경로의 뒷부분 중 가장 빠른 것)


def is_long_ride(step: TransitStep, min_ride_min: float = 0) -> bool:
    return step.kind == "bus" and step.bus_type in LONG_DISTANCE and step.minutes >= min_ride_min


def rest_of(path: TransitPath, i: int) -> TransitPath:
    """path의 i번째 구간부터 끝까지.

    요금은 구간별로 나뉘어 오지 않는다. 고속버스처럼 따로 내는 요금(step.fare)이 있으면 그것에, 뒤에 더 타는 것이
    있을 때만 나머지를 더한다 (앞 구간 요금이 섞여 조금 많게 잡힐 수 있다). 없으면 경로 전체 요금을 쓴다.
    """
    steps = path.steps[i:]
    own = steps[0].fare
    fare = path.fare
    if own is not None:
        later = any(s.kind != "walk" for s in steps[1:])
        fare = own + (max(path.fare - own, 0) if later else 0)
    return TransitPath(sum(s.minutes for s in steps), fare, steps, None, path.unknown_fare)


def boarding_stops(paths: Iterable[TransitPath], *, min_ride_min: float, same_stop_m: float) -> list[BoardingStop]:
    """경로들에서 멀리 가는 버스를 타는 정류장을 모은다. 이름이 같고 가까우면 하나로 합친다."""
    out: list[BoardingStop] = []
    for path in paths:
        for i, s in enumerate(path.steps):
            if not is_long_ride(s, min_ride_min) or s.start_point is None or not s.start:
                continue
            name, rest = clean_stop_name(s.start), rest_of(path, i)
            stop = next((x for x in out if x.name == name and distance_m(x.point, s.start_point) <= same_stop_m), None)
            if stop is None:
                out.append(BoardingStop(name, TERMINAL if s.bus_type == INTERCITY else BUS_STOP, s.start_point, rest))
            elif rest.total_min < stop.rest.total_min:
                stop.rest, stop.point = rest, s.start_point
    return out


def on_the_way(origin: Point, dest: Point, hub: Point, *, behind_ok_m: float) -> bool:
    """도착지 쪽에 있는 곳인지. 출발지에서 behind_ok_m 안이면 조금 뒤쪽이어도 된다.

    기차역과 버스 터미널은 띄엄띄엄 있어서, 2km 뒤쪽이라고 평택역을 빼면 다음 역이 20km 앞이다.
    """
    return distance_m(hub, dest) < distance_m(origin, dest) or distance_m(origin, hub) <= behind_ok_m


def rank_stops(origin: Point, dest: Point, stops: list[BoardingStop], *, radius_m: float, min_from_origin_m: float,
               behind_ok_m: float, drive_min: Callable[[float], float],
               wait_of: Callable[[TransitStep], float]) -> list[BoardingStop]:
    """거리 조건(출발지 반경 안, 걸어갈 만큼 가깝지 않음, 도착지 쪽)에 맞는 정류장을 대략 빠른 순으로.

    대략 걸리는 시간 = 정류장까지 직선거리로 어림한 운전 + 버스 대기 + 나머지 경로.
    """
    kept = [s for s in stops if min_from_origin_m < distance_m(origin, s.point) <= radius_m
            and on_the_way(origin, dest, s.point, behind_ok_m=behind_ok_m)]
    return sorted(kept, key=lambda s: (drive_min(distance_m(origin, s.point)) + wait_of(s.rest.steps[0])
                                       + s.rest.total_min, s.name))


def boards_at(path: TransitPath, stop_name: str, point: Point, *, near_m: float, min_ride_min: float) -> bool:
    """이 경로가 그 정류장에서 멀리 가는 버스를 바로 타는지 (한두 정류장만 타거나 다른 정류장·역으로 걸어가는 경로는 아니다)."""
    first = path.first_ride
    if first is None or not is_long_ride(first, min_ride_min):
        return False
    same_name = clean_stop_name(first.start) == clean_stop_name(stop_name)
    near = first.start_point is not None and distance_m(first.start_point, point) <= near_m
    return near if first.start_point is not None else same_name


def good_lots(lots: list[Lot], *, min_capacity: int) -> list[Lot]:
    """버스 정류장 옆에 대표로 안내할 만한 주차장만: 부설(건물 이용자용일 수 있음)과 작은 곳을 뺀다."""
    return [l for l in lots if l.lot_type != "부설" and (l.capacity or 0) >= min_capacity]


def no_transfer_discount(lots: list[Lot]) -> list[Lot]:
    """환승주차장 할인은 지하철을 타야 받는다. 기차·버스로 갈아타는 곳에서는 할인 요금을 지운다."""
    return [replace(l, fee=replace(l.fee, transfer_fee_note=None)) if l.fee.transfer_fee_note else l for l in lots]


def with_subway_lots(rail: list[StationGroup], subway: list[StationGroup], same_m: float) -> list[StationGroup]:
    """기차역 바로 옆에 같은 이름의 전철역이 있으면(수원역 기차·1호선) 그 역에 매칭된 주차장도 함께 쓴다.

    전철역 쪽에는 환승주차장 목록과 수동 보정이 들어 있다. 승차 인원 자료도 그 역 것이라 주차 상태에 쓸 수 있다.
    """
    out = []
    for g in rail:
        twin = next((s for s in subway if station_base(s.name) == station_base(g.name)
                     and distance_m(s.point, g.point) <= same_m), None)
        lots = {l.lot_id: l for l in [*(twin.lots if twin else []), *g.lots]}
        out.append(replace(g, lots=no_transfer_discount(list(lots.values())), has_riders=twin is not None))
    return out


def drop_same_lot(options: list[Option]) -> list[Option]:
    """같은 주차장을 쓰는 후보가 둘 이상이면 시간과 비용이 모두 나을 것 없는 쪽을 뺀다 (예: 전철역과 바로 앞 버스 정류장)."""
    def worse(o: Option, other: Option) -> bool:
        if other is o or other.lot.lot_id != o.lot.lot_id:
            return False
        if not (o.cost.complete and other.cost.complete):
            return False
        t, c = round(o.total_min), o.cost.total
        ot, oc = round(other.total_min), other.cost.total
        return ot <= t and oc <= c and (ot, oc) != (t, c)

    return [o for o in options if not any(worse(o, x) for x in options)]
