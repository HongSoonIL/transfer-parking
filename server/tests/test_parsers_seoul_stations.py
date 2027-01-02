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
    # 대곡역은 일산선과 GTX-A가 한 행씩이다
    daegok = [s for s in parse_seoul_stations(_rows(load_fixture)) if s.name == "대곡"]
    assert len({s.line for s in daegok}) == len(daegok) >= 2


def test_renamed_stations_get_the_current_name():
    """원천에 아직 옛 이름으로 있는 역: 시각표·승하차 인원·경로 결과와 이름이 같아야 이어진다."""
    rows = [{"BLDN_ID": str(i), "BLDN_NM": name, "ROUTE": line, "LAT": "37.0", "LOT": "127.0"} for i, (name, line) in
            enumerate([("지제", "경부선"), ("화전", "경의중앙선"), ("운정", "경의중앙선"), ("운정", "수도권 광역급행철도")])]
    assert [s.name for s in parse_seoul_stations(rows)] == ["평택지제", "한국항공대", "운정", "운정중앙"]


def test_rows_without_coordinates_are_dropped():
    rows = [{"BLDN_ID": "1", "BLDN_NM": "좌표없음", "ROUTE": "1호선", "LAT": "", "LOT": ""}]
    assert parse_seoul_stations(rows) == []
