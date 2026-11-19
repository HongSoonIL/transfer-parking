"""저장된 외부 API 응답(data/fixtures)으로 어댑터 파서를 확인한다. 실제 API는 부르지 않는다."""

import pytest

from adapters import kakao, odsay, opinet
from adapters.cache import grid
from adapters.http import ExternalApiError
from engine.models import DayType, Point


def test_kakao_drive(load_fixture):
    leg = kakao.parse_drive(load_fixture("kakao/directions_future.json"))
    assert (leg.distance_m, leg.duration_min, leg.toll) == (62890, 84, 2900)  # 5020초 → 올림 84분


def test_kakao_drive_failure_code():
    with pytest.raises(ExternalApiError):
        kakao.parse_drive({"routes": [{"result_code": 104, "result_msg": "출발지와 도착지가 너무 가까움"}]})


def test_odsay_paths(load_fixture):
    paths = odsay.parse_paths(load_fixture("odsay/path_wollong_to_myeongdong.json"))
    p = paths[0]
    first = p.first_ride
    assert first.kind == "subway" and first.start == "월롱" and first.name == "경의중앙선"
    assert first.station_id == 1627 and first.way_code == 2 and first.interval_min
    assert first.stops[0] == "월롱" and first.stops[-1] == first.end
    assert p.fare > 0 and p.total_min > 0


def test_odsay_bus_path(load_fixture):
    paths = odsay.parse_paths(load_fixture("odsay/path_origin_to_myeongdong.json"))
    assert paths[0].first_ride.kind == "bus" and paths[0].first_ride.name.startswith("버스 ")
    assert not paths[0].subway_only


def test_odsay_errors():
    with pytest.raises(odsay.NoRouteError):
        odsay._raise_error({"error": [{"code": "-98", "message": "출, 도착지가 700m이내입니다."}]})
    with pytest.raises(ExternalApiError):
        odsay._raise_error({"error": {"code": "429", "message": "Daily quota exceeded"}})
    with pytest.raises(odsay.NoRouteError):
        odsay.parse_paths({"result": {"path": []}})


def test_odsay_timetable_after_midnight(load_fixture):
    tt = odsay.parse_timetable(load_fixture("odsay/timetable_424_2.json"), 2)
    weekday = tt.by_day[DayType.WEEKDAY]
    assert weekday == sorted(weekday)
    assert weekday[-1][0] > 24 * 60  # 0시대 열차는 1440분 이후로
    assert all(term for _, term in weekday)
    assert set(tt.by_day) == {DayType.WEEKDAY, DayType.SATURDAY, DayType.HOLIDAY}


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
