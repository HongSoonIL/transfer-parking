"""환승주차장 목록에만 있는 주차장 → 장소 검색 좌표 (batch.transfer_places). 검색은 가짜 함수로 대신한다."""

from datetime import date

import pytest

from batch.matching import MATCH_TRANSFER_LIST, apply_transfer_links, link_transfer_lots, match_stations
from batch.models import ParkingLot, Station, TransferLot
from batch.parsers import parse_hours_range, parse_transfer_fee, parse_transfer_lots
from batch.transfer_places import (
    FOUND_EXISTING, FOUND_NEW, NOT_FOUND, pick_place, place_unlinked, search_query,
)

BASE = (37.5800, 126.9800)
M = 1 / 111_195
REF = date(2026, 6, 30)


def st(name="광명", line="1호선"):
    return Station(f"S-{name}-{line}", name, line, BASE[0], BASE[1])


def tl(station="광명", lot_name="A주차장", exit_no="1", capacity=984, fee="2400 / 600(10분 단위)",
       weekday="00:00~23:59", holiday="무인(24시간)", line="1호선"):
    return TransferLot(line, station, lot_name, exit_no, capacity, fee, "코레일", weekday, holiday)


def national(i, dlat, name):
    return ParkingLot(f"national:{i}", "national", str(i), name, BASE[0] + dlat, BASE[1], 100, None)


def place(name, dlat_m, address="경기 광명시"):
    return (name, BASE[0] + dlat_m * M, BASE[1], address)


def fake_search(results: dict[str, list]):
    """검색어 → 장소 목록. 부른 검색어를 calls에 남긴다."""
    calls = []

    def search(query, station):
        calls.append(query)
        return results.get(query, [])

    search.calls = calls
    return search


def test_search_query_adds_station_when_lot_name_has_none():
    assert search_query(tl(lot_name="A주차장")) == "광명역 A주차장"
    assert search_query(tl(station="화서", lot_name="화서환승공영주차장")) == "화서환승공영주차장"


@pytest.mark.parametrize("lot_name, station, place_name, ok", [
    ("방화(서) 공영주차장", "방화", "방화역 서 공영주차장", True),
    ("오산대B", "오산대", "오산대역 B주차장", True),
    ("성대환승공영주차장", "성균관대", "성대환승주차장", True),
    ("꽃뫼환승주차장", "화서", "꽃뫼환승공영주차장", True),
    ("북부주차장", "동두천중앙", "동두천중앙역 북부 공영주차장", True),
    ("화서환승공영주차장", "화서", "꽃뫼환승공영주차장", False),
    ("천호역 공영주차장", "천호", "천호공영주차장 천호입구", False),  # 역 이름만 남으면 같아야 한다
    ("세류역 주차장(나이스파크)", "세류", "나이스파크 수원터미널 주차장", False),
    ("북부주차장", "동두천중앙", "북부간선 공영주차장", False),  # 짧은 이름은 역 이름도 같이 있어야
])
def test_pick_place_loose_names(lot_name, station, place_name, ok):
    t = tl(station=station, lot_name=lot_name)
    assert (pick_place(t, st(station), [place(place_name, 200)], 1500) is not None) == ok


def test_pick_place_needs_a_matching_name_within_the_limit():
    t = tl()
    got = pick_place(t, st(), [place("광명역 B주차장", 100), place("광명역 A주차장", 300)], 1500)
    assert got[0] == "광명역 A주차장"
    assert pick_place(t, st(), [place("광명역 A주차장", 2000)], 1500) is None  # 반경 밖
    assert pick_place(t, st(), [place("철산동 공영주차장", 50)], 1500) is None  # 이름이 다름
    # 목록 이름에 '환승'이 있으면 역 이름 + 환승이 들어간 곳도 받는다
    sung = tl(station="성균관대", lot_name="성대환승공영주차장")
    assert pick_place(sung, st("성균관대"), [place("성균관대역 환승주차장", 200)], 1500) is not None


def test_place_unlinked_creates_new_lots_and_reuses_nearby_ones():
    stations = [st(), st("화서")]
    existing = national(1, 400 * M, "광명역 제2주차장")  # 이름이 달라 이름 연결은 실패한 같은 자리 주차장
    rows = [
        tl(lot_name="A주차장"),
        tl(lot_name="B주차장", capacity=1807),
        tl(lot_name="C주차장", exit_no="5"),
        tl(lot_name="A주차장", exit_no="2", capacity=40),  # 출구만 다른 같은 이름 → 주차장 하나
        tl(station="부산없는역", lot_name="없는역 주차장"),
    ]
    links = link_transfer_lots(rows, [existing], stations, 1500)
    assert [k.lot_id for k in links] == [None] * 5
    search = fake_search({
        "광명역 A주차장": [place("광명역 A주차장", 300)],
        "광명역 B주차장": [place("광명역 B주차장", 410)],  # 기존 주차장에서 10m
        "광명역 주차장": [place("광명역 E주차장", 600)],  # C를 다시 찾았지만 이름이 다름
    })
    r = place_unlinked(links, stations, [existing], search, limit_m=1500, reference_date=REF)

    assert [k.reason for k in r.links] == [FOUND_NEW, FOUND_EXISTING, NOT_FOUND, FOUND_NEW, "역 좌표 없음"]
    # C만 '광명역 주차장'으로 한 번 더 찾고, 역 좌표가 없는 줄은 찾지 않는다
    assert search.calls == ["광명역 A주차장", "광명역 B주차장", "광명역 C주차장", "광명역 주차장", "광명역 A주차장"]
    assert [l.name for l in r.new_lots] == ["A주차장"]
    a = r.new_lots[0]
    assert r.links[0].lot_id == r.links[3].lot_id == a.lot_id and a.lot_id.startswith("transfer_list:")
    assert r.links[1].lot_id == "national:1"
    assert a.source == "transfer_list" and a.is_transfer_lot and a.capacity == 984
    assert a.address == "경기 광명시" and a.reference_date == REF
    assert a.hours.weekday_close == "24:00" and a.hours.is_24h
    assert a.fee.is_free is None and a.fee.transfer_fee_note == "2400 / 600(10분 단위)"  # 단위를 몰라 요금 정보 없음
    assert [t.lot_name for t in r.not_found] == ["C주차장"]

    # 이어진 주차장은 환승주차장 목록 사유로 그 역에 매칭된다
    lots = apply_transfer_links([existing, *r.new_lots], r.links)
    pairs = match_stations(stations, lots, walk_limit_m=500, detour_factor=1.3, walk_speed_m_per_min=70,
                           transfer_limit_m=1500, transfer_links=r.links)
    by_lot = {p.lot_id: p.match_reason for p in pairs if p.station_id == "S-광명-1호선"}
    assert by_lot == {a.lot_id: MATCH_TRANSFER_LIST, "national:1": MATCH_TRANSFER_LIST}


def test_lots_linked_by_name_are_not_searched():
    s = st()
    lot = national(1, 100 * M, "A주차장")
    links = link_transfer_lots([tl()], [lot], [s], 1500)
    search = fake_search({})
    r = place_unlinked(links, [s], [lot], search, limit_m=1500, reference_date=REF)
    assert search.calls == [] and r.links[0].lot_id == "national:1" and r.new_lots == []


@pytest.mark.parametrize("text, want", [
    ("기본 30분 600 / 10분당 200", (False, 30, 600, 10, 200)),
    ("최초 30분 550 / 추가 30분마다 110", (False, 30, 550, 30, 110)),
    ("500(30분) / 200(10분)", (False, 30, 500, 10, 200)),
    ("60분  무료60분초과시 10분마다   300", (False, 60, 0, 10, 300)),
    ("무료 / 무료", (True, None, None, None, None)),
    ("0 / 0", (True, None, None, None, None)),
    ("0", (True, None, None, None, None)),
    # 시간 단위가 없으면 짐작하지 않는다
    ("800 / 300", (None, None, None, None, None)),
    ("2400 / 600(10분 단위)", (None, None, None, None, None)),
    ("1000 / 10분 300", (None, None, None, None, None)),
    ("800(30분)", (None, None, None, None, None)),
    ("150 / 0", (None, None, None, None, None)),
    ("없음", (None, None, None, None, None)),
    (None, (None, None, None, None, None)),
])
def test_parse_transfer_fee(text, want):
    f = parse_transfer_fee(text)
    assert (f.is_free, f.basic_minutes, f.basic_fee, f.extra_unit_minutes, f.extra_unit_fee) == want
    assert f.transfer_fee_note == (text.strip() if text else None)


@pytest.mark.parametrize("text, want", [
    ("00:00~23:59", ("00:00", "24:00")),
    ("05:00~24:00", ("05:00", "24:00")),
    ("00:00~23:59(유료 07:00~22:00)", ("00:00", "24:00")),
    ("무인(24시간)", ("00:00", "24:00")),
    ("시간제", (None, None)),
    (None, (None, None)),
])
def test_parse_hours_range(text, want):
    assert parse_hours_range(text) == want


def test_transfer_csv_keeps_hours():
    [t] = parse_transfer_lots([{"선명": "1호선", "역명": "광명", "환승주차장명": "A주차장", "출구번호": "1",
                                "주차면수": "984", "운영시간_평일": "00:00~23:59", "운영시간_휴일": "무인(24시간)",
                                "주차요금": "2400", "기타요금": "600(10분 단위)"}])
    assert (t.weekday_hours, t.holiday_hours, t.fee_text) == ("00:00~23:59", "무인(24시간)", "2400 / 600(10분 단위)")
