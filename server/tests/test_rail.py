"""기차로 갈아타기: 탈 열차, 기차역 고르기, 돌아오는 막차 (engine/rail.py, service/rail_routes.py). 시각표는 만든 값이다."""

from datetime import date, datetime

import pytest

from adapters.http import NoRouteError, QuotaExceededError
from engine.deadline import NO_TRAIN_BACK_NOTE, return_deadline
from engine.models import RAIL, DayType, Hours, Lot, Point, StationGroup, Timetable, TransitPath, TransitStep
from engine.rail import (
    ITX, ITXC, KTX, MUGUNGHWA, RailData, RailTrain, earliest, fare_group, join, last_leg, legs, next_leg, pick_hubs,
    train_step, way_back,
)
from engine.transit import expected_min, outbound
from service.rail_routes import RailRoutes

M = 1 / 111_195  # 위도 1m
ORIGIN = Point(37.00, 127.00)
DAILY, WEEKDAYS = frozenset(range(7)), frozenset(range(5))
MON, SAT, SUN = 0, 5, 6


def north(km: float) -> Point:
    return Point(ORIGIN.lat + km * 1000 * M, ORIGIN.lng)


DEST = north(60)
POINTS = {"가": north(4), "나": north(15), "서울": north(58), "옆서울": north(55), "부산": north(-200)}


def hm(text: str) -> int:
    h, m = text.split(":")
    return int(h) * 60 + int(m)


def train(no, kind, *stops, days=DAILY):
    return RailTrain(no, kind, days, tuple((name, hm(at)) for name, at in stops))


SLOW = train("1", "무궁화호", ("부산", "04:00"), ("가", "08:00"), ("나", "08:15"), ("옆서울", "09:00"), ("서울", "09:10"))
FAST = train("2", "KTX", ("가", "08:20"), ("서울", "08:50"), days=WEEKDAYS)
NEXT = train("6", "ITX-마음", ("가", "10:00"), ("나", "10:10"), ("서울", "10:45"))
LATE = train("3", "무궁화호", ("가", "23:50"), ("나", "24:05"), ("서울", "24:50"))
DOWN = train("4", "무궁화호", ("서울", "20:00"), ("나", "20:55"), ("가", "21:10"), ("부산", "25:00"))
TRAINS = [SLOW, FAST, NEXT, LATE, DOWN]
DATA = RailData(TRAINS, POINTS, {(MUGUNGHWA, "가", "서울"): 4_800, (KTX, "가", "서울"): 9_000}, date(2026, 11, 1))


# ---------- 탈 열차 ----------
def take(start, end, ready, weekday=MON, *, trains=TRAINS):
    return next_leg(trains, start, end, ready if isinstance(ready, int) else hm(ready), weekday, 180)


def test_next_leg_takes_the_train_that_arrives_first():
    assert take("가", "서울", "07:55").no == "2"  # 나중에 떠나도 앞지르는 KTX
    assert take("가", "서울", "07:55", SAT).no == "1"  # 주말에는 그 KTX가 없다
    assert take("가", "서울", "08:21").no == "6"
    assert take("가", "부산", "20:00").no == "4"
    assert take("나", "가", "21:00") is None


def test_next_leg_does_not_wait_for_hours():
    assert take("가", "서울", "10:01") is None  # 다음 열차가 23:50이다
    assert take("가", "서울", "23:58") is None  # 막차가 끊겼다. 다음 날 08:00 열차를 기다리게 하지 않는다
    assert take("가", "서울", "01:00") is None


def test_next_leg_after_midnight():
    # 23:50에 가역을 떠난 열차는 나역에 다음 날 00:05에 선다
    leg = take("나", "서울", 24 * 60 + 2)
    assert (leg.no, leg.dep, leg.arr) == ("3", 24 * 60 + 5, 24 * 60 + 50)
    # 00:02에 길을 나섰으면 어제 떠난 그 열차를 탄다 (어제 다니는 날이어야 한다)
    early = take("나", "서울", 2)
    assert (early.no, early.dep) == ("3", 5)
    sunday_only = [train("9", "무궁화호", ("가", "23:50"), ("나", "24:05"), ("서울", "24:50"), days=frozenset({SUN}))]
    assert take("나", "서울", 2, MON, trains=sunday_only).dep == 5
    assert take("나", "서울", 2, SUN, trains=sunday_only) is None


@pytest.mark.parametrize("start", ["가", "나", "서울"])
@pytest.mark.parametrize("ready", ["00:02", "07:55", "08:10", "20:30", "24:01"])
def test_earliest_agrees_with_next_leg(start, ready):
    for weekday in (MON, SAT):
        at = earliest(TRAINS, start, hm(ready), weekday, 180)
        for end in POINTS:
            leg = take(start, end, ready, weekday)
            assert at.get(end) == (leg.arr if leg else None)


def test_last_leg():
    back = legs(TRAINS, "서울", "가", MON)
    assert last_leg(back).dep == hm("20:00")
    assert last_leg(back, hm("21:00")) is None  # 21:10에 닿는 열차뿐이다


@pytest.mark.parametrize("kind, group", [
    ("KTX", KTX), ("KTX-산천", KTX), ("KTX-이음", KTX), ("SRT", KTX), ("ITX-청춘", ITXC), ("ITX-마음", ITX),
    ("ITX-새마을", ITX), ("새마을호", ITX), ("무궁화호", MUGUNGHWA), ("누리로", MUGUNGHWA),
])
def test_fare_group(kind, group):
    assert fare_group(kind) == group


def test_fare_does_not_depend_on_direction():
    assert DATA.fare("무궁화호", "서울", "가") == DATA.fare("누리로", "가", "서울") == 4_800
    assert DATA.fare("ITX-청춘", "가", "서울") is None


# ---------- 기차역 고르기 ----------
def group(name, lots=True):
    at = POINTS[name]
    return StationGroup(f"rail:{name}", name, [], at, [Lot("L" + name, name, at, 100, 2)] if lots else [], RAIL, False)


def pick(groups, *, depart="07:30", data=DATA, origin=ORIGIN, **kw):
    rules = dict(depart_min=hm(depart), weekday=MON, radius_m=30_000, behind_ok_m=5_000, limit=3, arrivals=2,
                 reach_min=lambda g: 20, boarding_min=5, max_wait_min=180, transfer_min=7, onward_m_per_min=350) | kw
    return pick_hubs(origin, DEST, groups, data, **rules)


def test_pick_hubs_by_rough_total_time():
    hubs = pick([group("가"), group("나")])
    assert [h.group.name for h in hubs] == ["가", "나"]
    # 가역: 08:20 KTX → 서울 08:50 + 갈아타기 7분 + 2km. 07:30에 떠났으니 92.7분
    assert hubs[0].rough_min == pytest.approx(80 + 7 + 2_000 / 350, abs=0.1)
    assert hubs[0].arrivals == ["서울", "옆서울"]


def test_pick_hubs_rules():
    far, walkable = group("부산"), StationGroup("rail:가", "가", [], north(0.5), group("가").lots, RAIL, False)
    assert pick([far]) == []  # 반경 밖
    assert pick([walkable], min_from_origin_m=1_000) == []  # 걸어갈 역에는 차를 대지 않는다
    assert len(pick([walkable])) == 1  # '대중교통만'은 걸어가서 탄다
    assert pick([group("가")], depart="24:00") == []  # 막차가 끊겼다
    assert pick([group("가")], within_min=80) == []  # 비교 기준보다 한참 느릴 것 같으면 조회하지 않는다
    behind = POINTS["가"].lat
    assert len(pick([group("가")], origin=Point(behind + 4_000 * M, 127.0))) == 1  # 4km 뒤는 괜찮고
    assert pick([group("가")], origin=Point(behind + 9_000 * M, 127.0)) == []  # 9km 뒤는 돌아가는 길이다


def test_rare_train_does_not_take_an_arrival_place():
    """도착지에 더 가깝지만 몇 시간 뒤에나 가는 역(옥수)이 내릴 역 자리를 차지하지 않는다."""
    rare = train("5", "ITX-청춘", ("가", "10:30"), ("코앞", "11:30"))
    data = RailData([*TRAINS, rare], POINTS | {"코앞": north(59.5)}, {})
    assert pick([group("가")], data=data)[0].arrivals == ["서울", "옆서울"]


# ---------- 기차 + 대중교통 ----------
def onward(*steps, fare=1_550, unknown=""):
    return TransitPath(sum(s.minutes for s in steps), fare, list(steps), None, unknown)


def subway(minutes=10, start="서울", end="종로"):
    return TransitStep("subway", minutes, name="4호선", start=start, end=end, line="4호선", stops=[start, end])


def test_join_adds_fares_and_replaces_station_walk():
    step = train_step(take("가", "서울", "08:10"), hm("08:05"), 9_000)
    assert (step.name, step.wait_min, step.depart_min, step.arrive_min) == ("KTX 2", 15, hm("08:20"), hm("08:50"))
    p = join(step, 7, onward(TransitStep("walk", 4), subway(), TransitStep("walk", 3)), skip_lead=True)
    assert [(s.kind, s.minutes) for s in p.steps] == [("train", 30), ("walk", 7), ("subway", 10), ("walk", 3)]
    assert (p.fare, p.unknown_fare, p.has_train, p.subway_only) == (10_550, "", True, False)  # 환승 할인 없음


def test_join_reports_unknown_fares():
    step = train_step(take("가", "서울", "08:10"), hm("08:05"), None)
    assert join(step, 7, onward(subway()), skip_lead=True).unknown_fare == "기차"
    known = train_step(take("가", "서울", "08:10"), hm("08:05"), 9_000)
    assert join(known, 7, onward(subway(), fare=0, unknown="대중교통"), skip_lead=True).unknown_fare == "대중교통"


# ---------- RailRoutes ----------
class Find:
    """내린 역 → 도착지 대중교통 조회를 대신하고 무엇을 물었는지 적는다."""

    def __init__(self, error=None):
        self.calls, self.error = [], error

    def __call__(self, start, at_min):
        self.calls.append((start, at_min))
        if self.error:
            raise self.error
        return [onward(subway(start="옆서울" if start == POINTS["옆서울"] else "서울"))]


def routes(find, *, dest=DEST, weekday=MON, data=DATA):
    def best(paths, name, at_min):
        return min((outbound(p, name, at_min, {}, None, 0.5) for p in paths), key=lambda o: o.minutes)

    return RailRoutes(data, dest, weekday=weekday, weekday_back=weekday, find=find, best=best)


def hubs_of(r, *groups, depart="07:30", reach=20):
    return r.hubs(ORIGIN, list(groups), hm(depart), lambda g: reach, radius_m=30_000, limit=3)


def test_outbound_picks_the_fastest_train_and_arrival():
    find = Find()
    r = routes(find)
    hubs_of(r, group("가"))
    out = r.outbound("가", hm("07:50"))
    assert [s.name for s in out.path.steps if s.kind != "walk"] == ["KTX 2", "4호선"]
    assert out.first_wait == 30 and out.minutes == 30 + 30 + 7 + 10  # 08:20까지 + KTX + 갈아타기 + 4호선
    assert out.path.fare == 9_000 + 1_550
    assert {at for _, at in find.calls} == {hm("08:57"), hm("09:07")}  # 내려서 갈아탄 시각으로 조회한다


def test_outbound_again_without_new_lookups():
    """플랜 B·'자리 없어요': 늦게 닿으면 다음 열차로 다시 고르되 새로 조회하지 않는다."""
    find = Find()
    r = routes(find)
    hubs_of(r, group("가"))
    r.outbound("가", hm("07:50"))
    asked = len(find.calls)
    late = r.outbound("가", hm("08:30"), known_only=True)
    assert late.path.first_ride.name == "ITX-마음 6" and late.first_wait == 90
    assert r.outbound("가", hm("23:58"), known_only=True) is None
    assert len(find.calls) == asked


def test_hubs_do_not_share_path_objects():
    """기차역들을 동시에 계산하면서 경로에 대기를 채운다. 같은 경로 객체를 나눠 쓰면 실행 순서에 따라 결과가 달라진다."""
    r = routes(Find())
    hubs_of(r, group("가"), group("나"))
    a, b = r.outbound("가", hm("07:50")), r.outbound("나", hm("07:50"))
    assert not {id(s) for s in a.path.steps} & {id(s) for s in b.path.steps}


def test_arrival_within_walking_distance_is_not_looked_up():
    find = Find()
    r = routes(find, dest=Point(POINTS["서울"].lat + 700 * M, 127.0))
    hubs_of(r, group("가"))
    out = r.outbound("가", hm("07:50"))
    assert POINTS["서울"] not in [start for start, _ in find.calls]
    assert [s.kind for s in out.path.steps] == ["train", "walk", "walk"] and out.path.fare == 9_000


def test_no_onward_route_or_quota():
    r = routes(Find(NoRouteError("경로 없음")))
    hubs_of(r, group("가"))
    assert r.outbound("가", hm("07:50")) is None
    r = routes(Find(QuotaExceededError("한도")))
    hubs_of(r, group("가"))
    with pytest.raises(QuotaExceededError):
        r.outbound("가", hm("07:50"))


# ---------- 돌아오는 길 ----------
def table(start, nxt, end, *deps):
    key = ("4호선", start, nxt, end)
    return {key: Timetable(key, {DayType.WEEKDAY: [(hm(d), "끝") for d in deps]})}


def deadline(r, hub, lot, tables):
    paths, trains = r.back(hub)
    return return_deadline(service_date=date(2027, 1, 4), dt=DayType.WEEKDAY, lot=lot, return_paths=paths,
                           timetables=tables, trains=trains, buffer_min=10, wait_factor=0.5)


def test_last_train_back_decides_the_deadline():
    r = routes(Find())
    hubs_of(r, group("가"))
    r.outbound("가", hm("07:50"))
    lot = Lot("L", "주차장", POINTS["가"], 100, 2, hours=Hours(is_24h=True))
    tables = table("종로", "서울", "서울", "19:20", "19:35", "19:45") | table("종로", "옆서울", "옆서울", "19:20")
    d = deadline(r, "가", lot, tables)
    # 서울역 20:00 기차 - 갈아타기 7분 - 4호선 10분 → 19:43보다 먼저 떠나는 19:35 전철. 여유 10분을 빼고 5분 단위로 내린다
    assert (d.last_train, d.leave_by, d.limited_by) == (datetime(2027, 1, 4, 19, 35), datetime(2027, 1, 4, 19, 25), "last_train")


def test_lot_closing_before_the_last_train():
    r = routes(Find())
    hubs_of(r, group("가"))
    r.outbound("가", hm("07:50"))
    tables = table("종로", "서울", "서울", "19:20") | table("종로", "옆서울", "옆서울", "19:20")
    closes_early = Lot("L", "주차장", POINTS["가"], 100, 2, hours=Hours("06:00", "21:00"))  # 기차는 21:10에 닿는다
    d = deadline(r, "가", closes_early, tables)
    assert d.leave_by is None and "전에 돌아오는 기차가 없어요" in d.notes[0]
    closes_late = Lot("L", "주차장", POINTS["가"], 100, 2, hours=Hours("06:00", "22:00"))
    assert deadline(r, "가", closes_late, tables).leave_by == datetime(2027, 1, 4, 19, 10)


def test_no_train_back_that_day():
    r = routes(Find(), data=RailData([SLOW, FAST], POINTS, {}))
    hubs_of(r, group("가"))
    r.outbound("가", hm("07:50"))
    lot = Lot("L", "주차장", POINTS["가"], 100, 2, hours=Hours(is_24h=True))
    d = deadline(r, "가", lot, {})
    assert d.leave_by is None and NO_TRAIN_BACK_NOTE in d.notes


def test_way_back_reverses_the_trip():
    p = way_back(onward(subway(), TransitStep("walk", 3)), 7, "서울", "가", 70)
    assert [(s.kind, s.start, s.end) for s in p.steps] == [
        ("walk", "", ""), ("subway", "종로", "서울"), ("walk", "", ""), ("train", "서울", "가")]
    assert expected_min(p, 0.5) == 3 + 10 + 7 + 70
