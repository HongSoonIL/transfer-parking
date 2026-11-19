import json
from datetime import date, datetime

import pytest

from adapters import odsay
from config import FIXTURES_DIR
from engine.deadline import last_departure_min, return_deadline
from engine.models import DayType, Hours, Lot, Point, TransitPath, TransitStep
from engine.timeutil import close_minutes, day_type
from engine.transit import expected_min, next_train_wait, outbound, terminal_reaches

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


# ---------- 저장된 ODsay 응답으로 막차 계산 ----------
def _load(rel):
    return json.loads((FIXTURES_DIR / rel).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def timetables():
    out = {}
    for p in (FIXTURES_DIR / "odsay").glob("timetable_*.json"):
        _, sid, way = p.stem.split("_")
        out[(int(sid), int(way))] = odsay.parse_timetable(_load(f"odsay/{p.name}"), int(way))
    return out


@pytest.fixture(scope="module")
def return_paths():
    return odsay.parse_paths(_load("odsay/path_myeongdong_to_wollong_subway.json"))


def test_last_departure_myeongdong_to_wollong(return_paths, timetables):
    # 명동 4호선 → 서울역 환승 13분 → 경의중앙선 막차 23:39(문산행) → 명동은 23:22 열차, 도보 1분 전
    seoul_station = return_paths[0]
    assert [s.start for s in seoul_station.steps if s.kind == "subway"] == ["명동", "서울역"]
    assert last_departure_min(seoul_station, timetables, DayType.WEEKDAY) == 23 * 60 + 21


def test_last_departure_skips_short_turn_trains(timetables):
    # 토요일 서울역 경의중앙선은 대곡행이 많다. 월롱까지 가는 열차만 골라야 한다
    sat = timetables[(1610, 1)].by_day[DayType.SATURDAY]
    assert any(t == "대곡" for _, t in sat)
    step = _step(["서울역", "신촌", "대곡", "일산", "월롱"], station_id=1610, way_code=1)
    path = TransitPath(60, 1750, [step])
    last = last_departure_min(path, timetables, DayType.SATURDAY)
    assert last == max(d for d, t in sat if t != "대곡")


def test_last_departure_needs_all_timetables(return_paths):
    assert last_departure_min(return_paths[0], {}, DayType.WEEKDAY) is None
    bus = TransitPath(30, 1500, [TransitStep("bus", 30, name="버스 7011")])
    assert last_departure_min(bus, {}, DayType.WEEKDAY) is None


def test_next_train_wait_from_timetable(timetables):
    # 월롱 → 서울 방향(1627, 하행), 금요일 08:20에 승강장 도착
    tt = timetables[(1627, 2)]
    step = _step(["월롱", "금촌", "운정", "대곡", "서울역"], station_id=1627, way_code=2)
    at = 8 * 60 + 20
    wait = next_train_wait(step, at, tt, DayType.WEEKDAY)
    first = min(d for d, _ in tt.by_day[DayType.WEEKDAY] if d >= at)
    assert wait == first - at


def test_outbound_drops_station_walk_and_adds_waits(timetables):
    paths = odsay.parse_paths(_load("odsay/path_wollong_to_myeongdong.json"))
    p = paths[0]
    assert p.first_ride.start == "월롱"
    o = outbound(p, "월롱", 8 * 60 + 20, timetables, DayType.WEEKDAY, 0.5)
    rides = [s for s in p.steps if s.kind != "walk"]
    later = sum((s.interval_min or 0) * 0.5 for s in rides[1:])
    assert o.wait_from_timetable
    assert o.minutes == pytest.approx(p.total_min - p.leading_walk_min + o.first_wait + later)
    # 시각표가 없으면 배차 간격의 절반
    o2 = outbound(p, "월롱", 8 * 60 + 20, {}, DayType.WEEKDAY, 0.5)
    assert not o2.wait_from_timetable and o2.first_wait == p.first_ride.interval_min * 0.5


def _lot(**hours):
    return Lot("national:1", "월롱역 환승", Point(37.796, 126.792), walk_m=280, walk_min=4,
               hours=Hours(**hours))


def test_return_deadline_limited_by_lot_close(return_paths, timetables):
    lot = _lot(weekday_open="09:00", weekday_close="22:00")
    d = return_deadline(service_date=FRI, dt=DayType.WEEKDAY, lot=lot, return_paths=return_paths,
                        timetables=timetables, buffer_min=10, wait_factor=0.5)
    assert d.limited_by == "lot_close"
    assert d.lot_close == datetime(2026, 11, 20, 22, 0)
    assert d.last_train == datetime(2026, 11, 20, 23, 21)
    back = min(expected_min(p, 0.5) for p in return_paths) + lot.walk_min
    raw = 22 * 60 - back - 10
    assert d.leave_by == datetime(2026, 11, 20, int(raw // 60), int(raw % 60) // 5 * 5)


def test_return_deadline_24h_lot_uses_last_train(return_paths, timetables):
    lot = _lot(weekday_open="00:00", weekday_close="23:59")
    d = return_deadline(service_date=FRI, dt=DayType.WEEKDAY, lot=lot, return_paths=return_paths,
                        timetables=timetables, buffer_min=10, wait_factor=0.5)
    assert d.limited_by == "last_train" and d.lot_close is None
    assert d.leave_by == datetime(2026, 11, 20, 23, 10)  # 23:21 - 10분 → 5분 단위 내림


def test_return_deadline_without_data():
    d = return_deadline(service_date=FRI, dt=DayType.WEEKDAY, lot=_lot(), return_paths=[],
                        timetables={}, buffer_min=10, wait_factor=0.5)
    assert d.leave_by is None and d.limited_by == "none"
    assert d.notes
