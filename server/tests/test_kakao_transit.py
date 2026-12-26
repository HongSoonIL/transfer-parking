"""카카오 대중교통 어댑터와 '카카오 기본·TMAP 보조' 게이트웨이. 실제 API는 부르지 않는다.
카카오 응답은 운영정책(재배포 금지) 때문에 형식만 같은 가짜 응답이다 (data/fixtures/kakao_transit/make_fixtures.py)."""

from datetime import datetime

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
    ("9710-1(출근)", WEEKDAY_8, DayType.WEEKDAY, True),  # 모르는 표시는 탄다고 본다
    ("104", WEEKDAY_8, DayType.WEEKDAY, True),
])
def test_available(name, at, day, ok):
    assert kakao_transit.available(name, at, day) is ok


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
    def __init__(self, monkeypatch, *, kakao, tmap_result):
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
    assert len(paths) == 3 and len(c.tmap) == 1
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


def test_quota_message_names_both():
    assert "카카오" in gw_mod.QUOTA_MESSAGE and "TMAP" in gw_mod.QUOTA_MESSAGE


def test_fare_range_note(raw):
    from service.planner import fare_range_note

    subway, with_bus, _ = parse(raw)
    assert fare_range_note(subway) is None
    assert fare_range_note(with_bus) == "대중교통 요금이 탈 버스에 따라 2,250~3,300원이라 높은 쪽으로 계산했어요"
