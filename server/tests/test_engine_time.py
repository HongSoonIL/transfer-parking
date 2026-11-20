from datetime import date, datetime

import pytest

from engine.deadline import last_departure_min, return_deadline
from engine.models import DayType, Hours, Lot, Point, TransitPath, TransitStep
from engine.timeutil import close_minutes, day_type
from engine.transit import expected_min, interval_from_timetable, next_train_wait, outbound, terminal_reaches

from .conftest import load_timetables, load_tmap

FRI = date(2026, 11, 20)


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
    wait = next_train_wait(step, at, tt, DayType.WEEKDAY)
    first = min(d for d, _ in tt.by_day[DayType.WEEKDAY] if d >= at)
    assert wait == first - at


def test_interval_from_timetable(timetables):
    step = _step(["월롱", "금촌", "운정", "대곡", "서울역"], line="경의중앙선")
    iv = interval_from_timetable(step, 8 * 60 + 20, timetables[WOLLONG_TO_SEOUL], DayType.WEEKDAY)
    assert iv is not None and 5 <= iv <= 40
    assert interval_from_timetable(step, 8 * 60, None, DayType.WEEKDAY) is None


def test_outbound_drops_station_walk_and_adds_waits(timetables):
    p = next(p for p in load_tmap("routes_wollong_to_myeongdong.json") if p.subway_only)
    assert p.first_ride.start == "월롱"
    for s in p.steps:
        if s.kind == "subway":
            s.interval_min = 10
    o = outbound(p, "월롱", 8 * 60 + 20, timetables, DayType.WEEKDAY, 0.5)
    rides = [s for s in p.steps if s.kind != "walk"]
    assert o.wait_from_timetable
    assert o.minutes == pytest.approx(p.total_min - p.leading_walk_min + o.first_wait + 10 * 0.5 * (len(rides) - 1))
    # 시각표가 없으면 배차 간격의 절반
    o2 = outbound(p, "월롱", 8 * 60 + 20, {}, DayType.WEEKDAY, 0.5)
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
    assert d24.leave_by is None and "24시간" in d24.notes[0]
