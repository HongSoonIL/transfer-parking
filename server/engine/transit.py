"""대중교통 구간 시간 (PRD 계산 로직 2의 T_transit). 순수 함수.

경로 API(카카오 대중교통·TMAP)의 구간 소요시간에는 대기 시간이 들어 있지 않다. 그래서
- 주차한 역에서 처음 타는 지하철은 '역에 도착하는 시각' 이후 첫 열차를 시각표에서 찾아 대기를 더하고,
- 그 뒤 환승은 배차 간격 × wait_factor를 대기로 더한다.
"""

from dataclasses import dataclass

from .models import DayType, Timetable, TransitPath, TransitStep, station_base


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


def next_train_wait(step: TransitStep, at_min: float, timetable: Timetable | None,
                    dt: DayType) -> float | None:
    """at_min(0시 기준 분)에 승강장에 닿았을 때 이 구간을 가는 첫 열차까지 기다리는 시간."""
    trains = timetable.by_day.get(dt) if timetable else None
    if not trains:
        return None
    for dep, term in trains:
        if dep >= at_min and terminal_reaches(term, step):
            return dep - at_min
    return None


def interval_from_timetable(step: TransitStep, around_min: float, timetable: Timetable | None,
                            dt: DayType, window_min: float = 60) -> float | None:
    """around_min 앞뒤 window_min 안에서 이 구간을 가는 열차들의 배차 간격 (중앙값).

    경로 API가 배차 간격을 주지 않아 환승 대기(배차 간격 × wait_factor)를 시각표로 구한다.
    """
    trains = timetable.by_day.get(dt) if timetable else None
    if not trains:
        return None
    deps = sorted(dep for dep, term in trains
                  if abs(dep - around_min) <= window_min and terminal_reaches(term, step))
    gaps = sorted(b - a for a, b in zip(deps, deps[1:]) if b > a)
    if not gaps:
        return None
    return float(gaps[len(gaps) // 2])


def starts_here(path: TransitPath, station_name: str) -> bool:
    first = path.first_ride
    return bool(first and first.kind == "subway" and station_base(first.start) == station_base(station_name))


def transfer_waits(path: TransitPath, wait_factor: float, *, skip_first: bool) -> float:
    rides = [s for s in path.steps if s.kind != "walk"]
    if skip_first:
        rides = rides[1:]
    return sum((s.interval_min or 0) * wait_factor for s in rides)


def expected_min(path: TransitPath, wait_factor: float) -> float:
    """시각과 무관한 기대 소요시간 (모든 탑승에 배차 간격 × wait_factor 대기)."""
    return path.total_min + transfer_waits(path, wait_factor, skip_first=False)


@dataclass
class Outbound:
    path: TransitPath
    minutes: float  # 역(주차장에서 걸어 도착한 지점)에서 도착지까지, 대기 포함
    first_wait: float
    wait_from_timetable: bool


def outbound(path: TransitPath, station_name: str, at_station_min: float,
             timetables: dict[tuple, Timetable], dt: DayType, wait_factor: float) -> Outbound:
    """주차한 역에서 도착지까지.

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
        wait = next_train_wait(first, at_station_min + lead, tt, dt)
    from_tt = wait is not None
    if wait is None:
        wait = (first.interval_min or 0) * wait_factor
    minutes += wait + transfer_waits(path, wait_factor, skip_first=True)
    return Outbound(path, minutes, wait, from_tt)
