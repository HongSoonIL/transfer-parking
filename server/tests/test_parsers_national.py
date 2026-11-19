from batch.parsers import parse_national_parking


def test_national_api_fixture(load_fixture):
    """공공데이터포털 API 저장 응답으로 검증. 활용신청 승인 후 fixture를 저장하면 실행된다."""
    data = load_fixture("data_go_kr/parking_standard_sample.json")
    items = data["response"]["body"]["items"]
    lots = parse_national_parking(items)
    assert lots
    for lot in lots:
        assert 33 <= lot.lat <= 38.9 and 124.5 <= lot.lng <= 132
        assert lot.lot_id.startswith("national:")


def test_swapped_coordinates_are_fixed():
    row = {"주차장관리번호": "1", "주차장명": "테스트", "위도": "126.9", "경도": "37.5"}
    (lot,) = parse_national_parking([row])
    assert (lot.lat, lot.lng) == (37.5, 126.9)


def test_rows_without_valid_coordinates_are_dropped():
    rows = [
        {"주차장관리번호": "1", "주차장명": "좌표없음", "위도": "", "경도": ""},
        {"주차장관리번호": "2", "주차장명": "영점", "위도": "0", "경도": "0"},
    ]
    assert parse_national_parking(rows) == []


def test_lot_type_is_kept():
    rows = [{"주차장관리번호": "1", "주차장명": "복지관 부설", "주차장유형": "부설", "위도": "37.5", "경도": "126.9"}]
    assert parse_national_parking(rows)[0].lot_type == "부설"
