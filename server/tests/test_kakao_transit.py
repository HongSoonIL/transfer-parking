"""카카오 대중교통 어댑터와 '카카오 기본·TMAP 보조' 게이트웨이. 실제 API는 부르지 않는다.
카카오 응답은 운영정책(재배포 금지) 때문에 형식만 같은 가짜 응답이다 (data/fixtures/kakao_transit/make_fixtures.py)."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from adapters import kakao_transit, tmap
from adapters.cache import ResponseCache
from adapters.http import ExternalApiError, NoRouteError, QuotaExceededError
from engine.models import DayType, Point
from service import gateway as gw_mod
from service.gateway import LiveGateway

WOLLONG = Point(37.796188, 126.792587)
DEST = Point(37.5609, 126.9863)
WEEKDAY_8 = datetime(2026, 12, 22, 8, 0)  # 화요일
SATURDAY_8 = datetime(2026, 12, 26, 8, 0)


@pytest.fixture
def raw(load_fixture):
    return load_fixture("kakao_transit/routes_wollong_to_myeongdong.json")


def parse(raw, at=WEEKDAY_8, day=None, **kw):
    return kakao_transit.parse_routes(raw, WOLLONG, DEST, at, day, **kw)


# ---------- 파싱 ----------
def test_subway_route(raw):
    p = next(p for p in parse(raw) if p.subway_only)
    assert [s.name for s in p.steps if s.kind != "walk"] == ["경의중앙선", "GTX-A", "4호선"]
    first = p.first_ride
    assert (first.start, first.end, first.minutes) == ("월롱", "대곡", 28)
    assert first.timetable_key == ("경의중앙선", "월롱", "금촌", "대곡")
    assert first.interval_min is None  # 배차 간격은 시각표에서 채운다
    assert p.leading_walk_min == 0  # 지하철 구간이 역 중심에서 시작한다 (3m는 도보로 넣지 않음)
    assert p.fare == 4200 and p.fare_range is None


def test_total_is_step_sum_plus_first_and_last_walk(raw):
    """응답 totalTime(대기 등이 섞임)은 쓰지 않고, 구간 합 + 처음·마지막 도보."""
    subway, _, bus_only = parse(raw)
    assert subway.total_min == 28 + 8 + 12 + 8 + 4  # 처음·마지막 도보 없음 (응답 totalTime은 63분)
    assert raw["routes"][0]["properties"]["totalTime"] == 63 * 60
    for p in parse(raw):
        assert p.total_min == pytest.approx(sum(s.minutes for s in p.steps))
    assert [s.kind for s in bus_only.steps] == ["walk", "bus", "walk"]
    assert bus_only.steps[0].minutes == pytest.approx(1.7, abs=0.2)  # 약 90m × 1.3 ÷ 70m/분
    assert bus_only.steps[-1].minutes == pytest.approx(12.6, abs=0.5)  # 약 680m


def test_bus_type_from_first_vehicle(raw):
    """버스 색 구분: 그 시각에 탈 수 있는 첫 버스의 종류. 지하철은 빈 글자."""
    subway, mixed, bus_only = parse(raw)
    assert all(s.bus_type == "" for s in subway.steps)
    bus = next(s for s in mixed.steps if s.kind == "bus")
    assert bus.name == "버스 421·507" and bus.bus_type == "seoul_trunk"  # 심야 버스는 낮에 빠진다
    assert bus.reversed().bus_type == "seoul_trunk"
    assert next(s for s in bus_only.steps if s.kind == "bus").bus_type == "express"  # 직행


def test_fare_range_uses_high_side(raw):
    p = parse(raw)[1]
    assert p.fare == 3300 and p.fare_min == 2250 and p.fare_range == (2250, 3300)
    assert p.reversed().fare_range == (2250, 3300)


@pytest.mark.parametrize("fare, expected", [
    ({"value": 1500}, (1500, None)), ({"min": 2250, "max": 3300}, (3300, 2250)),
    ({"min": 2000, "max": 2000}, (2000, None)), ({"max": 2800}, (2800, None)), (None, (0, None)),
])
def test_fare_shapes(fare, expected):
    assert kakao_transit._fare(fare) == expected


def test_unknown_mode_route_is_dropped(raw):
    assert all(p.fare != 9900 for p in parse(raw))
    assert len(parse(raw)) == 3


# ---------- 검색 시각 반영 ----------
def test_night_bus_only_at_night(raw):
    day_bus = next(s for s in parse(raw)[1].steps if s.kind == "bus")
    assert day_bus.name == "버스 421·507"
    # 22:50에 떠나면 버스 구간(지하철 56분 + 도보 7분 뒤)은 23:53에 타서 심야 버스도 탄다
    night_bus = next(s for s in parse(raw, datetime(2026, 12, 22, 22, 50))[1].steps if s.kind == "bus")
    assert "반딧불이01(심야)" in night_bus.name


def test_day_buses_are_left_out_late_at_night():
    """새벽에는 한 구간에 같이 적힌 낮 버스를 빼고 심야 버스만 적는다. 낮 버스뿐이면 첫차를 기다리는 것은 엔진이 본다."""
    both = one_route(("BUS", 40, [("421", "간선"), ("N61", "간선"), ("3100N", "직행")]))
    assert parse(both, datetime(2026, 12, 22, 2, 0))[0].first_ride.vehicles == ["N61", "3100N"]
    assert parse(both, WEEKDAY_8)[0].first_ride.vehicles == ["421"]
    assert parse(both, datetime(2026, 12, 22, 23, 30))[0].first_ride.vehicles == ["421", "N61", "3100N"]
    day_only = one_route(("BUS", 40, [("421", "간선")]))
    assert parse(day_only, datetime(2026, 12, 22, 2, 0))[0].first_ride.vehicles == ["421"]


def test_weekday_only_bus_dropped_on_weekend(raw):
    assert len(parse(raw, SATURDAY_8)) == 2
    assert len(parse(raw, WEEKDAY_8, DayType.HOLIDAY)) == 2  # 평일 공휴일은 day로 넘긴다


@pytest.mark.parametrize("name, at, day, ok", [
    ("N16(심야)", datetime(2026, 12, 22, 23, 30), DayType.WEEKDAY, True),
    ("N16(심야)", datetime(2026, 12, 22, 4, 59), DayType.WEEKDAY, True),
    ("N16(심야)", datetime(2026, 12, 22, 5, 0), DayType.WEEKDAY, False),
    ("7111(평일)", WEEKDAY_8, DayType.SATURDAY, False),
    ("1100(주말)", WEEKDAY_8, DayType.WEEKDAY, False),
    ("1100(주말)", SATURDAY_8, DayType.SATURDAY, True),
    ("9710-1(출근)", WEEKDAY_8, DayType.WEEKDAY, True),
    ("9710-1(출근)", datetime(2026, 12, 22, 18, 0), DayType.WEEKDAY, False),
    ("9710-1(출근)", SATURDAY_8, DayType.SATURDAY, False),  # 출퇴근 버스는 평일에만 다닌다
    ("M4130(퇴근)", WEEKDAY_8, DayType.WEEKDAY, False),
    ("M4130(퇴근)", datetime(2026, 12, 22, 18, 0), DayType.WEEKDAY, True),
    ("M5107(평일 출퇴근)", datetime(2026, 12, 22, 18, 0), DayType.WEEKDAY, True),
    ("M5107(평일 출퇴근)", datetime(2026, 12, 22, 13, 0), DayType.WEEKDAY, False),
    ("9802(공휴일제외)", WEEKDAY_8, DayType.WEEKDAY, True),
    ("9802(공휴일제외)", WEEKDAY_8, DayType.HOLIDAY, False),
    ("1550(토요일)", SATURDAY_8, DayType.SATURDAY, True),
    ("1550(토요일)", SATURDAY_8, DayType.HOLIDAY, False),
    ("N61", WEEKDAY_8, DayType.WEEKDAY, False),  # 표시가 없어도 N버스는 심야에만 다닌다
    ("3100N", WEEKDAY_8, DayType.WEEKDAY, False),  # 경기도는 번호 끝에 N을 붙인다
    ("8100(예약)", WEEKDAY_8, DayType.WEEKDAY, True),  # 모르는 표시는 탄다고 본다
    ("104", WEEKDAY_8, DayType.WEEKDAY, True),
])
def test_available(name, at, day, ok):
    assert kakao_transit.available(name, at, day) is ok


def one_route(*steps, fare=None):
    """구간 [(종류, 분, [(버스 이름, 종류)])]으로 만든 응답."""
    def step(i, kind, minutes, vehicles):
        at = [WOLLONG.lng + i * 0.01, WOLLONG.lat]
        return {"properties": {"type": kind, "time": minutes * 60, "stops": [{"name": f"{i}번"}, {"name": f"{i + 1}번"}],
                               "vehicles": [{"name": n, "type": t} for n, t in vehicles]},
                "path": {"points": [at, [at[0] + 0.01, at[1]]]}}

    return {"routes": [{"properties": {"fare": fare}, "steps": [step(i, *s) for i, s in enumerate(steps)]}]}


def test_intercity_bus_fare_is_unknown_not_zero():
    """시외버스가 들어간 경로는 요금이 오지 않는다. 0원으로 보이면 늘 가장 싼 경로가 된다."""
    alone = parse(one_route(("BUS", 90, [("8366", "시외")])))[0]
    assert (alone.fare, alone.unknown_fare) == (0, "시외버스")
    assert alone.first_ride.name == "시외버스 8366" and alone.first_ride.bus_type == "intercity"
    mixed = parse(one_route(("SUBWAY", 20, [("분당선", "")]), ("BUS", 90, [("8366", "시외")])))[0]
    assert mixed.unknown_fare == "대중교통"  # 함께 타는 지하철 요금도 모른다
    assert parse(one_route(("BUS", 40, [("M4130", "광역")]), fare={"value": 3_200}))[0].unknown_fare == ""


def test_bus_step_has_every_vehicle_and_its_stop():
    """환승 지점을 찾는 데 쓴다: 탈 수 있는 버스 전부와 타는 곳 좌표. 화면 이름에는 세 개까지만 적는다."""
    names = [("M4130", "광역"), ("M4108", "광역"), ("4102", "직행"), ("5004", "직행"), ("N61", "간선")]
    s = parse(one_route(("BUS", 40, names), fare={"value": 3_200}))[0].first_ride
    assert s.vehicles == ["M4130", "M4108", "4102", "5004"] and s.name == "버스 M4130·M4108·4102"
    assert s.start_point == WOLLONG and (s.start, s.bus_type) == ("0번", "express")


def test_subway_only_filter(raw):
    only = parse(raw, subway_only=True)
    assert len(only) == 1 and only[0].subway_only


def test_no_route_when_nothing_runs(raw):
    raw = {**raw, "routes": [raw["routes"][2]]}  # 평일 전용 버스만
    with pytest.raises(NoRouteError):
        parse(raw, SATURDAY_8)


def test_status_errors():
    with pytest.raises(NoRouteError):
        kakao_transit._raise_status({"status": "NO_RESULTS"})
    with pytest.raises(NoRouteError):
        kakao_transit._raise_status({"status": "EQUAL_POINTS"})
    with pytest.raises(ExternalApiError):
        kakao_transit._raise_status({"status": "INVALID_REQUEST"})


def test_quota_stops_calls_for_the_day(monkeypatch):
    calls = []

    def get_json(*a, **kw):
        calls.append(1)
        raise ExternalApiError('HTTP 400: {"code":-10,"msg":"API limit has been exceeded."}')

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-key")
    monkeypatch.setattr(kakao_transit, "get_json", get_json)
    monkeypatch.setattr(kakao_transit, "_quota_hit_on", None)
    with pytest.raises(QuotaExceededError):
        kakao_transit.fetch_routes(WOLLONG, DEST)
    assert kakao_transit.quota_exhausted()
    with pytest.raises(QuotaExceededError):
        kakao_transit.fetch_routes(WOLLONG, DEST)
    assert len(calls) == 1  # 한도를 넘은 뒤에는 부르지 않는다


# ---------- 게이트웨이: 카카오 기본 · TMAP 보조 ----------
class Calls:
    def __init__(self, monkeypatch, *, kakao, tmap_result, tmap_key="test-key"):
        self.kakao, self.tmap = [], []

        def fake_kakao(start, end):
            self.kakao.append((start, end))
            if isinstance(kakao, Exception):
                raise kakao
            return kakao

        def fake_tmap(start, end, at):
            self.tmap.append((start, end, at))
            if isinstance(tmap_result, Exception):
                raise tmap_result
            return tmap_result

        monkeypatch.setattr(kakao_transit, "fetch_routes", fake_kakao)
        monkeypatch.setattr(tmap, "fetch_routes", fake_tmap)
        monkeypatch.setenv("TMAP_APP_KEY", tmap_key)


@pytest.fixture
def gateway():
    return LiveGateway(ResponseCache(None, enabled=False))


@pytest.fixture
def tmap_raw(load_fixture):
    return load_fixture("tmap/routes_wollong_to_myeongdong.json")


def test_kakao_first(monkeypatch, gateway, raw, tmap_raw):
    c = Calls(monkeypatch, kakao=raw, tmap_result=tmap_raw)
    paths = gateway.transit(WOLLONG, DEST, WEEKDAY_8)
    assert len(paths) == 3 and len(c.kakao) == 1 and c.tmap == []


def test_tmap_when_kakao_quota(monkeypatch, gateway, tmap_raw):
    c = Calls(monkeypatch, kakao=QuotaExceededError("카카오 한도"), tmap_result=tmap_raw)
    paths = gateway.transit(WOLLONG, DEST, WEEKDAY_8)
    assert len(paths) == 4 and len(c.tmap) == 1
    assert c.tmap[0][2] == WEEKDAY_8  # TMAP에는 검색 시각을 넘긴다


def test_both_quota(monkeypatch, gateway):
    Calls(monkeypatch, kakao=QuotaExceededError("카카오 한도"), tmap_result=QuotaExceededError("TMAP 한도"))
    with pytest.raises(QuotaExceededError, match="카카오·TMAP"):
        gateway.transit(WOLLONG, DEST, WEEKDAY_8)


def test_kakao_outage_is_reported_when_tmap_also_out(monkeypatch, gateway):
    Calls(monkeypatch, kakao=ExternalApiError("HTTP 503"), tmap_result=QuotaExceededError("TMAP 한도"))
    with pytest.raises(ExternalApiError, match="503") as e:
        gateway.transit(WOLLONG, DEST, WEEKDAY_8)
    assert not isinstance(e.value, QuotaExceededError)  # 한도 안내가 아니라 장애로 알린다


def test_kakao_no_route_does_not_spend_tmap(monkeypatch, gateway, tmap_raw):
    c = Calls(monkeypatch, kakao=NoRouteError("경로 없음"), tmap_result=tmap_raw)
    with pytest.raises(NoRouteError):
        gateway.transit(WOLLONG, DEST, WEEKDAY_8)
    assert c.tmap == []


def test_subway_only_from_kakao(monkeypatch, gateway, raw, tmap_raw):
    c = Calls(monkeypatch, kakao=raw, tmap_result=tmap_raw)
    paths = gateway.transit(DEST, WOLLONG, WEEKDAY_8, subway_only=True)
    assert len(paths) == 1 and paths[0].subway_only and c.tmap == []


def test_subway_only_falls_back_to_tmap(monkeypatch, gateway, raw, load_fixture):
    bus_only = {**raw, "routes": raw["routes"][1:3]}
    c = Calls(monkeypatch, kakao=bus_only, tmap_result=load_fixture("tmap/routes_myeongdong_to_wollong_2200.json"))
    paths = gateway.transit(DEST, WOLLONG, datetime(2026, 12, 22, 22, 0), subway_only=True)
    assert len(c.tmap) == 1 and paths and all(p.subway_only for p in paths)


def test_subway_only_tmap_quota_is_no_route(monkeypatch, gateway, raw):
    bus_only = {**raw, "routes": raw["routes"][1:3]}
    Calls(monkeypatch, kakao=bus_only, tmap_result=QuotaExceededError("TMAP 한도"))
    with pytest.raises(NoRouteError):  # 본 결과는 멀쩡하므로 한도 안내를 띄우지 않는다
        gateway.transit(DEST, WOLLONG, WEEKDAY_8, subway_only=True)


def test_tmap_key_is_optional(monkeypatch, raw):
    """키가 없으면 고속버스만 빠진다. TMAP으로 넘어갈 일에는 한도를 다 썼을 때처럼 답하고, 한도도 세지 않는다."""
    counted = []
    gateway = LiveGateway(ResponseCache(None, enabled=False, usage=SimpleNamespace(take=counted.append)))
    bus_only = {**raw, "routes": raw["routes"][1:3]}
    working = Calls(monkeypatch, kakao=bus_only, tmap_result={}, tmap_key="")
    assert gateway.express_bus(WOLLONG, DEST, WEEKDAY_8) == []
    with pytest.raises(NoRouteError):
        gateway.transit(DEST, WOLLONG, WEEKDAY_8, subway_only=True)
    broken = Calls(monkeypatch, kakao=ExternalApiError("HTTP 503"), tmap_result={}, tmap_key="")
    with pytest.raises(ExternalApiError, match="503"):
        gateway.transit(WOLLONG, DEST, WEEKDAY_8)
    assert working.tmap == broken.tmap == [] and set(counted) == {"kakao_transit"}


def test_quota_message_names_both():
    assert "카카오" in gw_mod.QUOTA_MESSAGE and "TMAP" in gw_mod.QUOTA_MESSAGE


def test_fare_range_note(raw):
    from service.planner import fare_range_note

    subway, with_bus, _ = parse(raw)
    assert fare_range_note(subway) is None
    assert fare_range_note(with_bus) == "대중교통 요금이 탈 버스에 따라 2,250~3,300원이라 높은 쪽으로 계산했어요"
