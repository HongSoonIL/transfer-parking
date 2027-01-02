"""대중교통 구간 시간 (PRD 계산 로직 2의 T_transit). 순수 함수.

경로 API(카카오 대중교통·TMAP)의 구간 소요시간에는 대기 시간이 들어 있지 않다. 그래서
- 주차한 역에서 처음 타는 지하철은 '역에 도착하는 시각' 이후 첫 열차를 시각표에서 찾아 대기를 더하고,
- 그 뒤 환승은 배차 간격 × wait_factor를 대기로 더한다.
- 광역급 버스는 종류별로 정해 둔 대기(bus_wait), 기차는 시각표의 대기를 TransitStep.wait_min에 넣어 둔다.
- 막차 뒤나 첫차 전에 타게 되면 다음 차까지 실제로 기다리는 시간을 넣고, 너무 길면 탈 수 없는 경로로 본다 (with_waits).
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace

from .buses import EXPRESS, INTERCITY, is_night_bus
from .models import DayType, Timetable, TransitPath, TransitStep, station_base
from .timeutil import DAY_MIN, until_open

ServiceDays = tuple[DayType, DayType, DayType]  # 시각표를 볼 날(전날, 그날, 다음 날)의 요일 구분


class NoRideLeft(Exception):
    """그 시각에 탈 수 있는 차가 없다 (막차가 끊겼거나, 기다릴 만한 기차가 없다)."""


@dataclass(frozen=True)
class WaitRules:
    """대기를 정하는 값 (config의 초기값). 다니는 시간은 0시 기준 분 (시작, 끝)이고, 끝이 자정을 넘으면 1440보다 크다."""

    factor: float  # 환승 대기 = 배차 간격 × 이 값
    max_wait: float  # 전철·버스를 이보다 오래 기다려야 하면 탈 수 없는 것으로 본다
    subway_interval: float  # 시각표에서 배차 간격을 못 구한 전철
    subway_hours: tuple[float, float]  # 시각표를 모르는 전철이 다니는 시간
    express_bus: float  # 광역·M버스·직행좌석의 대기
    intercity_bus: float  # 시외·고속버스의 대기
    bus_floor: float  # 탈 수 있는 노선이 여럿이어도 이만큼은 기다린다
    bus_hours: tuple[float, float]  # 심야버스가 아닌 버스가 다니는 시간
    intercity_hours: tuple[float, float]  # 시외·고속버스가 다니는 시간


def bus_wait(step: TransitStep, rules: WaitRules) -> float | None:
    """배차 간격을 모르는 광역급 버스의 대기 초기값. 탈 수 있는 노선이 여럿이면 노선 수로 나눈다 (최소 bus_floor).

    시내·마을버스는 None: 시골 노선은 간격이 넓고 노선마다 달라 값 하나로 정할 수 없다 (대기를 더하지 않는다).
    """
    base = {EXPRESS: rules.express_bus, INTERCITY: rules.intercity_bus}.get(step.bus_type) if step.kind == "bus" else None
    return None if base is None else max(base / max(len(step.vehicles), 1), rules.bus_floor)


def ride_wait(step: TransitStep, wait_factor: float) -> float:
    """타기 전 대기: 정해진 값(기차 시각표·광역급 버스)이 있으면 그것, 없으면 배차 간격 × wait_factor."""
    return step.wait_min if step.wait_min is not None else (step.interval_min or 0) * wait_factor


def terminal_reaches(terminal: str, step: TransitStep) -> bool:
    """이 열차(종착역 terminal)가 구간 도착역까지 가는지.

    종착역이 구간 정차역 중간에 있으면 못 간다. 도착역이거나 목록 밖(더 먼 곳)이면 간다고 본다.
    갈라지는 노선(예: 1호선 구로 분기)은 구분하지 못한다.
    """
    t = station_base(terminal)
    stops = [station_base(s) for s in step.stops]
    if not t or len(stops) < 2 or t == stops[0]:
        # 종착역이 비었거나 탑승역 자신이면 정보가 없다고 본다
        # (TAGO 8호선 별내선 연장은 구리 출발 열차의 종착역이 '구리', 2호선 순환 열차도 비슷하다)
        return True
    return t not in stops[1:-1]


def _trains(timetable: Timetable | None, days: ServiceDays) -> Iterator[tuple[float, str]]:
    """(출발 시각, 종착역)을 시간 순으로. 그날 0시 기준 분이라 전날 24:20 열차는 20, 다음 날 첫차 05:30은 1770이다.
    그날 시각표를 모르면 비어 있다."""
    if timetable is None or not timetable.by_day.get(days[1]):
        return
    for k, dt in zip((-1, 0, 1), days):
        for dep, term in timetable.by_day.get(dt, []):
            yield dep + k * DAY_MIN, term


def next_train_wait(step: TransitStep, at_min: float, timetable: Timetable | None,
                    days: ServiceDays) -> float | None:
    """at_min(그날 0시 기준 분)에 승강장에 닿았을 때 이 구간을 가는 첫 열차까지 기다리는 시간. 막차 뒤면 다음 날 첫차까지."""
    return next((dep - at_min for dep, term in _trains(timetable, days)
                 if dep >= at_min and terminal_reaches(term, step)), None)


def interval_from_timetable(step: TransitStep, around_min: float, timetable: Timetable | None,
                            days: ServiceDays, window_min: float = 60) -> float | None:
    """around_min 앞뒤 window_min 안에서 이 구간을 가는 열차들의 배차 간격 (중앙값).

    경로 API가 배차 간격을 주지 않아 환승 대기(배차 간격 × wait_factor)를 시각표로 구한다.
    """
    deps = [dep for dep, term in _trains(timetable, days)
            if abs(dep - around_min) <= window_min and terminal_reaches(term, step)]
    gaps = sorted(b - a for a, b in zip(deps, deps[1:]) if b > a)
    if not gaps:
        return None
    return float(gaps[len(gaps) // 2])


def off_hours_wait(step: TransitStep, at_min: float, timetable: Timetable | None, days: ServiceDays,
                   hours: tuple[float, float], window_min: float = 60) -> float | None:
    """전철이 다니지 않는 때(막차 뒤, 첫차 전, 하루 몇 편뿐인 노선)면 다음 열차까지 기다리는 시간, 다니는 때면 None.

    앞에도 뒤에도 window_min 안에 이 구간을 가는 열차가 있으면 다니는 때로 본다. 시각표를 모르면 hours로 판단한다.
    """
    wait = next_train_wait(step, at_min, timetable, days)
    if wait is None:
        return until_open(at_min, hours)
    just_ran = any(at_min - window_min <= dep <= at_min and terminal_reaches(term, step)
                   for dep, term in _trains(timetable, days))
    return None if just_ran and wait <= window_min else wait


def with_waits(path: TransitPath, start_min: float, timetables: dict[tuple, Timetable], days: ServiceDays,
               rules: WaitRules, *, check_hours: bool = True) -> TransitPath | None:
    """start_min(그날 0시 기준 분)에 나설 때 타는 것마다 배차 간격이나 대기를 넣은 사본 (기차는 시각표의 대기가 이미 있다).

    다니지 않는 때에 타는 것은 다음 차까지의 대기를 넣고, rules.max_wait보다 길면 None (막차가 끊긴 경로).
    check_hours=False면 이것을 보지 않는다 (막차를 따로 계산하는 귀가 경로).
    """
    steps, t = [], start_min
    for s in path.steps:
        off = None  # 다니지 않는 때라 기다리는 시간
        if s.kind == "subway":
            tt = timetables.get(s.timetable_key)
            if check_hours:
                off = off_hours_wait(s, t, tt, days, rules.subway_hours)
            interval = interval_from_timetable(s, t, tt, days)
            s = replace(s, interval_min=rules.subway_interval if interval is None else interval, wait_min=off)
        elif s.kind == "bus":
            if check_hours and not any(is_night_bus(v) for v in s.vehicles):
                off = until_open(t, rules.intercity_hours if s.bus_type == INTERCITY else rules.bus_hours)
            wait = bus_wait(s, rules)
            s = replace(s, wait_min=wait if off is None else off + (wait or 0))
        if off is not None and off > rules.max_wait:
            return None
        steps.append(s)
        t += ride_wait(s, rules.factor) + s.minutes
    return replace(path, steps=steps)


def starts_here(path: TransitPath, station_name: str) -> bool:
    first = path.first_ride
    return bool(first and first.kind == "subway" and station_base(first.start) == station_base(station_name))


def transfer_waits(path: TransitPath, wait_factor: float, *, skip_first: bool) -> float:
    rides = [s for s in path.steps if s.kind != "walk"]
    if skip_first:
        rides = rides[1:]
    return sum(ride_wait(s, wait_factor) for s in rides)


def expected_min(path: TransitPath, wait_factor: float) -> float:
    """시각과 무관한 기대 소요시간 (모든 탑승에 대기 ride_wait를 더함)."""
    return path.total_min + transfer_waits(path, wait_factor, skip_first=False)


@dataclass
class Outbound:
    path: TransitPath
    minutes: float  # 역(주차장에서 걸어 도착한 지점)에서 도착지까지, 대기 포함
    first_wait: float
    wait_from_timetable: bool


def outbound(path: TransitPath, station_name: str, at_station_min: float,
             timetables: dict[tuple, Timetable], days: ServiceDays, wait_factor: float) -> Outbound:
    """주차한 역에서 도착지까지. path는 with_waits로 대기를 넣은 것.

    이 역에서 바로 지하철을 타면 앞쪽 도보(역 중심→승강장)는 T_walk로 이미 셌으니 빼고,
    첫 열차 대기는 시각표로 구한다 (없으면 배차 간격 × wait_factor).
    """
    here = starts_here(path, station_name)
    lead = 0.0 if here else path.leading_walk_min
    minutes = path.total_min - (path.leading_walk_min if here else 0.0)
    first = path.first_ride
    if first is None:
        return Outbound(path, minutes, 0.0, False)
    wait = None
    if first.kind == "subway":
        tt = timetables.get(first.timetable_key)
        wait = next_train_wait(first, at_station_min + lead, tt, days)
    from_tt = wait is not None
    if wait is None:
        wait = ride_wait(first, wait_factor)
    minutes += wait + transfer_waits(path, wait_factor, skip_first=True)
    return Outbound(path, minutes, wait, from_tt)
