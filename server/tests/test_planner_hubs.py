"""플래너: 기차역·광역버스 정류장·고속버스 터미널로 갈아타기 (PRD 계산 로직 1·2·6·7, 2027-01-02).

남쪽 출발지에서 북쪽으로 60km 떨어진 도착지로 가는 가상의 지도다. 실제 시각표나 응답은 쓰지 않는다.
"""

from datetime import date, datetime, timedelta

import pytest

from adapters.http import ExternalApiError, NoRouteError, QuotaExceededError
from api.serialize import plan_out, replan_out
from cli.plan import render
from engine.buses import CITY, EXPRESS, INTERCITY
from engine.geo import haversine_m
from engine.models import RAIL, Deadline, DriveLeg, FeeRule, Hours, Point, StationGroup, TransitPath, TransitStep
from engine.rail import KTX, MUGUNGHWA, RailData, RailTrain
from service.planner import EXPRESS_QUOTA_NOTICE, NO_RIDE, SEAT_NOTE, Planner, PlanRequest
from service.present import arrival, deadline_text

from .test_planner import FakeRepo, lot

M = 1 / 111_195  # 위도 1m
ORIGIN = Point(37.00, 127.00)


def north(km: float) -> Point:
    return Point(ORIGIN.lat + km * 1000 * M, ORIGIN.lng)


DEST = north(60)
RAIL_AT, STOP_AT, TERMINAL_AT, SUBWAY_AT, SEOUL = north(4), north(6), north(-2), north(12), north(57)
FREE, ALL_DAY = FeeRule(is_free=True), Hours(is_24h=True)
DAILY = frozenset(range(7))


def hm(text: str) -> int:
    h, m = text.split(":")
    return int(h) * 60 + int(m)


def train(no, kind, *stops):
    return RailTrain(no, kind, DAILY, tuple((name, hm(at)) for name, at in stops))


# 08:00에 떠나 가나역(4km)에 08:15쯤 닿는다
TRAINS = [train("201", "KTX", ("가나", "08:25"), ("서울", "08:55")),
          train("1201", "무궁화호", ("가나", "09:05"), ("서울", "09:55")),
          train("1202", "무궁화호", ("서울", "20:00"), ("가나", "20:50")),
          train("1204", "무궁화호", ("서울", "22:30"), ("가나", "23:20"))]
FARES = {(KTX, "가나", "서울"): 9_000, (MUGUNGHWA, "가나", "서울"): 4_800}


def walk(minutes):
    return TransitStep("walk", minutes)


def bus(minutes, start, at, *, cls=EXPRESS, vehicles=("M1", "M2"), fare=None, name=""):
    return TransitStep("bus", minutes, name=name or "버스 " + "·".join(vehicles[:3]), start=start, end="도착 정류장", bus_type=cls,
                       start_point=at, vehicles=list(vehicles), fare=fare)


def subway(minutes, start, end="도착"):
    return TransitStep("subway", minutes, name="1호선", start=start, end=end, line="1호선", stops=[start, end])


def path(*steps, fare=3_000, unknown=""):
    return TransitPath(sum(s.minutes for s in steps), fare, list(steps), None, unknown)


class Gateway:
    """출발 좌표마다 정해 둔 대중교통 경로를 준다. 값이 예외면 낸다."""

    def __init__(self, **changes):
        self.paths = {
            ORIGIN: lambda: [path(walk(4), bus(25, "집앞", ORIGIN, cls=CITY, vehicles=("7",)), walk(2),
                                  bus(80, "가나사거리", STOP_AT), walk(5))],
            STOP_AT: lambda: [path(walk(1), bus(70, "가나사거리", STOP_AT, vehicles=("M1", "M2", "5001", "5002")), walk(5))],
            SUBWAY_AT: lambda: [path(subway(85, "전철"), fare=2_200)],
            SEOUL: lambda: [path(walk(3), subway(10, "서울"), walk(4), fare=1_550)],
        } | changes.pop("paths", {})
        self.express = changes.pop("express", lambda: [path(
            walk(20), bus(75, "가종합버스터미널", TERMINAL_AT, cls=INTERCITY, vehicles=("가종합-서울경부",), fare=8_100, name="고속버스"),
            walk(8), fare=8_100)])
        self.fuel = changes.pop("fuel", lambda: (1_800.0, "가상 지역"))
        self.transit_calls, self.express_calls = [], []
        assert not changes

    def drive(self, origin, dest, depart_at):
        d = haversine_m(origin.lat, origin.lng, dest.lat, dest.lng) * 1.3
        return DriveLeg(d, round(d / 500), 0)

    def transit(self, start, end, search_at, *, subway_only=False, day=None):
        self.transit_calls.append((start, search_at))
        if start not in self.paths:
            raise NoRouteError("경로 없음")
        got = self.paths[start]()
        if subway_only:
            got = [p for p in got if p.subway_only]
        return got

    def express_bus(self, start, end, search_at):
        self.express_calls.append((start, end, search_at))
        return self.express()

    def timetable(self, key, hint_min=None):
        return None

    def fuel_price(self, address, fuel):
        return self.fuel()


def repo(**changes):
    subway_station = StationGroup("s:1", "전철", ["1호선"], SUBWAY_AT, [lot("sub", SUBWAY_AT, walk=2, fee=FREE, hours=ALL_DAY)])
    r = FakeRepo([subway_station])
    r.rail = RailData(TRAINS, {"가나": RAIL_AT, "서울": SEOUL}, FARES, date(2026, 11, 1))
    r.rail_stations = [StationGroup("rail:가나", "가나", [], RAIL_AT, [
        lot("rail1", RAIL_AT, walk=2, fee=FREE, hours=ALL_DAY, name="가나역 주차장"),
        lot("rail2", north(4.6), walk=9, fee=FREE, hours=ALL_DAY, name="가나역 제2주차장")], RAIL, False)]
    r.near = {STOP_AT: [lot("stop", STOP_AT, walk=3, fee=FREE, hours=ALL_DAY, name="사거리 공영주차장")],
              TERMINAL_AT: [lot("term", TERMINAL_AT, walk=4, fee=FREE, hours=ALL_DAY, name="터미널 공영주차장")]}
    for k, v in changes.items():
        setattr(r, k, v)
    return r


def planned(gw=None, r=None, **kw):
    gw = gw or Gateway()
    planner = Planner(r or repo(), gw, now=datetime(2027, 1, 3, 12, 0))
    req = dict(origin=ORIGIN, dest=DEST, origin_label="집", dest_label="회사", depart_at=datetime(2027, 1, 4, 8, 0),
               stay_min=480) | kw
    return planner.plan(PlanRequest(**req)), planner, gw


def by_label(result):
    return {o.station.label: o for o in result.evaluated}


# ---------- 결과 카드 ----------
def test_every_kind_of_place_is_compared():
    r, _, _ = planned()
    assert set(by_label(r)) == {"전철역", "가나역", "가나사거리 정류장", "가종합버스터미널"}
    assert r.options[0].station.label == "가나역"  # KTX가 가장 빠르다
    assert all(o.plan_b and o.deadline for o in r.options)
    text = render(r)
    assert "가나역 경유 (KTX)" in text and "가종합버스터미널 경유 (고속버스)" in text


def test_train_option():
    o = by_label(planned()[0])["가나역"]
    # 운전 10분 + 주차 3분 + 도보 2분 → 08:15, 08:25 KTX → 서울 08:55 → 갈아타기 7분 → 1호선 대기 5분 + 10분 → 도보 4분
    assert (o.drive.duration_min, o.first_wait_min, o.transit_min) == (10, 10, 10 + 30 + 7 + 5 + 10 + 4)
    assert o.arrive_at == datetime(2027, 1, 4, 9, 21)
    assert o.cost.transit == 2 * (9_000 + 1_550) and o.cost.complete
    assert o.station.lines == ["KTX"]
    assert any(SEAT_NOTE in w and "2026-11-01" in w for w in o.warnings)
    # 돌아오는 막차는 서울 22:30 무궁화호. 1호선 시각표가 없어도 걸리는 시간(도보 4 + 대기 5 + 10 + 도보 3 + 갈아타기 7)을 뺀다
    assert o.deadline.last_train == datetime(2027, 1, 4, 22, 1)
    assert (o.deadline.leave_by, o.deadline.limited_by) == (datetime(2027, 1, 4, 21, 50), "last_train")


def test_bus_stop_option():
    r, _, gw = planned()
    o = by_label(r)["가나사거리 정류장"]
    assert o.station.kind == "bus_stop" and o.station.lines == ["M1", "M2", "5001"]
    assert o.first_wait_min == 3  # 네 노선 중 먼저 오는 것: 10 ÷ 4는 3분보다 짧아 3분으로 본다
    assert STOP_AT in [start for start, _ in gw.transit_calls]  # 차로 닿는 시각에 타는 버스를 다시 확인한다
    assert any("버스 대기는 3분으로 어림" in w for w in o.warnings)
    assert o.deadline.leave_by is None and any("막차" in n for n in o.deadline.notes)
    assert o.parking_status.level == "caution"  # 정류장 이름과 같은 역의 승차 인원을 쓰지 않는다


def test_express_bus_terminal_option():
    r, _, gw = planned()
    o = by_label(r)["가종합버스터미널"]
    assert o.station.kind == "terminal" and o.station.lines == ["고속버스"]
    assert o.cost.transit == 2 * 8_100 and o.first_wait_min == 15
    assert len(gw.express_calls) == 1  # TMAP은 검색 한 번에 한 건만 쓴다
    assert TERMINAL_AT not in [start for start, _ in gw.transit_calls]


def test_short_trips_do_not_ask_for_express_buses():
    _, _, gw = planned(dest=north(40))
    assert gw.express_calls == []


def test_stop_without_a_good_lot_is_not_offered():
    r, _, _ = planned(r=repo(near={STOP_AT: [lot("small", STOP_AT, walk=3, cap=8)]}))
    assert "가나사거리 정류장" not in by_label(r)


def test_works_without_rail_data():
    r, _, _ = planned(r=repo(rail=None))
    assert "가나역" not in by_label(r) and r.options


# ---------- 대중교통만 ----------
def test_transit_only_may_take_the_train():
    """기차역까지 걸어가거나 버스로 가서 기차를 타는 길도 '대중교통만'이다."""
    near = north(0.5)
    data = RailData(TRAINS, {"가나": near, "서울": SEOUL}, FARES, date(2026, 11, 1))
    stations = [StationGroup("rail:가나", "가나", [], near, [lot("rail1", near, walk=2, fee=FREE, hours=ALL_DAY)], RAIL, False)]
    r, _, _ = planned(r=repo(rail=data, rail_stations=stations))
    assert [s.kind for s in r.transit_baseline.transit.steps] == ["walk", "train", "walk", "subway", "walk"]
    assert r.transit_baseline.cost == 2 * (9_000 + 1_550)
    assert "가나역" not in by_label(r)  # 500m 앞의 역에 차를 대라고 하지 않는다


def test_transit_only_prefers_a_sure_train_over_an_unknown_bus():
    """시내버스는 대기를 빼고 계산해서, 2분 빨라 보인다고 고르면 실제로는 더 늦는다."""
    paths = {ORIGIN: lambda: [path(walk(2), subway(60, "전철"), walk(8)),
                              path(walk(2), subway(50, "전철"), bus(16, "역앞", DEST, cls=CITY, vehicles=("7",)))]}
    r, _, _ = planned(Gateway(paths=paths, express=lambda: []), repo(rail=None))
    assert [s.kind for s in r.transit_baseline.transit.steps] == ["walk", "subway", "walk"]


# ---------- 플랜 B ----------
def test_plan_b_waits_for_the_next_train():
    """주차장이 차서 옮기면 08:25 KTX를 놓치고 09:05 무궁화호를 탄다."""
    o = by_label(planned()[0])["가나역"]
    b = o.plan_b
    assert b.kind == "same_station" and b.lot.name == "가나역 제2주차장"
    # 옮기기 3분 + 도보 9분 → 08:25에 닿아 KTX를 놓친다. 무궁화호는 서울에 한 시간 늦게 닿는다
    assert b.extra_min == 60


def test_plan_b_skips_a_station_with_no_train_left():
    last = RailData([TRAINS[0]], {"가나": RAIL_AT, "서울": SEOUL}, FARES, date(2026, 11, 1))
    o = by_label(planned(r=repo(rail=last))[0])["가나역"]
    assert o.plan_b.kind == "next_station" and o.plan_b.station.label != "가나역"


def test_replan_at_a_train_station():
    r, planner, gw = planned()
    rank = next(i for i, o in enumerate(r.options, 1) if o.station.label == "가나역")
    asked = len(gw.transit_calls) + len(gw.express_calls)
    rp = planner.replan(rank, ["national:rail1"], now=datetime(2027, 1, 4, 8, 12))
    assert rp.switch.lot.name == "가나역 제2주차장"
    assert rp.option.transit.first_ride.name == "무궁화호 1201"
    assert len(gw.transit_calls) + len(gw.express_calls) == asked  # 새로 조회하지 않는다
    out = replan_out(rp, "p", rank, planner.req, planner.dt)
    assert out["current"]["kind_label"] == "같은 역 다른 주차장" and out["current"]["station"]["label"] == "가나역"


def test_replan_long_before_leaving_uses_the_planned_time():
    """전날 새벽에 미리 눌러 봐도 지금(막차 뒤)이 아니라 계획대로 도착한 때로 계산한다: 처음 보여준 플랜 B와 같다."""
    r, planner, _ = planned()
    for rank, o in enumerate(r.options, 1):
        rp = planner.replan(rank, [o.lot.lot_id], now=datetime(2027, 1, 3, 2, 30))
        assert (rp.switch.kind, rp.switch.label, rp.switch.extra_min) == (o.plan_b.kind, o.plan_b.label, o.plan_b.extra_min)


def test_no_deadline_is_not_called_a_failure():
    """24시간 주차장에 두고 운전해서 돌아오면 마감이 없는 것이지, 계산하지 못한 것이 아니다."""
    d = Deadline(None, None, None, "open", ["24시간 주차장이라 귀가 마감이 없어요"])
    assert deadline_text(d) == "24시간 주차장이라 귀가 마감이 없어요"
    assert deadline_text(None) == "귀가 마감을 계산하지 못했어요"


def test_deadline_before_arrival_is_not_an_instruction():
    """저녁에 나서서 도착하기도 전에 지나는 마감은 '몇 시까지 출발하세요'라고 하지 않는다."""
    places = repo(rail=None, near={})
    places.groups = [StationGroup("s:1", "전철", ["1호선"], SUBWAY_AT, [
        lot("sub", SUBWAY_AT, walk=2, fee=FREE, hours=Hours(weekday_open="08:00", weekday_close="18:00"))])]
    for hour, text in [(8, "까지 도착지에서 출발하세요"), (18, "도착하기 전에 귀가 마감")]:
        r, _, _ = planned(Gateway(express=lambda: []), places, depart_at=datetime(2027, 1, 4, hour, 0), stay_min=None)
        o = r.options[0]
        assert (o.deadline.leave_by <= o.arrive_at) is (hour == 18)
        assert text in plan_out(r)["options"][0]["deadline"]["text"] and text in render(r)
    # 머무는 시간이나 귀가 예정 시각을 넣어도 같은 말을 두 번 하지 않는다
    for back in ({"stay_min": 120}, {"stay_min": None, "return_at": datetime(2027, 1, 4, 23, 0)}):
        r, _, _ = planned(Gateway(express=lambda: []), places, depart_at=datetime(2027, 1, 4, 18, 0), **back)
        assert not [w for w in r.options[0].warnings if "마감" in w]


def test_drive_baseline_warns_about_a_late_return_too():
    """도착지 주차장이 돌아올 때보다 일찍 닫으면 '자가용으로 끝까지'에도 환승 카드와 같은 경고를 붙인다."""
    places = repo(rail=None, near={}, dest_lots=lambda dest, radius_m: [
        lot("dest", dest, walk=2, fee=FREE, hours=Hours(weekday_open="08:00", weekday_close="18:00"))])

    def warned(**back):
        r, _, _ = planned(Gateway(express=lambda: []), places, **back)
        return [w for w in plan_out(r)["baselines"][0]["route"]["warnings"] if "마감" in w]

    assert warned(stay_min=None, return_at=datetime(2027, 1, 4, 20, 0)) == ["귀가 예정 20:00보다 마감 17:45이 빨라요"]
    assert len(warned(stay_min=600)) == 1
    assert warned(stay_min=60) == warned(stay_min=None) == []


# ---------- 막차 뒤·첫차 전 ----------
def test_nothing_to_ride_at_night():
    """새벽 1시에는 다니지 않는 전철과 버스를 안내하지 않고, 고속버스를 찾느라 TMAP 횟수를 쓰지도 않는다."""
    r, _, gw = planned(r=repo(rail=None), depart_at=datetime(2027, 1, 4, 1, 0))
    assert r.options == [] and r.no_ride == ["전철역"] and r.skipped == [] and not r.quota_exceeded
    assert r.drive_baseline.total_min and r.transit_baseline.total_min is None
    assert gw.express_calls == []
    out = plan_out(r)
    assert out["no_ride"] == ["전철역"]
    assert [(b["no_ride"], b["ok"]) for b in out["baselines"]] == [(False, True), (True, False)]
    assert "막차가 끊겨 뺀 곳: 전철역" in render(r) and NO_RIDE in render(r)


def test_first_train_wait_is_counted_early_in_the_morning():
    """첫차 전에 역에 닿으면 배차 간격의 절반이 아니라 첫차(시각표를 모르면 05:30)까지 기다린다."""
    o = by_label(planned(r=repo(rail=None), depart_at=datetime(2027, 1, 4, 4, 30))[0])["전철역"]
    reached = hm("04:30") + o.drive.duration_min + o.park_min + o.lot.walk_min
    assert hm("05:00") < reached < hm("05:30")
    assert o.first_wait_min == hm("05:30") - reached and o.transit_min == 85 + o.first_wait_min


def test_night_bus_still_runs():
    """심야버스는 밤에 탄다. 낮에는 어댑터가 미리 거른다."""
    night = {SUBWAY_AT: lambda: [path(subway(85, "전철")), path(bus(95, "전철역앞", SUBWAY_AT, vehicles=("3100N",)))]}
    r, _, _ = planned(Gateway(paths=night), repo(rail=None), depart_at=datetime(2027, 1, 4, 1, 0))
    assert by_label(r)["전철역"].transit.first_ride.vehicles == ["3100N"] and r.no_ride == []


def test_replan_after_the_last_train_offers_driving():
    """옮기는 사이 막차가 끊기면 같은 역 다른 주차장이나 다른 역으로 보내지 않는다."""
    lots = [lot("sub", SUBWAY_AT, walk=2, fee=FREE, hours=ALL_DAY), lot("sub2", north(12.5), walk=6, fee=FREE, hours=ALL_DAY)]
    r = repo(rail=None, near={})
    r.groups = [StationGroup("s:1", "전철", ["1호선"], SUBWAY_AT, lots)]
    result, planner, _ = planned(Gateway(express=lambda: []), r, depart_at=datetime(2027, 1, 4, 23, 0))
    assert result.options[0].plan_b.kind == "same_station"  # 23:30쯤이면 아직 다닌다
    rp = planner.replan(1, ["national:sub"], now=datetime(2027, 1, 4, 23, 55))
    assert rp.switch.kind == "drive_through"


# ---------- 조회 실패 ----------
def test_express_quota_only_adds_a_notice():
    def out_of_quota():
        raise QuotaExceededError("한도")

    r, _, _ = planned(Gateway(express=out_of_quota))
    assert EXPRESS_QUOTA_NOTICE in r.notices and not r.quota_exceeded
    assert "가종합버스터미널" not in by_label(r) and "가나역" in by_label(r)



@pytest.mark.parametrize("error, quota", [(ExternalApiError("HTTP 500"), False), (QuotaExceededError("한도"), True)])
def test_failing_place_is_left_out(error, quota):
    """덤으로 찾은 곳은 계산하지 못해도 '계산하지 못한 곳'에 적지 않는다. 한도 초과만 알린다."""
    def fail():
        raise error

    r, _, _ = planned(Gateway(paths={SEOUL: fail}))
    assert "가나역" not in by_label(r) and r.skipped == [] and r.quota_exceeded is quota
    assert "전철역" in by_label(r)


def test_fuel_price_failure_does_not_stop_the_search():
    def fail():
        raise ExternalApiError("HTTP 500")

    r, _, _ = planned(Gateway(fuel=fail))
    assert r.options and r.fuel_price == 1_800
    assert any("유가를 불러오지 못해 리터당 1,800원" in n for n in r.notices)


# ---------- 앱이 받는 JSON ----------
def test_json_for_places_trains_and_unknown_fares():
    unknown = {STOP_AT: lambda: [path(bus(90, "가나사거리", STOP_AT, cls=INTERCITY, vehicles=("8366",), name="시외버스 8366"), walk(3),
                                      fare=0, unknown="시외버스")]}
    r, _, _ = planned(Gateway(paths=unknown))
    out = {o["station"]["label"]: o for o in plan_out(r)["options"]}
    rail = out["가나역"]
    assert rail["station"]["kind"] == "rail" and rail["transit"]["steps"][0] == {
        "kind": "train", "kind_label": "기차", "minutes": 30, "wait_min": 10, "start_at": "2027-01-04T08:15", "name": "KTX 201",
        "start": "가나", "end": "서울", "bus_type": "", "depart_at": "08:25", "arrive_at": "08:55"}
    assert rail["timeline"][1]["detail"].startswith("가나역 주차장 → 가나역 · 도보")
    assert "08:25 출발까지 10분 포함" in rail["timeline"][2]["detail"]
    assert rail["cost"]["missing"] == [] and rail["cost"]["missing_label"] == ""
    stop = out["가나사거리 정류장"]
    assert (stop["cost"]["complete"], stop["cost"]["missing_label"]) == (False, "시외버스 요금 별도")
    assert (stop["cost"]["transit"], stop["cost"]["transit_unknown"]) == (0, "시외버스")
    assert stop["plan_b"]["kind_label"] in ("근처 다른 주차장", "다른 환승 지점")


def test_json_step_times_add_up_to_the_arrival():
    """갈아탈 때 기다리는 시간도 구간에 적는다. 빼먹으면 노선도의 시각이 도착 시각보다 한참 이르게 나온다."""
    out = plan_out(planned()[0])
    routes = {o["station"]["label"]: o for o in out["options"]} | {"대중교통만": out["baselines"][1]["route"]}
    for name, r in routes.items():
        last = r["transit"]["steps"][-1]
        end = datetime.fromisoformat(last["start_at"]) + timedelta(minutes=last["wait_min"] + last["minutes"])
        assert abs(end - datetime.fromisoformat(r["arrive_at"])) <= timedelta(minutes=1), name
    steps = [(s["kind"], s["start_at"][-5:], s["wait_min"], s["minutes"]) for s in routes["가나역"]["transit"]["steps"]]
    # 08:25 KTX → 08:55 서울, 갈아타기 7분, 1호선 대기 5분
    assert steps == [("train", "08:15", 10, 30), ("walk", "08:55", 0, 7), ("subway", "09:02", 5, 10), ("walk", "09:17", 0, 4)]


def test_json_has_the_wait_of_every_bus():
    """처음 타는 버스만이 아니라 갈아타는 광역버스의 대기(두 노선이라 5분)도 적는다."""
    out = plan_out(planned(Gateway(express=lambda: []))[0])
    steps = out["baselines"][1]["route"]["transit"]["steps"]
    assert [(s["name"], s["wait_min"]) for s in steps if s["kind"] == "bus"] == [("버스 7", 0), ("버스 M1·M2", 5)]


def test_arrival_matches_the_shown_total():
    """'총 N분'과 도착 시각이 1분 어긋나지 않는다 (107.6분이면 108분으로 보이고 도착도 108분 뒤다)."""
    r = planned(Gateway(paths={SUBWAY_AT: lambda: [path(subway(84.6, "전철"))]}))[0]
    for o in plan_out(r)["options"]:
        shown = datetime.fromisoformat(o["arrive_at"]) - datetime.fromisoformat(o["depart_at"])
        assert shown == timedelta(minutes=o["total_min"]), o["station"]["label"]
    subway_option = next(o for o in r.options if o.station.label == "전철역")
    assert subway_option.total_min % 1 and f"→ {arrival(r.depart_at, subway_option.total_min):%H:%M} 도착" in render(r)


def test_stay_warning_agrees_with_the_shown_arrival():
    """경고의 떠나는 시각은 카드의 도착 시각 + 머무는 시간이다 (10:18 도착, 12시간 머묾인데 22:17이라고 하지 않는다)."""
    places = repo(rail=None, near={})
    places.groups = [StationGroup("s:1", "전철", ["1호선"], SUBWAY_AT, [
        lot("sub", SUBWAY_AT, walk=2, fee=FREE, hours=Hours(weekday_open="08:00", weekday_close="18:00"))])]
    gw = Gateway(paths={SUBWAY_AT: lambda: [path(subway(84.6, "전철"))]}, express=lambda: [])
    o = plan_out(planned(gw, places, stay_min=480)[0])["options"][0]
    leave = datetime.fromisoformat(o["arrive_at"]) + timedelta(minutes=480)
    assert [w for w in o["warnings"] if f"머무는 시간대로면 {leave:%H:%M}에 떠나는데" in w]


def test_cheap_order_puts_unknown_fares_last():
    """요금을 모르는 시외버스가 0원으로 계산돼 맨 위에 오지 않는다."""
    unknown = {STOP_AT: lambda: [path(bus(90, "가나사거리", STOP_AT, cls=INTERCITY, vehicles=("8366",)), fare=0, unknown="시외버스")]}
    r, _, _ = planned(Gateway(paths=unknown), order="cheap")
    assert r.options[-1].station.label == "가나사거리 정류장" and not r.options[-1].cost.complete
    assert "대중교통 요금 정보 없음" in render(r)
