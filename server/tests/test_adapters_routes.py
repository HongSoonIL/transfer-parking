"""저장된 외부 API 응답(data/fixtures)으로 어댑터 파서를 확인한다. 실제 API는 부르지 않는다.
TMAP은 약관(24시간 저장 제한) 때문에 형식만 같은 가짜 응답이다 (data/fixtures/tmap/make_fixtures.py)."""

from datetime import datetime

import pytest

import config
from adapters import kakao, opinet, tmap
from adapters.cache import grid
from adapters.http import ExternalApiError
from engine.lines import canonical_line
from engine.models import Point


def test_kakao_drive(load_fixture):
    leg = kakao.parse_drive(load_fixture("kakao/directions_future.json"))
    assert (leg.distance_m, leg.duration_min, leg.toll) == (62890, 84, 2900)  # 5020초 → 올림 84분


def test_kakao_drive_failure_code():
    with pytest.raises(ExternalApiError):
        kakao.parse_drive({"routes": [{"result_code": 104, "result_msg": "출발지와 도착지가 너무 가까움"}]})


def test_tmap_routes(load_fixture):
    raw = load_fixture("tmap/routes_wollong_to_myeongdong.json")
    paths = tmap.parse_routes(raw)
    assert len(paths) == 4
    p = next(p for p in paths if p.subway_only)
    assert [s.name for s in p.steps if s.kind != "walk"] == ["경의중앙선", "GTX-A", "4호선"]
    first = p.first_ride
    assert first.start == "월롱" and first.end == "대곡" and first.minutes == 27
    assert first.stops[0] == "월롱" and first.stops[-1] == "대곡"
    assert first.timetable_key == ("경의중앙선", "월롱", "금촌", "대곡")
    assert first.interval_min is None  # TMAP은 배차 간격을 주지 않는다
    assert p.fare == 4000 and p.total_min == pytest.approx(4110 / 60)  # 초 → 분, 대기 없음
    assert p.leading_walk_min == pytest.approx(780 / 60)


def _tmap_raw(*legs, fare=9000):
    return {"metaData": {"plan": {"itineraries": [
        {"pathType": 4, "totalTime": 60 * 60, "fare": {"regular": {"totalFare": fare}}, "legs": list(legs)}]}}}


def test_tmap_express_bus_has_own_fare_and_terminal():
    """고속버스: 구간 요금과 승차 터미널 좌표가 함께 온다 (환승 지점 후보로 쓴다)."""
    bus = {"mode": "EXPRESSBUS", "route": "고속버스:가짜종합-서울경부", "sectionTime": 3420, "routePayment": 7300,
           "start": {"name": "가짜종합버스터미널", "lat": 37.01, "lon": 127.26}, "end": {"name": "서울경부"}}
    s = tmap.parse_routes(_tmap_raw({"mode": "WALK", "sectionTime": 300}, bus))[0].first_ride
    assert (s.kind, s.bus_type, s.name, s.fare, s.minutes) == ("bus", "intercity", "고속버스", 7300, 57)
    assert s.start_point == Point(37.01, 127.26) and s.vehicles == ["가짜종합-서울경부"]


def test_tmap_intercity_kept_but_train_dropped(load_fixture):
    """시외버스는 쓰고, 기차는 시각이 없어 뺀다 (코레일 시각표로 따로 계산)."""
    paths = tmap.parse_routes(load_fixture("tmap/routes_wollong_to_myeongdong.json"))
    assert any(s.name == "시외버스" and s.bus_type == "intercity" for s in paths[3].steps)
    with pytest.raises(tmap.NoRouteError):
        tmap.parse_routes(_tmap_raw({"mode": "TRAIN", "route": "무궁화호", "sectionTime": 3000}))


def test_tmap_night_bus_is_dropped_in_the_daytime():
    """TMAP은 낮으로 검색해도 심야버스(N61)를 섞어 준다."""
    def bus(route):
        return {"mode": "BUS", "route": route, "sectionTime": 1800, "start": {"name": "가"}, "end": {"name": "나"}}

    day, night = datetime(2027, 1, 4, 8), datetime(2027, 1, 4, 23, 30)
    with pytest.raises(tmap.NoRouteError):
        tmap.parse_routes(_tmap_raw(bus("일반:N61")), at=day)
    assert len(tmap.parse_routes(_tmap_raw(bus("일반:N61")), at=night)) == 1
    assert len(tmap.parse_routes(_tmap_raw(bus("간선:461")), at=day)) == 1


def test_tmap_bus_and_subway_only_filter(load_fixture):
    raw = load_fixture("tmap/routes_myeongdong_to_wollong_2200.json")
    bus = next(s for p in tmap.parse_routes(raw) for s in p.steps if s.kind == "bus")
    assert bus.name == "버스 101" and bus.interval_min is None  # 버스는 배차 간격을 짐작해 넣지 않는다
    only = tmap.parse_routes(raw, subway_only=True)
    assert len(only) == 2 and all(p.subway_only for p in only)


def test_tmap_errors():
    with pytest.raises(tmap.NoRouteError):
        tmap._raise_result({"result": {"status": 14, "message": "탐색된 결과가 없습니다."}})
    with pytest.raises(ExternalApiError):
        tmap._raise_result({"result": {"status": 32, "message": "기타 오류"}})
    with pytest.raises(tmap.NoRouteError):
        tmap.parse_routes({"metaData": {"plan": {"itineraries": []}}})


@pytest.mark.parametrize("name, expected", [
    ("수도권4호선", "4호선"), ("4호선", "4호선"), ("GTX-A_2", "GTX-A"), ("수도권 광역급행철도", "GTX-A"),
    ("경의중앙선", "경의중앙선"), ("경의중앙선(급행)", "경의중앙선"), ("공항철도(급행)", "공항철도"),
    ("인천1호선", "인천1호선"), ("수인분당선", "수인분당선"), ("분당선", "수인분당선"), ("신분당선", "신분당선"),
])
def test_canonical_line(name, expected):
    assert canonical_line(name) == expected


def test_reversed_path_keys(load_fixture):
    p = next(p for p in tmap.parse_routes(load_fixture("tmap/routes_wollong_to_myeongdong.json")) if p.subway_only)
    back = p.reversed()
    keys = [s.timetable_key for s in back.steps if s.kind == "subway"]
    assert keys == [("4호선", "명동", "회현", "서울"), ("GTX-A", "서울", "연신내", "대곡"), ("경의중앙선", "대곡", "곡산", "월롱")]
    assert back.total_min == p.total_min and back.fare == p.fare


def test_opinet_region_price(load_fixture):
    sido = opinet.parse_prices(load_fixture("opinet/avg_sido_B027.json"), "SIDOCD", "SIDONM")
    sigun = opinet.parse_prices(load_fixture("opinet/avg_sigun_02_B027.json"), "SIGUNCD", "SIGUNNM")
    assert opinet.match_sido("경기도 파주시 금촌동 1", sido) == "02"
    price, name = opinet.pick_price("경기도 파주시 금촌동 1", sido, sigun)
    assert name == "경기 파주시" and 1000 < price < 3000
    assert opinet.pick_price("경기도 고양시 일산서구 대화동", sido, sigun)[1] == "경기 고양시"
    # 시군을 못 찾으면 시도 평균, 시도도 모르면 전국 평균
    assert opinet.pick_price("경기도 없는시", sido, sigun)[1] == "경기 평균"
    assert opinet.pick_price(None, sido, [])[1] == "전국 평균"
    # 2026 통합 시도 이름('전남광주')도 찾는다
    assert opinet.match_sido("광주광역시 북구", sido) == opinet.match_sido("전라남도 순천시", sido) == "20"


def test_cache_grid_key():
    assert grid(Point(37.71234, 126.76111), 0.002) == grid(Point(37.7124, 126.7615), 0.002)
    assert grid(Point(37.71234, 126.76111), 0.002) != grid(Point(37.7160, 126.7611), 0.002)


def test_tmap_quota_stops_calls_for_the_day(monkeypatch):
    calls = []

    def post_json(*a, **kw):
        calls.append(1)
        raise ExternalApiError('HTTP 429: {"error":{"code":"QUOTA_EXCEEDED"}}')

    monkeypatch.setenv("TMAP_APP_KEY", "test-key")
    monkeypatch.setattr(tmap, "post_json", post_json)
    monkeypatch.setattr(tmap, "_quota_hit_on", None)
    p = Point(37.79, 126.79)
    with pytest.raises(tmap.QuotaExceededError):
        tmap.fetch_routes(p, p, None)
    assert tmap.quota_exhausted()
    with pytest.raises(tmap.QuotaExceededError):
        tmap.fetch_routes(p, p, None)
    assert len(calls) == 1  # 한도를 넘은 날에는 더 부르지 않는다
