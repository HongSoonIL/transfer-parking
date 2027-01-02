from datetime import date, datetime

import pytest

from engine.deadline import last_departure_min, return_deadline
from engine.models import DayType, Hours, Lot, Point, Timetable, TransitPath, TransitStep
from engine.timeutil import close_minutes, day_type, until_open
from engine.transit import (
    WaitRules, expected_min, interval_from_timetable, next_train_wait, off_hours_wait, outbound, ride_wait,
    terminal_reaches, with_waits,
)

from .conftest import load_timetables, load_tmap

FRI = date(2026, 11, 20)
WEEKDAYS = (DayType.WEEKDAY,) * 3  # 전날·그날·다음 날이 모두 평일


def test_day_type():
    assert day_type(FRI) == DayType.WEEKDAY
    assert day_type(date(2026, 11, 21)) == DayType.SATURDAY
    assert day_type(date(2026, 11, 22)) == DayType.HOLIDAY
    assert day_type(FRI, frozenset({FRI})) == DayType.HOLIDAY


@pytest.mark.parametrize("open_, close, expected", [
    ("09:00", "22:00", 22 * 60),
    ("00:00", "23:59", None),  # 24시간
    ("00:00", "00:00", None),
    ("09:00", "23:59", 1440),  # 자정까지
    ("08:00", "00:00", 1440),
    ("18:00", "02:00", 26 * 60),  # 다음 날 새벽
    (None, None, None),
])
def test_close_minutes(open_, close, expected):
    assert close_minutes(Hours(weekday_open=open_, weekday_close=close), DayType.WEEKDAY) == expected


def test_close_minutes_uses_day_type_and_24h_flag():
    h = Hours(weekday_open="09:00", weekday_close="22:00", saturday_open="09:00", saturday_close="18:00")
    assert close_minutes(h, DayType.SATURDAY) == 18 * 60
    assert close_minutes(Hours(weekday_open="09:00", weekday_close="22:00", is_24h=True), DayType.WEEKDAY) is None


def _step(stops, **kw):
    return TransitStep("subway", 10, start=stops[0], end=stops[-1], stops=stops, **kw)


def test_terminal_reaches():
    step = _step(["서울역", "신촌", "가좌", "대곡", "곡산", "백마", "풍산", "일산", "탄현", "야당", "운정"])
    assert terminal_reaches("문산", step)  # 더 먼 곳
    assert terminal_reaches("운정", step)  # 도착역
    assert not terminal_reaches("대곡", step)  # 중간에서 끝남
    assert not terminal_reaches("일산역", step)
    assert terminal_reaches("서울역", step)  # 종착역이 탑승역 자신이면 정보 없음 → 간다고 본다
    assert terminal_reaches("", step)


# ---------- 가짜 TMAP 경로 + 저장된 시각표로 막차·대기 계산 ----------
SEOUL_TO_WOLLONG = ("경의중앙선", "서울", "신촌")
WOLLONG_TO_SEOUL = ("경의중앙선", "월롱", "금촌")


@pytest.fixture(scope="module")
def timetables():
    return load_timetables()


@pytest.fixture(scope="module")
def return_paths():
    """명동 → 월롱, 밤 10시 검색, 지하철만 쓰는 경로."""
    return load_tmap("routes_myeongdong_to_wollong_2200.json", subway_only=True)


def _via_seoul_station(paths):
    return next(p for p in paths if [s.line for s in p.steps if s.kind == "subway"] == ["4호선", "경의중앙선"])


def test_last_departure_myeongdong_to_wollong(return_paths, timetables):
    # 명동 4호선 → 서울역 → 경의중앙선. 월롱까지 가는 마지막 경의중앙선에 맞는 마지막 4호선 열차.
    p = _via_seoul_station(return_paths)
    subway = [s for s in p.steps if s.kind == "subway"]
    assert [s.start for s in subway] == ["명동", "서울역"]
    gyeongui = [d for d, t in timetables[SEOUL_TO_WOLLONG].by_day[DayType.WEEKDAY]
                if terminal_reaches(t, subway[1])]
    walk_between = sum(s.minutes for s in p.steps[p.steps.index(subway[0]) + 1: p.steps.index(subway[1])])
    limit = max(gyeongui) - walk_between - subway[0].minutes
    line4 = [d for d, _ in timetables[("4호선", "명동", "회현")].by_day[DayType.WEEKDAY] if d <= limit]
    lead = p.leading_walk_min
    assert last_departure_min(p, timetables, DayType.WEEKDAY) == pytest.approx(max(line4) - lead)
    assert 23 * 60 <= last_departure_min(p, timetables, DayType.WEEKDAY) <= 24 * 60


def test_last_departure_skips_short_turn_trains(timetables):
    # 토요일 서울역 경의중앙선은 대곡행이 많다. 월롱까지 가는 열차만 골라야 한다
    sat = timetables[SEOUL_TO_WOLLONG].by_day[DayType.SATURDAY]
    assert any(t == "대곡" for _, t in sat)
    step = _step(["서울역", "신촌", "대곡", "일산", "월롱"], line="경의중앙선")
    path = TransitPath(60, 1750, [step])
    last = last_departure_min(path, timetables, DayType.SATURDAY)
    assert last == max(d for d, t in sat if t != "대곡")


def test_last_departure_needs_all_timetables(return_paths):
    assert last_departure_min(return_paths[0], {}, DayType.WEEKDAY) is None
    bus = TransitPath(30, 1500, [TransitStep("bus", 30, name="버스 7011")])
    assert last_departure_min(bus, {}, DayType.WEEKDAY) is None


def test_next_train_wait_from_timetable(timetables):
    # 월롱 → 서울 방향, 금요일 08:20에 승강장 도착
    tt = timetables[WOLLONG_TO_SEOUL]
    step = _step(["월롱", "금촌", "운정", "대곡", "서울역"], line="경의중앙선")
    at = 8 * 60 + 20
    wait = next_train_wait(step, at, tt, WEEKDAYS)
    first = min(d for d, _ in tt.by_day[DayType.WEEKDAY] if d >= at)
    assert wait == first - at


def test_interval_from_timetable(timetables):
    step = _step(["월롱", "금촌", "운정", "대곡", "서울역"], line="경의중앙선")
    iv = interval_from_timetable(step, 8 * 60 + 20, timetables[WOLLONG_TO_SEOUL], WEEKDAYS)
    assert iv is not None and 5 <= iv <= 40
    assert interval_from_timetable(step, 8 * 60, None, WEEKDAYS) is None


def test_outbound_drops_station_walk_and_adds_waits(timetables):
    p = next(p for p in load_tmap("routes_wollong_to_myeongdong.json") if p.subway_only)
    assert p.first_ride.start == "월롱"
    for s in p.steps:
        if s.kind == "subway":
            s.interval_min = 10
    o = outbound(p, "월롱", 8 * 60 + 20, timetables, WEEKDAYS, 0.5)
    rides = [s for s in p.steps if s.kind != "walk"]
    assert o.wait_from_timetable
    assert o.minutes == pytest.approx(p.total_min - p.leading_walk_min + o.first_wait + 10 * 0.5 * (len(rides) - 1))
    # 시각표가 없으면 배차 간격의 절반
    o2 = outbound(p, "월롱", 8 * 60 + 20, {}, WEEKDAYS, 0.5)
    assert not o2.wait_from_timetable and o2.first_wait == 5


def _lot(**hours):
    return Lot("national:1", "월롱역 환승", Point(37.796, 126.792), walk_m=280, walk_min=4,
               hours=Hours(**hours))


def test_return_deadline_limited_by_lot_close(return_paths, timetables):
    lot = _lot(weekday_open="09:00", weekday_close="22:00")
    d = return_deadline(service_date=FRI, dt=DayType.WEEKDAY, lot=lot, return_paths=return_paths,
                        timetables=timetables, buffer_min=10, wait_factor=0.5)
    assert d.limited_by == "lot_close"
    assert d.lot_close == datetime(2026, 11, 20, 22, 0)
    # 4호선 명동 23:22 열차 - 출구→승강장 도보 2분 30초 = 23:19:30 → 분 단위 내림
    assert d.last_train == datetime(2026, 11, 20, 23, 19)
    back = min(expected_min(p, 0.5) for p in return_paths) + lot.walk_min
    raw = 22 * 60 - back - 10
    assert d.leave_by == datetime(2026, 11, 20, int(raw // 60), int(raw % 60) // 5 * 5)


def test_return_deadline_24h_lot_uses_last_train(return_paths, timetables):
    lot = _lot(weekday_open="00:00", weekday_close="23:59")
    d = return_deadline(service_date=FRI, dt=DayType.WEEKDAY, lot=lot, return_paths=return_paths,
                        timetables=timetables, buffer_min=10, wait_factor=0.5)
    assert d.limited_by == "last_train" and d.lot_close is None
    assert d.leave_by == datetime(2026, 11, 20, 23, 5)  # 23:19 - 10분 → 5분 단위 내림


def test_return_deadline_without_data():
    d = return_deadline(service_date=FRI, dt=DayType.WEEKDAY, lot=_lot(), return_paths=[],
                        timetables={}, buffer_min=10, wait_factor=0.5)
    assert d.leave_by is None and d.limited_by == "none"
    assert d.notes


def test_drive_through_deadline_uses_lot_close_only():
    from engine.deadline import drive_through_deadline

    d = drive_through_deadline(service_date=FRI, dt=DayType.WEEKDAY,
                               lot=_lot(weekday_open="09:00", weekday_close="22:00"), buffer_min=10)
    assert d.limited_by == "lot_close" and d.last_train is None
    assert d.leave_by == datetime(2026, 11, 20, 21, 45)  # 22:00 - 도보 4분 - 여유 10분 → 5분 내림
    d24 = drive_through_deadline(service_date=FRI, dt=DayType.WEEKDAY,
                                 lot=_lot(weekday_open="00:00", weekday_close="24:00"), buffer_min=10)
    assert d24.leave_by is None and d24.limited_by == "open" and "24시간" in d24.notes[0]
    unknown = drive_through_deadline(service_date=FRI, dt=DayType.WEEKDAY, lot=_lot(), buffer_min=10)
    assert unknown.leave_by is None and unknown.limited_by == "none"


# ---------- 막차 뒤·첫차 전 (PRD 계산 로직 2, 2027-01-02) ----------
SAT, HOL = DayType.SATURDAY, DayType.HOLIDAY
RULES = WaitRules(factor=0.5, max_wait=60, subway_interval=10, subway_hours=(330, 1440), express_bus=10, intercity_bus=15,
                  bus_floor=3, bus_hours=(300, 1440), intercity_hours=(360, 1380))


def hm(text):
    h, m = text.split(":")
    return int(h) * 60 + int(m)


@pytest.mark.parametrize("at, hours, left", [
    ("08:00", (330, 1440), None), ("05:30", (330, 1440), None), ("24:00", (330, 1440), 330), ("02:00", (330, 1440), 210),
    ("25:00", (330, 1440), 270), ("29:30", (330, 1440), None),  # 다음 날 01:00, 05:30
    ("00:20", (300, 1470), None), ("00:30", (300, 1470), 270),  # 자정을 넘겨 다니는 경우
])
def test_until_open(at, hours, left):
    assert until_open(hm(at), hours) == left


def night_table(weekday=("05:30", "05:40", "23:50", "24:05", "24:20"), saturday=("05:35", "05:45", "23:40", "23:55")):
    """평일은 24:20, 토요일은 23:55가 막차인 시각표 (낮에는 10분마다)."""
    day = [hm("06:00") + 10 * i for i in range(106)]  # 06:00~23:30
    return Timetable(("가", "나"), {dt: sorted((m, "끝") for m in [*day, *map(hm, edge)])
                                    for dt, edge in ((DayType.WEEKDAY, weekday), (SAT, saturday), (HOL, saturday))})


RIDE = _step(["가", "나"], line="1호선")


@pytest.mark.parametrize("at, days, wait", [
    ("24:10", WEEKDAYS, 10),  # 그날 막차
    ("24:30", WEEKDAYS, hm("29:30") - hm("24:30")),  # 막차 뒤 → 다음 날 첫차
    ("24:30", (DayType.WEEKDAY, DayType.WEEKDAY, SAT), hm("29:35") - hm("24:30")),  # 다음 날이 토요일
    ("00:10", WEEKDAYS, 10),  # 자정이 지나 떠나면 전날 시각표의 막차를 탄다
    ("00:10", (HOL, DayType.WEEKDAY, DayType.WEEKDAY), hm("05:30") - hm("00:10")),  # 전날이 일요일이면 막차가 이미 떠났다
])
def test_next_train_around_midnight(at, days, wait):
    assert next_train_wait(RIDE, hm(at), night_table(), days) == wait


@pytest.mark.parametrize("at, wait", [
    ("08:03", None), ("23:45", None), ("24:15", None),  # 다니는 때
    ("05:00", 30), ("05:30", None),  # 첫차 전에는 첫차까지
    ("24:25", hm("29:30") - hm("24:25")), ("02:00", hm("05:30") - hm("02:00")),
])
def test_off_hours_wait(at, wait):
    assert off_hours_wait(RIDE, hm(at), night_table(), WEEKDAYS, RULES.subway_hours) == wait


def test_rare_trains_wait_for_the_real_one():
    """하루 몇 편뿐인 노선은 낮에도 배차 간격의 절반이 아니라 다음 열차까지 기다린다."""
    rare = Timetable(("가", "나"), {DayType.WEEKDAY: [(hm("09:00"), "끝"), (hm("10:50"), "끝")]})
    assert off_hours_wait(RIDE, hm("10:10"), rare, WEEKDAYS, RULES.subway_hours) == 40
    assert interval_from_timetable(RIDE, hm("10:10"), rare, WEEKDAYS) is None


def _trip(*steps):
    return TransitPath(sum(s.minutes for s in steps), 1_500, list(steps))


def _bus(minutes, *vehicles, cls=""):
    return TransitStep("bus", minutes, name="버스", bus_type=cls, vehicles=list(vehicles))


def _waits(path, start, tables=None, **kw):
    timed = with_waits(path, hm(start), tables or {}, WEEKDAYS, RULES, **kw)
    return None if timed is None else [ride_wait(s, RULES.factor) for s in timed.steps if s.kind != "walk"]


def test_with_waits_adds_waits_to_later_steps():
    """앞에서 기다린 시간만큼 뒤 구간은 늦게 탄다: 05:30 첫차를 타면 다음 전철은 05:45에 타므로 10분 배차의 절반만 기다린다."""
    second = TransitStep("subway", 10, line="2호선", stops=["나", "다"], start="나", end="다")
    path = _trip(RIDE, TransitStep("walk", 5), second)
    tables = {RIDE.timetable_key: night_table(), second.timetable_key: night_table()}
    assert _waits(path, "04:50", tables) == [40, 5]
    assert _waits(path, "08:00", tables) == [5, 5]
    assert path.steps[0].wait_min is None and path.steps[0].interval_min is None  # 원래 경로는 그대로다


def test_with_waits_drops_rides_after_the_last_train():
    tables = {RIDE.timetable_key: night_table()}
    assert _waits(_trip(RIDE), "24:25", tables) is None
    assert _waits(_trip(RIDE), "02:00", tables) is None
    assert _waits(_trip(RIDE), "24:25", tables, check_hours=False) is not None  # 귀가 경로는 막차를 따로 계산한다


@pytest.mark.parametrize("step, start, waits", [
    (RIDE, "08:00", [5]), (RIDE, "04:45", [45]), (RIDE, "24:00", None),  # 시각표를 모르는 전철: 05:30~24:00
    (_bus(20, "7"), "08:00", [0]), (_bus(20, "7"), "04:20", [40]), (_bus(20, "7"), "03:50", None),  # 버스: 05:00~24:00
    (_bus(40, "M1", cls="express"), "04:20", [50]),  # 첫차까지 + 광역버스 대기 10분
    (_bus(40, "N61"), "02:00", [0]), (_bus(40, "3100N", cls="express"), "00:30", [10]),  # 심야버스는 밤에 탄다
    (_bus(70, "8201", cls="intercity"), "22:59", [15]), (_bus(70, "8201", cls="intercity"), "23:00", None),
])
def test_service_hours_without_a_timetable(step, start, waits):
    assert _waits(_trip(step), start) == waits
