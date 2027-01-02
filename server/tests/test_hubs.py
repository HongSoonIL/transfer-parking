"""전철역 말고 다른 환승 지점: 버스 정류장·터미널 찾기, 기차역 주차장, 같은 주차장 정리 (engine/hubs.py). 모두 만든 값이다."""

from datetime import datetime

import pytest

from engine import hubs
from engine.buses import CITY, EXPRESS, INTERCITY, SEOUL_TRUNK, clean_stop_name, is_night_bus
from engine.models import (
    BUS_STOP, RAIL, SUBWAY, TERMINAL, Cost, DriveLeg, FeeEstimate, FeeRule, Lot, Option, Point, StationGroup,
    TransitPath, TransitStep, hub_label,
)
from engine.transit import bus_wait
from service.planner import Planner

M = 1 / 111_195  # 위도 1m
ORIGIN, DEST = Point(37.20, 127.00), Point(37.56, 127.00)  # 남쪽에서 북쪽으로 40km


def north(m: float) -> Point:
    """출발지에서 북쪽(도착지 쪽)으로 m미터."""
    return Point(ORIGIN.lat + m * M, ORIGIN.lng)


def bus(minutes, start, at=None, *, cls=EXPRESS, vehicles=("M1",), fare=None, name=""):
    return TransitStep("bus", minutes, name=name or "버스 " + "·".join(vehicles), start=start, end="끝", bus_type=cls,
                       start_point=at, vehicles=list(vehicles), fare=fare)


def walk(minutes):
    return TransitStep("walk", minutes)


def subway(minutes, start="전철역", end="끝역"):
    return TransitStep("subway", minutes, name="1호선", start=start, end=end, line="1호선", stops=[start, end])


def path(*steps, fare=3000, unknown=""):
    return TransitPath(sum(s.minutes for s in steps), fare, list(steps), None, unknown)


def stops_of(*paths):
    return hubs.boarding_stops(paths, min_ride_min=15, same_stop_m=300)


def lot(i, **kw):
    return Lot(f"L{i}", f"주차장{i}", kw.pop("point", ORIGIN), walk_m=200, walk_min=3, capacity=kw.pop("cap", 100), **kw)


# ---------- 정류장 찾기 ----------
def test_boarding_stops_keep_long_express_rides_only():
    at = north(3_000)
    found = stops_of(
        path(walk(5), bus(40, "가정류장", at), walk(3)),
        path(bus(50, "시내버스정류장", at, cls=CITY)),  # 시내버스는 아무리 오래 타도 환승 지점이 아니다
        path(bus(6, "짧은구간", at)),  # 서울 안에서 광역버스를 잠깐 타는 경로
        path(bus(40, "좌표없음", None)))
    assert [(s.name, s.kind) for s in found] == [("가정류장", BUS_STOP)]
    assert [s.kind for s in found[0].rest.steps] == ["bus", "walk"]  # 정류장부터 도착지까지만
    assert found[0].rest.total_min == 43


def test_same_stop_is_merged_and_keeps_the_faster_rest():
    a, b = north(3_000), north(3_100)
    found = stops_of(path(bus(50, "가정류장", a)), path(subway(20), walk(2), bus(30, "가정류장(중)", b), walk(4)))
    assert len(found) == 1
    assert (found[0].rest.total_min, found[0].point) == (34, b)
    # 이름이 같아도 멀리 떨어져 있으면 다른 정류장이다
    assert len(stops_of(path(bus(50, "시청", a)), path(bus(50, "시청", north(9_000))))) == 2


def test_express_bus_terminal_uses_its_own_fare():
    alone = path(subway(20), bus(60, "가종합버스터미널", north(5_000), cls=INTERCITY, fare=8_100), fare=9_700)
    stop = stops_of(alone)[0]
    assert (stop.kind, stop.rest.fare) == (TERMINAL, 8_100)  # 앞에서 탄 전철 요금은 빠진다
    more = path(bus(60, "가종합버스터미널", north(5_000), cls=INTERCITY, fare=8_100), walk(3), subway(10), fare=9_700)
    assert stops_of(more)[0].rest.fare == 9_700  # 내려서 더 타면 나머지 요금도 낸다


def test_rest_keeps_unknown_fare():
    p = path(bus(60, "가정류장", north(5_000), cls=INTERCITY), fare=0, unknown="시외버스")
    assert stops_of(p)[0].rest.unknown_fare == "시외버스"


def rank(stops, drive=lambda m: m / 500, wait=lambda s: 10):
    return [s.name for s in hubs.rank_stops(ORIGIN, DEST, stops, radius_m=30_000, min_from_origin_m=1_000,
                                            behind_ok_m=5_000, drive_min=drive, wait_of=wait)]


def test_rank_stops_drops_walkable_far_and_wrong_way():
    stops = stops_of(path(bus(30, "걸어갈곳", north(600))), path(bus(30, "가는길", north(8_000))),
                     path(bus(30, "조금뒤", north(-3_000))), path(bus(30, "반대쪽", north(-9_000))),
                     path(bus(30, "너무먼곳", north(31_000))))
    assert rank(stops) == ["조금뒤", "가는길"]


def test_rank_stops_by_rough_total_time():
    near_slow = path(bus(70, "가까운느린곳", north(2_000)))  # 운전 4 + 대기 10 + 70
    far_fast = path(bus(30, "먼빠른곳", north(15_000)))  # 운전 30 + 대기 10 + 30
    assert rank(stops_of(near_slow, far_fast)) == ["먼빠른곳", "가까운느린곳"]


def test_boards_at_needs_a_long_ride_from_that_stop():
    at = north(3_000)

    def here(p):
        return hubs.boards_at(p, "가정류장", at, near_m=300, min_ride_min=15)

    assert here(path(walk(2), bus(40, "가정류장(중)", north(3_050))))
    assert not here(path(bus(40, "다른정류장", north(4_000))))  # 걸어서 다른 정류장으로 가는 경로
    assert not here(path(bus(3, "가정류장", at), subway(40)))  # 광역버스를 두 정류장만 타고 전철로 갈아타는 경로
    assert not here(path(bus(40, "가정류장", at, cls=SEOUL_TRUNK)))
    assert not here(path(walk(30)))


# ---------- 주차장 ----------
def test_good_lots_skip_annexed_and_small():
    lots = [lot(1), lot(2, lot_type="부설"), lot(3, cap=10), lot(4, cap=None)]
    assert [l.lot_id for l in hubs.good_lots(lots, min_capacity=30)] == ["L1"]


def test_transfer_discount_only_for_subway():
    lots = [lot(1, fee=FeeRule(basic_fee=500, transfer_fee_note="환승 1일 2,000원")), lot(2)]
    assert [l.fee.transfer_fee_note for l in hubs.no_transfer_discount(lots)] == [None, None]
    assert lots[0].fee.transfer_fee_note  # 전철역 후보가 쓰는 원본은 그대로


def test_rail_station_borrows_lots_of_the_same_subway_station():
    shared, own = lot(1, fee=FeeRule(transfer_fee_note="환승 1일 2,000원")), lot(2)
    subway_station = StationGroup("s", "가나", ["1호선"], north(5_000), [shared])
    rail = [StationGroup("r1", "가나", [], north(5_200), [shared, own], RAIL, False),
            StationGroup("r2", "다라", [], north(5_200), [own], RAIL, False)]
    ga, da = hubs.with_subway_lots(rail, [subway_station], 500)
    assert [l.lot_id for l in ga.lots] == ["L1", "L2"] and ga.has_riders
    assert ga.lots[0].fee.transfer_fee_note is None  # 기차로 갈아타면 환승 할인이 없다
    assert [l.lot_id for l in da.lots] == ["L2"] and not da.has_riders


def option(key, lot_, minutes, won, *, complete=True):
    t = datetime(2027, 1, 4, 8)
    cost = Cost(fuel=0, toll=0, parking=FeeEstimate(0 if complete else None, "free" if complete else "unknown"), transit=won)
    return Option(StationGroup(key, key, [], ORIGIN, [lot_]), lot_, DriveLeg(1_000, 10, 0), path(subway(minutes)), 3, minutes,
                  cost, t, t)


def test_drop_same_lot_keeps_only_useful_options():
    shared = lot(1)
    train, metro, other = option("기차", shared, 60, 17_000), option("전철", shared, 55, 6_000), option("다른역", lot(2), 90, 9_000)
    assert [o.station.key for o in hubs.drop_same_lot([train, metro, other])] == ["전철", "다른역"]
    fast_train = option("기차", shared, 40, 17_000)  # 비싸지만 빠르면 둘 다 보여준다
    assert len(hubs.drop_same_lot([fast_train, metro])) == 2
    unknown = option("시외버스", shared, 70, 0, complete=False)  # 요금을 모르면 견줄 수 없어 남긴다
    assert len(hubs.drop_same_lot([unknown, metro])) == 2
    assert len(hubs.drop_same_lot([metro, option("쌍둥이", shared, 55, 6_000)])) == 2  # 똑같으면 서로 지우지 않는다


# ---------- 이름 ----------
@pytest.mark.parametrize("name, kind, label", [
    ("월롱", SUBWAY, "월롱역"), ("서울역", SUBWAY, "서울역"), ("서울", RAIL, "서울역"), ("역", SUBWAY, "역역"),
    ("신갈오거리", BUS_STOP, "신갈오거리 정류장"), ("동탄역", BUS_STOP, "동탄역 정류장"),
    ("안성종합버스터미널", TERMINAL, "안성종합버스터미널"), ("여주대정류소", TERMINAL, "여주대정류소"),
    ("오산역환승센터", BUS_STOP, "오산역환승센터"),
])
def test_hub_label(name, kind, label):
    assert hub_label(name, kind) == label


def test_ride_labels():
    train = TransitStep("train", 50, name="무궁화호 1172", line="무궁화호")
    assert train.ride_labels == ["무궁화호"]
    assert bus(60, "가", cls=INTERCITY, vehicles=("죽산-서울남부",), name="시외버스").ride_labels == ["시외버스"]
    assert bus(60, "가", cls=INTERCITY, vehicles=("8366",), name="시외버스 8366").ride_labels == ["시외버스"]
    many = bus(60, "가", vehicles=("5002A", "5002B", "5002", "20", "8"))
    assert many.ride_labels == ["5002A", "5002B", "5002"]  # 탈 수 있는 버스가 많아도 세 개까지


@pytest.mark.parametrize("name, cleaned", [
    ("평택시외버스터미널(시외)", "평택시외버스터미널"), ("사당역(중)", "사당역"), ("가(나) 다", "가(나) 다"), ("(임시)", "(임시)"),
])
def test_clean_stop_name(name, cleaned):
    assert clean_stop_name(name) == cleaned


def test_night_bus_names():
    assert all(map(is_night_bus, ["N61", "반딧불이01(심야)", "3100N", "새벽A741"]))  # 경기도는 번호 끝에 N을 붙인다
    assert not any(map(is_night_bus, ["M4130", "노선N", "3100", "N서울타워1"]))


# ---------- 버스 대기 ----------
@pytest.mark.parametrize("step, wait", [
    (bus(40, "가"), 10), (bus(40, "가", vehicles=("M1", "M2")), 5), (bus(40, "가", vehicles=tuple("12345678")), 3),
    (bus(40, "가", cls=INTERCITY), 15), (bus(40, "가", vehicles=()), 10),
    (bus(40, "가", cls=CITY), None), (subway(40), None),
])
def test_bus_wait(step, wait):
    """광역급만 정해 둔 대기를 더한다. 탈 수 있는 노선이 여럿이면 덜 기다리지만 3분보다 짧게 보지 않는다."""
    assert bus_wait(step, Planner.WAITS) == wait
