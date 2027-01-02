"""플래너 통합 테스트: DB·외부 API 대신 가짜 Repo와 저장된 응답(fixtures)을 쓰는 Gateway."""

import math
import re
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from adapters import tmap
from cli.plan import render
from engine.geo import haversine_m
from engine.models import DriveLeg, FeeRule, Hours, Lot, Point, StationGroup, TransitPath, TransitStep
from engine.rail import RailData
from service.planner import BUS_WAIT_NOTE, Planner, PlanRequest

from .conftest import load_timetables, load_tmap

from .conftest import load_timetables, load_tmap

ORIGIN = Point(37.9147, 126.8410)  # 파주 파평면
DEST = Point(37.560989, 126.986325)  # 명동역
WOLLONG = Point(37.7963, 126.7920)
FAKE = Point(37.75, 126.80)
PAID = FeeRule(is_free=False, basic_minutes=30, basic_fee=500, extra_unit_minutes=10, extra_unit_fee=200,
               daily_max_fee=8000)
HOURS_22 = Hours("09:00", "22:00", "09:00", "22:00", "09:00", "22:00")


def lot(i, p, *, walk, fee=PAID, hours=HOURS_22, cap=191, name=None):
    return Lot(f"national:{i}", name or f"주차장{i}", p, walk_m=walk * 70, walk_min=walk, capacity=cap,
               lot_type="노외", fee=fee, hours=hours, reference_date="2026-10-15")


class FakeRepo:
    def __init__(self, groups):
        self.groups = groups

    def station_groups(self, origin, radius_m):
        return self.groups

    def dest_lots(self, dest, radius_m):
        return [lot("dest", Point(dest.lat + 0.002, dest.lng), walk=4,
                    fee=FeeRule(is_free=False, basic_minutes=5, basic_fee=500, extra_unit_minutes=5,
                                extra_unit_fee=500, daily_max_fee=None),
                    hours=Hours(is_24h=True), cap=300, name="남산동 공영주차장")]

    near: dict = {}  # 좌표 → 걸어갈 거리의 주차장 (버스 정류장)

    def lots_near(self, p, walk_limit_m):
        return self.near.get(p, [])

    rail: RailData | None = None  # 기차 시각표 (없으면 기차를 보지 않는다)
    rail_stations: list = []

    def rail_data(self):
        return self.rail

    def rail_groups(self, origin, radius_m):
        return list(self.rail_stations)

    def nearest_address(self, p):
        return "경기도 파주시 파평면 율곡리 1"

    live: dict = {}  # seoul_code → LiveSnapshot

    def live_snapshot(self, seoul_code, now, arrive_at, dt):
        return self.live.get(seoul_code)

    riders: dict = {}  # 역 이름 → 첫차부터 누적 승차 (없으면 None)

    def station_riders(self, station_name, hour, dt):
        return self.riders.get(station_name)


class FixtureGateway:
    """운전은 직선거리로 만든 가짜 값, 대중교통은 가짜 TMAP 응답(data/fixtures/tmap), 시각표는 저장된 시각표."""

    def __init__(self):
        self.tables = load_timetables()
        self.drive_calls = []
        self.transit_calls = []

    @property
    def origin_paths(self):
        return load_tmap("routes_origin_to_myeongdong.json")

    def drive(self, origin, dest, depart_at):
        self.drive_calls.append((origin, dest, depart_at))
        d = haversine_m(origin.lat, origin.lng, dest.lat, dest.lng) * 1.3
        return DriveLeg(d, round(d / 700), 2900 if d > 40_000 else 0)

    def transit(self, start, end, search_at, *, subway_only=False, day=None):
        # 플래너가 배차 간격을 채우며 경로를 바꾸므로 매번 새로 읽는다
        self.transit_calls.append((start, end, search_at, subway_only))
        if start == ORIGIN:
            return self.origin_paths
        if start == WOLLONG:
            return load_tmap("routes_wollong_to_myeongdong.json")
        if end == WOLLONG and subway_only:
            return load_tmap("routes_myeongdong_to_wollong_2200.json", subway_only=True)
        if start == FAKE:  # 버스만 있는 가상의 역
            return [TransitPath(70, 1500, [TransitStep("walk", 2), TransitStep(
                "bus", 65, name="버스 9709", start="가짜역", end="명동"),
                TransitStep("walk", 3)])]
        raise tmap.NoRouteError("경로 없음")

    def timetable(self, key, hint_min=None):
        return self.tables.get(key)  # ByDirection: 하차역은 무시

    def fuel_price(self, address, fuel):
        return 1862.0, "경기 파주시"


@pytest.fixture
def result():
    wollong = StationGroup("seoul:1269", "월롱", ["경의중앙선"], WOLLONG, [
        lot(1, Point(WOLLONG.lat + 0.002, WOLLONG.lng), walk=4, name="월롱역 환승"),
        lot(2, Point(WOLLONG.lat - 0.003, WOLLONG.lng), walk=7, name="월롱 제2",
            fee=FeeRule(is_free=False, basic_minutes=30, basic_fee=600, extra_unit_minutes=10,
                        extra_unit_fee=250, daily_max_fee=9000)),
    ])
    fake = StationGroup("seoul:9999", "가짜", ["버스만"], FAKE, [lot(3, FAKE, walk=2, name="가짜역 공영")])
    behind = StationGroup("seoul:0001", "반대편", ["경의중앙선"], Point(37.98, 126.78), [lot(4, Point(37.98, 126.78), walk=1)])
    req = PlanRequest(origin=ORIGIN, dest=DEST, origin_label="파평면", dest_label="명동역",
                      depart_at=datetime(2026, 11, 20, 8, 0), return_at=datetime(2026, 11, 20, 18, 0))
    gw = FixtureGateway()
    planner = Planner(FakeRepo([wollong, fake, behind]), gw, now=datetime(2026, 11, 19, 12, 0))
    return planner.plan(req), gw


def test_candidates_exclude_wrong_direction(result):
    r, _ = result
    assert {o.station.name for o in r.evaluated} == {"월롱", "가짜"}


def test_every_option_has_plan_b_and_deadline(result):
    r, _ = result
    assert r.options
    for o in r.options:
        assert o.plan_b is not None
        assert o.deadline is not None


def test_wollong_option(result):
    r, _ = result
    o = next(o for o in r.options if o.station.name == "월롱")
    assert o.lot.name == "월롱역 환승"  # 1일 8,000원이 9,000원보다 먼저
    assert o.cost.parking.amount == 8000 and o.cost.parking.basis == "computed"
    assert o.cost.transit == 2 * o.transit.fare
    assert o.first_wait_min >= 0
    assert o.total_min == pytest.approx(o.drive.duration_min + 3 + 4 + o.transit_min)
    # 귀가 마감: 주차장 22:00 종료가 막차(23:19)보다 먼저.
    # 막차는 가는 길 응답의 지하철만 쓰는 경로를 뒤집어 계산한다 (4호선 명동 23:22 - 출구→승강장 도보)
    assert o.deadline.limited_by == "lot_close"
    assert o.deadline.last_train == datetime(2026, 11, 20, 23, 19)
    assert o.deadline.leave_by < datetime(2026, 11, 20, 22, 0)
    # 플랜 B ① 같은 역 다른 주차장, 마감도 따로 계산
    assert o.plan_b.kind == "same_station" and o.plan_b.lot.name == "월롱 제2"
    assert o.plan_b.deadline.leave_by is not None


def test_bus_only_station_gets_other_station_plan_b(result):
    r, gw = result
    o = next(o for o in r.options if o.station.name == "가짜")
    assert o.plan_b.kind == "next_station" and o.plan_b.station.name == "월롱"
    assert o.deadline.leave_by is None and o.deadline.notes  # 지하철 귀가 경로 없음
    assert o.transit.first_ride.kind == "bus"
    assert o.transit_min == 70  # 버스는 시각표도 배차 간격도 몰라 대기 시간을 더하지 않는다
    assert BUS_WAIT_NOTE in o.warnings


def test_return_paths_reuse_outbound_to_save_calls(result):
    _, gw = result
    # 월롱은 가는 길 응답에 지하철만 쓰는 경로가 있어 귀가 경로를 따로 조회하지 않는다
    assert not [c for c in gw.transit_calls if c[1] == WOLLONG]
    # 버스만 있는 역은 귀가 시각(18:00)으로 한 번 더 조회한다
    back = [c for c in gw.transit_calls if c[1] == FAKE]
    assert back and back[0][2] == datetime(2026, 11, 20, 18, 0) and back[0][3]


def test_transit_search_uses_station_arrival_time(result):
    _, gw = result
    at = next(c[2] for c in gw.transit_calls if c[0] == WOLLONG)
    assert datetime(2026, 11, 20, 8, 0) < at < datetime(2026, 11, 20, 9, 30)


def test_return_paths_reuse_outbound_to_save_calls(result):
    _, gw = result
    # 월롱은 가는 길 응답에 지하철만 쓰는 경로가 있어 귀가 경로를 따로 조회하지 않는다
    assert not [c for c in gw.transit_calls if c[1] == WOLLONG]
    # 버스만 있는 역은 귀가 시각(18:00)으로 한 번 더 조회한다
    back = [c for c in gw.transit_calls if c[1] == FAKE]
    assert back and back[0][2] == datetime(2026, 11, 20, 18, 0) and back[0][3]


def test_transit_search_uses_station_arrival_time(result):
    _, gw = result
    at = next(c[2] for c in gw.transit_calls if c[0] == WOLLONG)
    assert datetime(2026, 11, 20, 8, 0) < at < datetime(2026, 11, 20, 9, 30)


def test_future_departure_is_passed_to_drive(result):
    _, gw = result
    assert all(at is not None for _, _, at in gw.drive_calls)


def test_baselines(result):
    r, _ = result
    assert r.drive_baseline.kind == "drive_through" and r.drive_baseline.cost_complete
    assert "남산동" in r.drive_baseline.detail
    fastest = min(FixtureGateway().origin_paths, key=lambda p: p.total_min)
    assert r.transit_baseline.total_min >= fastest.total_min  # 대기 시간을 더하므로
    assert r.transit_baseline.cost > 0 and r.transit_baseline.cost % 2 == 0  # 왕복


def test_render_has_plan_b_for_every_card_and_no_probability(result):
    r, _ = result
    text = render(r)
    assert text.count("플랜 B:") == len(r.options)
    assert text.count("귀가:") == len(r.options)
    assert not re.search(r"확률|퍼센트|\d+\s*%", text)


def test_now_departure_uses_realtime_drive():
    gw = FixtureGateway()
    wollong = StationGroup("seoul:1269", "월롱", ["경의중앙선"], WOLLONG, [lot(1, WOLLONG, walk=4)])
    req = PlanRequest(origin=ORIGIN, dest=DEST)
    Planner(FakeRepo([wollong]), gw, now=datetime(2026, 11, 20, 8, 0)).plan(req)
    assert all(at is None for _, _, at in gw.drive_calls)


# ---------- F8 자리 없어요 → 플랜 B 전환 ----------
def make_planner():
    wollong = StationGroup("seoul:1269", "월롱", ["경의중앙선"], WOLLONG, [
        lot(1, Point(WOLLONG.lat + 0.002, WOLLONG.lng), walk=4, name="월롱역 환승"),
        lot(2, Point(WOLLONG.lat - 0.003, WOLLONG.lng), walk=7, name="월롱 제2",
            fee=FeeRule(is_free=False, basic_minutes=30, basic_fee=600, extra_unit_minutes=10,
                        extra_unit_fee=250, daily_max_fee=9000)),
    ])
    fake = StationGroup("seoul:9999", "가짜", ["버스만"], FAKE, [lot(3, FAKE, walk=2, name="가짜역 공영")])
    req = PlanRequest(origin=ORIGIN, dest=DEST, origin_label="파평면", dest_label="명동역",
                      depart_at=datetime(2026, 11, 20, 8, 0), return_at=datetime(2026, 11, 20, 18, 0))
    gw = FixtureGateway()
    planner = Planner(FakeRepo([wollong, fake]), gw, now=datetime(2026, 11, 19, 12, 0))
    r = planner.plan(req)
    rank = next(i for i, o in enumerate(r.options, 1) if o.station.name == "월롱")
    return planner, gw, rank


def test_replan_follows_plan_b_order_without_tmap():
    planner, gw, rank = make_planner()
    calls = len(gw.transit_calls)

    # ① 대표 주차장이 차 있으면 같은 역 다른 주차장. 처음 결과의 플랜 B와 같다
    rp = planner.replan(rank, ["national:1"])
    first_b = planner.result.options[rank - 1].plan_b
    assert rp.switch.kind == "same_station" and rp.switch.lot.name == "월롱 제2" == first_b.lot.name
    assert rp.option.lot.name == "월롱 제2" and rp.option.station.name == "월롱"
    assert rp.option.deadline.leave_by is not None  # 귀가 마감을 바꾼 주차장 기준으로 다시 계산
    assert rp.plan_b.kind == "next_station" and rp.plan_b.station.name == "가짜"

    # ② 같은 역 주차장이 모두 차 있으면 다른 후보 역
    rp = planner.replan(rank, ["national:1", "national:2"])
    assert rp.switch.kind == "next_station" and rp.option.station.name == "가짜"
    assert rp.plan_b.kind == "drive_through" and rp.plan_b.lot.name == "남산동 공영주차장"

    # ③ 후보 역이 모두 차 있으면 자가용으로 끝까지 (도착지 주차장으로 안내, 운영 종료 기준 마감)
    rp = planner.replan(rank, ["national:1", "national:2", "national:3"])
    assert rp.switch.kind == "drive_through" and rp.option is None
    assert rp.switch.lot.name == "남산동 공영주차장"
    assert rp.switch.deadline.leave_by is None and rp.switch.deadline.notes  # 24시간 주차장
    assert rp.plan_b is None  # 도착지 주차장이 하나뿐

    # 더 갈 곳이 없으면 switch 없음
    assert planner.replan(rank, ["national:1", "national:2", "national:3", "national:dest"]).switch is None

    assert len(gw.transit_calls) == calls  # TMAP을 다시 부르지 않는다


def test_replan_rejects_unknown_input():
    planner, _, rank = make_planner()
    with pytest.raises(ValueError):
        planner.replan(rank, ["national:404"])
    with pytest.raises(ValueError):
        planner.replan(99, ["national:1"])
    with pytest.raises(ValueError):
        planner.replan(rank, [])


def test_initial_drive_through_plan_b_has_dest_lot():
    planner, _, _ = make_planner()
    # 가짜역은 주차장이 하나뿐이고 다른 후보(월롱)로 가는 게 ②. 월롱만 남기면 ③이 된다
    only = [o for o in planner.result.options if o.station.name == "가짜"]
    rep = planner._replacement(only[0], only, set())
    assert rep.kind == "drive_through" and rep.lot.name == "남산동 공영주차장"


# ---------- TMAP 한도 초과 ----------
class QuotaGateway(FixtureGateway):
    def transit(self, start, end, search_at, *, subway_only=False, day=None):
        self.transit_calls.append((start, end, search_at, subway_only))
        raise tmap.QuotaExceededError(tmap.QUOTA_MESSAGE)


def test_quota_exceeded_is_reported_once():
    wollong = StationGroup("seoul:1269", "월롱", ["경의중앙선"], WOLLONG, [lot(1, WOLLONG, walk=4)])
    req = PlanRequest(origin=ORIGIN, dest=DEST, depart_at=datetime(2026, 11, 20, 8, 0))
    r = Planner(FakeRepo([wollong]), QuotaGateway(), now=datetime(2026, 11, 19, 12, 0)).plan(req)
    assert r.quota_exceeded and len(r.notices) == 1 and "한도" in r.notices[0]
    assert r.skipped == [("월롱역", "대중교통 조회 한도 초과")]
    assert not r.transit_baseline.total_min and "한도" in r.transit_baseline.detail
    assert "한도" in render(r)


# ---------- 주차 상태 문구 3단계 ----------
def test_every_option_and_plan_b_has_parking_status(result):
    r, _ = result
    for o in r.options:
        assert o.parking_status is not None and o.parking_status.text
        if o.plan_b.lot is not None:
            assert o.plan_b.parking_status is not None


def test_live_lot_uses_realtime_wording():
    from engine.parking_status import LiveSnapshot

    planner, _, rank = make_planner()
    o = planner.result.options[rank - 1]
    assert not o.parking_status.live  # 실시간 연결이 없는 주차장
    live_lot = replace(o.lot, seoul_code="171721")
    planner.repo.live = {"171721": LiveSnapshot(3, 191, planner.now - timedelta(minutes=5))}
    s = planner._parking_status(live_lot, o.station, planner.now + timedelta(minutes=20))
    assert s.live and s.text == "지금 거의 찼어요" and "남은 3면" in s.basis
    planner.repo.live = {}


def test_replan_result_has_parking_status():
    planner, _, rank = make_planner()
    rp = planner.replan(rank, ["national:1"], now=datetime(2026, 11, 20, 9, 30))
    assert rp.switch.parking_status is not None and rp.option.parking_status is rp.switch.parking_status


def test_station_without_live_uses_ridership():
    planner, _, rank = make_planner()
    o = planner.result.options[rank - 1]
    planner.repo.riders = {"월롱": 230.0}  # 191면, 9시까지 하루 평균 누적 230명 → 여유
    s = planner._parking_status(o.lot, o.station, datetime(2026, 11, 20, 9, 0))
    assert not s.live and s.text == "평소엔 자리가 있는 시간이에요"
    planner.repo.riders = {}


def test_bus_paths_carry_wait_note(result):
    r, _ = result
    # 비교 기준: 대중교통만 경로가 버스를 타면 대기를 뺐다고 알린다
    assert (BUS_WAIT_NOTE in r.transit_baseline.detail) == ("버스" in r.transit_baseline.detail)
    # 지하철만 쓰는 월롱 카드에는 붙지 않는다
    wollong = next(o for o in r.options if o.station.name == "월롱")
    assert (BUS_WAIT_NOTE in wollong.warnings) == any(s.kind == "bus" for s in wollong.transit.steps)
    assert not re.search(r"확률|퍼센트|\d+\s*%", BUS_WAIT_NOTE)


# ---------- 머무는 시간 → 주차 시간 ----------
HOURLY = FeeRule(is_free=False, basic_minutes=60, basic_fee=1000, extra_unit_minutes=1, extra_unit_fee=10)


def plan_with(depart=datetime(2026, 11, 20, 8, 0), **kw):
    wollong = StationGroup("seoul:1269", "월롱", ["경의중앙선"], WOLLONG,
                           [lot(1, Point(WOLLONG.lat + 0.002, WOLLONG.lng), walk=4, fee=HOURLY)])
    req = PlanRequest(origin=ORIGIN, dest=DEST, depart_at=depart, **kw)
    r = Planner(FakeRepo([wollong]), FixtureGateway(), now=datetime(2026, 11, 19, 12, 0)).plan(req)
    return r, r.evaluated[0]


def test_stay_time_adds_round_trip_transit_to_station_parking():
    r, o = plan_with(stay_min=180)
    # 역 주차장: 주차 3분 + 도보·대중교통 왕복 + 머무는 3시간
    want = 180 + 2 * o.transit_min + 2 * o.lot.walk_min + 3
    assert o.cost.parking.basis == "computed" and o.cost.parking.stay_min == pytest.approx(want)
    assert o.cost.parking.amount == 1000 + 10 * math.ceil(want - 60)
    # 도착지 주차장: 대중교통 없이 머무는 시간 + 주차 3분 + 도보 왕복 4분씩
    assert r.drive_baseline.cost_detail.parking.stay_min == pytest.approx(180 + 3 + 2 * 4)


def test_stay_time_equals_the_same_return_time():
    _, by_stay = plan_with(stay_min=240)
    _, by_return = plan_with(return_at=by_stay.depart_at + timedelta(minutes=by_stay.total_min + 240))
    assert by_return.cost.parking.stay_min == pytest.approx(by_stay.cost.parking.stay_min)
    assert by_return.cost.total == by_stay.cost.total


def test_without_stay_time_keeps_the_assumed_nine_hours():
    _, o = plan_with()
    assert o.cost.parking.basis == "assumed_stay" and o.cost.parking.stay_min == 9 * 60


def test_stay_past_the_deadline_warns_and_keeps_the_service_day():
    _, short = plan_with(stay_min=120)
    assert not [w for w in short.warnings if "귀가 마감" in w]
    # 18시 출발, 7시간 머묾 → 새벽에 떠나지만 그날(20일) 막차·주차장 종료와 비교한다
    r, late = plan_with(depart=datetime(2026, 11, 20, 18, 0), stay_min=420)
    assert late.deadline.leave_by.date() == datetime(2026, 11, 20).date()
    assert [w for w in late.warnings if "귀가 마감" in w]


def test_return_after_midnight_is_checked_against_the_evening_before():
    """귀가 예정을 00:30으로 고르면 마감은 전날 밤이다. 다음 날 밤으로 잡으면 경고도 없고 알림이 하루 늦게 울린다."""
    _, o = plan_with(return_at=datetime(2026, 11, 21, 0, 30))
    assert o.deadline.leave_by.date() == datetime(2026, 11, 20).date()
    assert [w for w in o.warnings if "귀가 예정 00:30보다" in w]
    _, next_morning = plan_with(return_at=datetime(2026, 11, 21, 7, 0))  # 자고 아침에 돌아오면 그날 밤까지다
    assert next_morning.deadline.leave_by.date() == datetime(2026, 11, 21).date()
