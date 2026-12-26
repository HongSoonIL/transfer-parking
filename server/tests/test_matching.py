import random

from batch.matching import (
    MATCH_MANUAL, MATCH_STATION_NAME, apply_match_overrides, MATCH_TRANSFER_LIST, MATCH_WALK, GridIndex, link_transfer_lots,
    mark_transfer_by_name, match_stations, merge_seoul_lots, names_similar, named_after_station,
)
from batch.models import MatchOverride, ParkingLot, Station, TransferLot
from engine.geo import haversine_m

# 운정중앙역 부근 기준점. 위도 1m ≈ 1/111_195°
BASE = (37.7146, 126.7616)
M = 1 / 111_195


def lot(i, dlat, dlng=0.0, name=None, source="national", seoul_code=None):
    return ParkingLot(lot_id=f"{source}:{i}", source=source, source_id=str(i), name=name or f"주차장{i}",
                      lat=BASE[0] + dlat, lng=BASE[1] + dlng, capacity=100, address=None,
                      seoul_code=seoul_code)


def station(name="운정중앙", dlat=0.0):
    return Station(station_id=f"S-{name}", name=name, line="경의중앙선", lat=BASE[0] + dlat, lng=BASE[1])


KW = dict(walk_limit_m=500, detour_factor=1.3, walk_speed_m_per_min=70, transfer_limit_m=1500)


def test_grid_index_matches_brute_force():
    rng = random.Random(7)
    lots = [lot(i, rng.uniform(-0.05, 0.05), rng.uniform(-0.05, 0.05)) for i in range(500)]
    idx = GridIndex(lots)
    for _ in range(20):
        qlat, qlng = BASE[0] + rng.uniform(-0.04, 0.04), BASE[1] + rng.uniform(-0.04, 0.04)
        got = {l.lot_id for l, _ in idx.within(qlat, qlng, 1200)}
        want = {l.lot_id for l in lots if haversine_m(qlat, qlng, l.lat, l.lng) <= 1200}
        assert got == want


def test_match_uses_walk_distance_limit():
    # 직선 300m → 도보 390m (매칭), 직선 450m → 도보 585m (제외)
    near, far = lot(1, 300 * M), lot(2, 450 * M)
    pairs = match_stations([station()], [near, far], **KW)
    assert [p.lot_id for p in pairs] == ["national:1"]
    assert 385 < pairs[0].walk_m < 395
    assert pairs[0].walk_min == round(pairs[0].walk_m / 70, 1)
    assert pairs[0].match_reason == MATCH_WALK


def test_transfer_listed_lot_matches_beyond_walk_limit():
    far_transfer = lot(1, 1000 * M, name="운정중앙역 환승주차장")
    transfer = TransferLot("경의중앙선", "운정중앙역", "운정중앙역 환승주차장", None, 300, "1일 2,000원", None)
    links = link_transfer_lots([transfer], [far_transfer], [station()], 1500)
    assert links[0].lot_id == "national:1"
    pairs = match_stations([station()], [far_transfer], transfer_links=links, **KW)
    assert len(pairs) == 1 and pairs[0].match_reason == MATCH_TRANSFER_LIST


def test_manual_lot_links_to_transfer_list_and_keeps_its_discount_note():
    """전국 데이터에 없는 주차장(GTX-A 대곡역 주차장)을 직접 넣으면 환승주차장 목록과 이어지고,
    직접 적은 할인 문구('GTX-A 이용 시 … 1일 7,500원')가 목록 원문('1500 / 500')보다 우선한다."""
    from batch.matching import apply_transfer_links
    from batch.parsers import parse_manual_lots

    manual = parse_manual_lots([{
        "id": "daegok-gtx-a", "name": "GTX-A 대곡역 주차장", "lat": str(BASE[0] + 30 * M), "lng": str(BASE[1]),
        "capacity": "226", "lot_type": "노외", "basic_minutes": "30", "basic_fee": "1500",
        "extra_unit_minutes": "10", "extra_unit_fee": "500", "daily_max_fee": "15000",
        "transfer_fee_note": "GTX-A 이용 시 반값 할인, 1일 7,500원", "open": "00:00", "close": "24:00",
        "reference_date": "2026-12-27",
    }, {"id": "", "name": "빈 줄"}, {"id": "bad", "name": "좌표 없음", "lat": "", "lng": ""}])
    assert [l.lot_id for l in manual] == ["manual:daegok-gtx-a"]
    m = manual[0]
    assert m.source == "manual" and m.hours.is_24h and m.fee.daily_max_fee == 15000 and m.fee.is_free is False
    st = Station("S-대곡", "대곡", "수도권 광역급행철도", BASE[0], BASE[1])
    transfer = TransferLot("3호선", "대곡", "GTX-A 대곡역 주차장", "5", 226, "1500 / 500", "SG레일")
    links = link_transfer_lots([transfer], manual, [st], 1500)
    assert links[0].lot_id == "manual:daegok-gtx-a"
    linked = apply_transfer_links(manual, links)[0]
    assert linked.is_transfer_lot and linked.fee.transfer_fee_note.startswith("GTX-A 이용 시")
    pairs = match_stations([st], [linked], transfer_links=links, **KW)
    assert len(pairs) == 1 and pairs[0].match_reason == MATCH_TRANSFER_LIST


def test_transfer_link_requires_matching_name():
    transfer = TransferLot("", "운정중앙", "운정중앙역 환승주차장", None, None, None, None)
    links = link_transfer_lots([transfer], [lot(1, 100 * M, name="야당동 공영주차장")], [station()], 1500)
    assert links[0].lot_id is None


def test_transfer_link_without_station_coordinates():
    transfer = TransferLot("", "없는역", "없는역 환승주차장", None, None, None, None)
    links = link_transfer_lots([transfer], [], [station()], 1500)
    assert links[0].lot_id is None and links[0].reason == "역 좌표 없음"


def test_merge_seoul_lots_links_code_to_nearby_same_name():
    national = [lot(1, 0, name="세종로 공영주차장(구)"), lot(2, 50 * M, name="다른 주차장")]
    seoul = [
        lot("A", 30 * M, name="세종로 공영주차장", source="seoul", seoul_code="A"),  # 가깝고 이름 비슷
        lot("B", 50 * M, name="전혀 다른 곳", source="seoul", seoul_code="B"),  # 이름 다름 → 단독
    ]
    merged = {l.lot_id: l for l in merge_seoul_lots(national, seoul)}
    assert merged["national:1"].seoul_code == "A"
    assert merged["national:2"].seoul_code is None
    assert "seoul:B" in merged and "seoul:A" not in merged


def test_names_similar():
    assert names_similar("운정역 환승주차장", "운정역환승주차장(공영)")
    assert not names_similar("운정역 환승주차장", "")


def test_lot_named_after_station_matches_beyond_walk_limit():
    # 직선 550m(도보 715m)라 도보 기준 밖이지만 이름이 '운정중앙역'
    named, other = lot(1, 550 * M, name="운정중앙역 공영주차장"), lot(2, -550 * M, name="야당 공영주차장")
    pairs = match_stations([station()], [named, other], **KW)
    assert [(p.lot_id, p.match_reason) for p in pairs] == [("national:1", MATCH_STATION_NAME)]


def test_station_name_match_still_has_upper_limit():
    pairs = match_stations([station()], [lot(1, 1600 * M, name="운정중앙역 주차장")], **KW)
    assert pairs == []


def test_named_after_station():
    assert named_after_station("일산역 공영주차장", "일산")
    assert named_after_station("운정역환승주차장", "운정역")
    assert not named_after_station("고양일산 공영주차장", "일산")  # '일산역'이 아님
    assert not named_after_station("GTX-A 운정중앙역 1", "운정")
    assert not named_after_station("신방화역 공영주차장(시)", "방화")  # 다른 역
    assert not named_after_station("중앙역사거리", "중앙")  # 지명
    assert named_after_station("고잔역서측", "고잔")


def test_mark_transfer_by_name():
    lots = mark_transfer_by_name([lot(1, 0, name="야당역 환승"), lot(2, 0, name="금촌2")])
    assert [l.is_transfer_lot for l in lots] == [True, False]


def test_overrides_include_and_exclude():
    st = station()
    near, far = lot(1, 100 * M), lot(2, 600 * M, name="종합운동장")
    pairs = match_stations([st], [near, far], **KW)
    overrides = [
        MatchOverride("exclude", "운정중앙", "경의중앙선", "national:1"),
        MatchOverride("include", "운정중앙", "경의중앙선", "national:2"),
        MatchOverride("include", "없는역", "경의중앙선", "national:2"),
    ]
    out, unapplied = apply_match_overrides(
        pairs, overrides, [st], [near, far], detour_factor=1.3, walk_speed_m_per_min=70)
    assert [(p.lot_id, p.match_reason) for p in out] == [("national:2", MATCH_MANUAL)]
    assert 775 < out[0].walk_m < 785
    assert [o.station_name for o in unapplied] == ["없는역"]


def test_override_already_matched_is_reported():
    st, near = station(), lot(1, 100 * M)
    pairs = match_stations([st], [near], **KW)
    out, unapplied = apply_match_overrides(
        pairs, [MatchOverride("include", "운정중앙", "경의중앙선", "national:1")], [st], [near],
        detour_factor=1.3, walk_speed_m_per_min=70)
    assert len(out) == 1 and len(unapplied) == 1
