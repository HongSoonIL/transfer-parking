"""서울 역사마스터 저장 응답(data/fixtures/seoul)으로 역 파서를 검증한다."""

from batch.parsers import parse_seoul_stations


def _rows(load_fixture):
    return load_fixture("seoul/subwayStationMaster_sample.json")["subwayStationMaster"]["row"]


def test_station_master_fixture(load_fixture):
    rows = _rows(load_fixture)
    stations = parse_seoul_stations(rows)
    assert len(stations) == len(rows)
    for st in stations:
        assert st.station_id.startswith("seoul:")
        assert 37 <= st.lat <= 38.3 and 126.3 <= st.lng <= 127.9


def test_same_name_on_different_lines_are_kept_apart(load_fixture):
    # '운정'은 경의중앙선 운정역과 GTX-A 운정(운정중앙)역 두 곳이다
    unjeong = [s for s in parse_seoul_stations(_rows(load_fixture)) if s.name == "운정"]
    assert len({s.line for s in unjeong}) == len(unjeong) >= 2


def test_rows_without_coordinates_are_dropped():
    rows = [{"BLDN_ID": "1", "BLDN_NM": "좌표없음", "ROUTE": "1호선", "LAT": "", "LOT": ""}]
    assert parse_seoul_stations(rows) == []
