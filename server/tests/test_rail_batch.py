"""기차 시각표 적재 (batch/rail_files.py, batch/rail.py, adapters/korail.py). 표와 게시판 글은 실제와 모양만 같은 만든 값이다."""

from datetime import date, datetime, time

import pytest

from adapters import kakao, korail
from adapters.http import ExternalApiError
from batch import rail
from batch import rail_files as rf
from batch.rail_files import ALL_DAYS, WEEKDAYS, WEEKEND, TrainRow
from engine.models import Point

M = 1 / 111_195  # 위도 1m


def north(km: float) -> Point:
    return Point(37.0 + km * 1000 * M, 127.0)


# ---------- 시각표 ----------
GENERAL = [("경부선", [
    ["시발역", "대전", "부산", None, "시발역", "장항"],
    [None, "05:28", "03:10", None, None, "05:50"],
    ["열차종별", "무궁화", "ITX_마음", None, "열차종별", "새마을"],
    ["열차번호", "1172", 1001.0, None, "열차번호", "1202"],
    ["대전", time(5, 30), "05:40", None, "홍성(출발)", time(7, 0)],
    ["조치원", "05:58", time(0, 0), None, "평택", time(8, 40)],
    ["평택", datetime(2026, 11, 1, 6, 39), "06:30", None, "용산", time(9, 35)],
    ["서울", "07:40:00", "07:25", None, None, None],
    ["비고", "", "월화수목금", None, "비고", "토,일"],
    ["종착역", "서울", "서울", None, "종착역", "용산"],
])]


def test_general_timetable_skips_the_example_sheet():
    example = ("보는방법", [["열차종별", "무궁화"], ["열차번호", "1172"], ["대전", "01:00"], ["서울", "02:00"], ["비고", "일"]])
    assert rf.parse_general([example]) == []


def test_general_timetable():
    """열차가 열로 놓인 표. 한 시트에 표가 나란히 있고, 00:00:00은 서지 않는다는 뜻이다."""
    got = {t.no: t for t in rf.parse_general(GENERAL)}
    assert got["1172"].kind == "무궁화호" and got["1172"].days == ALL_DAYS
    assert got["1172"].stops == [("대전", 330), ("조치원", 358), ("평택", 399), ("서울", 460)]
    assert got["1001"].kind == "ITX-마음" and got["1001"].days == WEEKDAYS
    assert got["1001"].stops == [("대전", 340), ("평택", 390), ("서울", 445)]
    assert got["1202"].kind == "새마을호" and got["1202"].days == WEEKEND
    assert got["1202"].stops[0] == ("홍성", 420)


def test_ktx_timetable():
    """열차가 행으로 놓이고 하행·상행이 옆으로 나란한 표."""
    sheets = [("경부", [
        ["하행"], ["열차번호", "편성", "서울", "대전", "부산", "비고", None, "열차번호", "편성", "부산", "서울", "비고"],
        ["101", "KTX", "05:10", "06:10", "07:50", "매일", None, "S302", "KTX_산천", "05:00", "07:35", "토일"],
        ["103", "KTX산천", "06:00", time(0, 0), "08:30", "", None, "합계", None, None, None, None],
    ])]
    got = {t.no: t for t in rf.parse_ktx(sheets)}
    assert set(got) == {"101", "103", "S302"}
    assert got["103"].kind == "KTX-산천" and got["103"].stops == [("서울", 360), ("부산", 510)]
    assert got["S302"].days == WEEKEND and got["S302"].stops == [("부산", 300), ("서울", 455)]


def test_itx_cheongchun_timetable():
    """역마다 두 줄(도착, 출발). 도착이 비어 있으면 서지 않고 지나간다."""
    rows = [
        [None, "열차번호", "S2002", "S2004"],
        [None, "춘천", None, None], [None, None, "06:10", "07:10"],
        [None, "가평", "06:30", None], [None, None, "06:31", "07:29"],
        [None, "청량리", "07:12", "08:05"], [None, None, None, None],
        [None, "연계열차", "1", "2"],
    ]
    weekday, weekend = rf.parse_itx_cheongchun([("ITX청춘(평일)", rows), ("경춘선 전철", rows)], ALL_DAYS)
    assert weekday.kind == "ITX-청춘" and weekday.days == WEEKDAYS
    assert weekday.stops == [("춘천", 370), ("가평", 391), ("청량리", 432)]
    assert weekend.stops == [("춘천", 430), ("청량리", 485)]  # 가평은 통과
    assert rf.parse_itx_cheongchun([("ITX-청춘", rows)], WEEKEND)[0].days == WEEKEND  # 시트에 없으면 파일 제목의 요일


def test_merge_trains():
    rows = [TrainRow("1", "무궁화호", WEEKDAYS, [("나", 60), ("다", 90)]),
            TrainRow("1", "무궁화호", ALL_DAYS, [("가", 30), ("나", 60)]),  # 다른 노선 시트: 요일이 비어 있다
            TrainRow("2", "무궁화호", ALL_DAYS, [("다", 40), ("가", 23 * 60 + 50)])]
    one, two = rf.merge_trains(rows)
    assert one.days == WEEKDAYS and one.stops == [("가", 30), ("나", 60), ("다", 90)]
    assert two.stops == [("가", 1430), ("다", 1480)]  # 23:50에 떠나 다음 날 00:40에 닿는다


@pytest.mark.parametrize("cell, days", [
    ("", ALL_DAYS), (None, ALL_DAYS), ("매일", ALL_DAYS), ("월~금", None), ("월화수목금", WEEKDAYS), ("토, 일", WEEKEND),
    ("금토일", frozenset({4, 5, 6})), ("임시", None),
])
def test_days_of(cell, days):
    assert rf.days_of(cell) == days


@pytest.mark.parametrize("cell, name", [
    ("홍성(출발)", "홍성"), ("평내호", "평내호평"), ("진부(오대산)", "진부"), ("판교(충남)", "판교"), ("판교(경기)", "판교(경기)"),
])
def test_station_names(cell, name):
    assert rf.station(cell) == name


def test_fares():
    """일반실이 첫 숫자다. 노선마다 값이 다르면 높은 쪽을 쓴다."""
    sheets = [("운임", [["출발역", "도착역", "일반실", "특실"], ["서울", "평택", "4,800", "9,000"],
                       ["평택", "서울", 5000.0], ["서울", "평택", None], ["서울", "가나", "35"]])]
    assert rf.parse_fares(sheets) == {("서울", "평택"): 5_000}


# ---------- 게시판 ----------
def post(title, *files):
    return korail.BoardPost(title, "시간표", files or ("f.xlsx",))


def test_latest_post_in_use():
    posts = [post("KTX 시간표(2027. 3. 1. 기준)"), post("KTX 시간표(2026. 11. 1. 기준)"), post("KTX 시간표(2026. 9. 1.부터)"),
             post("일반열차 시간표(2026. 12. 1. 기준)")]
    assert [p.title for p in rf.latest(posts, r"^KTX.*시간표", date(2027, 1, 2))] == ["KTX 시간표(2026. 11. 1. 기준)"]
    both = [post("ITX-청춘 평일 시각표(2026.9.1.부터)"), post("ITX-청춘 휴일 시각표(2026.9.1.부터)")]
    assert rf.latest(both, "청춘", date(2027, 1, 2)) == both  # 평일·휴일이 따로 올라온다
    assert rf.latest([post("ITX-청춘 운임표")], "청춘", date(2027, 1, 2)) == [post("ITX-청춘 운임표")]
    assert rf.latest([korail.BoardPost("KTX 시간표(2026. 11. 1.)", "시간표", ())], "KTX", date(2027, 1, 2)) == []


def test_parse_board():
    raw = {"strResult": "SUCC", "boardList": [
        {"bdTitle": "KTX  시간표\n(2026. 11. 1. 기준)", "bdCodeName": "시간표", "fileId": ["a.xlsx"]},
        {"bdTitle": None, "bdCodeName": None, "fileId": None}]}
    assert korail.parse_board(raw) == [korail.BoardPost("KTX 시간표 (2026. 11. 1. 기준)", "시간표", ("a.xlsx",)),
                                       korail.BoardPost("", "", ())]
    with pytest.raises(ExternalApiError):
        korail.parse_board({"strResult": "FAIL"})


# ---------- 역 좌표 ----------
def test_choose_places_by_neighbours():
    """이름이 같은 다른 역(밀양 상동 / 부천 상동)은 앞뒤 역에서 가까운 쪽."""
    trains = [TrainRow("1", "무궁화호", ALL_DAYS, [("밀양", 0), ("상동", 9), ("청도", 18)])]
    placed, dropped = rail.choose_places(
        {"밀양": [north(0)], "상동": [north(300), north(12)], "청도": [north(24)]}, trains)
    assert placed["상동"] == north(12) and dropped == []


def test_places_that_break_the_timetable_are_dropped():
    trains = [TrainRow("1", "무궁화호", ALL_DAYS, [("가", 0), ("나", 10), ("다", 20), ("라", 30)])]
    placed, dropped = rail.choose_places(
        {"가": [north(0)], "나": [north(15)], "다": [north(200)], "라": [north(45)]}, trains)
    assert dropped == ["다"] and set(placed) == {"가", "나", "라"}  # 10분에 185km를 갈 수 없다


def test_speed_limit_depends_on_the_train():
    assert rail.too_fast(north(0), north(40), 10, "other") and not rail.too_fast(north(0), north(40), 10, "ktx")
    both = [TrainRow("1", "KTX", ALL_DAYS, [("가", 0), ("나", 10)]), TrainRow("2", "무궁화호", ALL_DAYS, [("나", 0), ("가", 25)])]
    assert rail.gaps(both) == {("가", "나"): (10, "ktx")}


def test_kakao_rail_stations():
    def doc(name, category="교통,수송 > 기차,철도 > 기차역 > KTX정차역"):
        return {"place_name": name, "category_name": category, "x": "127.0", "y": "37.0", "address_name": "주소"}

    raw = {"documents": [doc("김천(구미)역"), doc("김천(구미)역 2번출구", "교통,수송 > 교통시설"),
                         doc("김천구미역 편의점", "가정,생활 > 편의점"), doc("김천역")]}
    assert [n for n, _, _ in kakao.parse_rail_stations(raw, "김천구미")] == ["김천(구미)역"]
    assert [n for n, _, _ in kakao.parse_rail_stations({"documents": [doc("판교역(충남)", "교통,수송 > 기차,철도 > 기차역")]},
                                                       "판교")] == ["판교역(충남)"]


# ---------- 기차역 주차장 ----------
@pytest.mark.parametrize("name, ok", [
    ("감곡장호원역 제1주차장", True), ("KTX오송역 B주차장", True), ("오송역(KTX) 8구역 주차장", True), ("서울역 서부 공영주차장", True),
    ("서울역센트럴자이아파트 주차장", False), ("서울역 롯데마트 주차장", False), ("신서울역 주차장", False), ("서울역 주차장 입구", False),
])
def test_station_lot_names(name, ok):
    """역 이름이 들어간 건물·가게 주차장은 역 주차장이 아니다."""
    station = next(s for s in ("감곡장호원", "오송", "서울") if s in name)
    assert rail.is_station_lot(name, station) is ok


def test_station_lots_near_the_station_once():
    places = [("가나역 주차장", north(0.2), "주소"), ("가나역 제2주차장", north(0.21), ""),  # 10m 옆은 같은 주차장
              ("가나역 공영주차장", north(0.4), ""), ("가나역 주차장", north(2), ""), ("가나마트 주차장", north(0.1), "")]
    assert [n for n, _, _ in rail.station_lots("가나", north(0), places)] == ["가나역 주차장", "가나역 공영주차장"]
    assert rail.station_lots("가나", north(0), places[:1], known=[north(0.2)]) == []


def test_days_text():
    assert rail.days_text(WEEKDAYS) == "1111100" and rail.days_text(WEEKEND) == "0000011"
