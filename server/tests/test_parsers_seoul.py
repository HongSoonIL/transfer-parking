"""서울 열린데이터광장 저장 응답(data/fixtures/seoul)으로 파서를 검증한다."""

from batch.parsers import parse_seoul_info, parse_seoul_live


def _live_rows(load_fixture):
    return load_fixture("seoul/GetParkingInfo_sample.json")["GetParkingInfo"]["row"]


def test_live_keeps_only_realtime_lots(load_fixture):
    rows = _live_rows(load_fixture)
    snaps = parse_seoul_live(rows)
    realtime = [r for r in rows if r["PRK_STTS_YN"] == "1"]
    assert len(realtime) < len(rows), "fixture에 실시간 미연계 주차장이 있어야 한다"
    assert {s.seoul_code for s in snaps} == {r["PKLT_CD"] for r in realtime}


def test_live_available_is_capacity_minus_occupied(load_fixture):
    rows = _live_rows(load_fixture)
    raw = {r["PKLT_CD"]: r for r in rows}
    for s in parse_seoul_live(rows):
        r = raw[s.seoul_code]
        assert s.capacity == int(r["TPKCT"])
        assert s.available == max(int(r["TPKCT"]) - int(r["NOW_PRK_VHCL_CNT"]), 0)
        assert s.observed_at.strftime("%Y-%m-%d %H:%M:%S") == r["NOW_PRK_VHCL_UPDT_TM"]


def _info(load_fixture):
    rows = load_fixture("seoul/GetParkInfo_sample.json")["GetParkInfo"]["row"]
    return rows, {l.seoul_code: l for l in parse_seoul_info(rows)}


def test_info_drops_lots_without_coordinates(load_fixture):
    rows, lots = _info(load_fixture)
    no_coord = {r["PKLT_CD"] for r in rows} - {r["PKLT_CD"] for r in rows if r["LAT"] and r["LOT"]}
    assert no_coord, "fixture에 좌표 없는 주차장이 있어야 한다"
    assert not (no_coord & lots.keys())


def test_info_drops_bus_and_resident_only_lots(load_fixture):
    rows, lots = _info(load_fixture)
    excluded = {r["PKLT_CD"] for r in rows if r["OPER_SE"] in ("2", "4")}
    assert excluded, "fixture에 버스전용 주차장이 있어야 한다"
    assert not (excluded & lots.keys())


def test_info_averages_multi_row_street_parking(load_fixture):
    rows, lots = _info(load_fixture)
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["PKLT_CD"], []).append(r)
    code, grp = next((c, g) for c, g in groups.items() if len(g) >= 3 and c in lots)
    lot = lots[code]
    assert abs(lot.lat - sum(r["LAT"] for r in grp) / len(grp)) < 1e-9
    assert min(r["LOT"] for r in grp) <= lot.lng <= max(r["LOT"] for r in grp)


def test_info_fee_and_hours(load_fixture):
    rows, lots = _info(load_fixture)
    checked = 0
    for r in rows:
        lot = lots.get(r["PKLT_CD"])
        if lot is None:
            continue
        checked += 1
        assert lot.fee.is_free == (r["CHGD_FREE_SE"] == "N")  # Y=유료, N=무료
        assert lot.fee.basic_fee == int(r["PRK_CRG"])
        all_day = all(
            r[o] == "0000" and r[c] == "2400"
            for o, c in [("WD_OPER_BGNG_TM", "WD_OPER_END_TM"),
                         ("WE_OPER_BGNG_TM", "WE_OPER_END_TM"), ("LHLDY_BGNG", "LHLDY")]
        )
        assert lot.hours.is_24h == all_day
    assert checked


def test_info_lot_type_from_kind(load_fixture):
    rows, lots = _info(load_fixture)
    kinds = {r["PKLT_CD"]: r["PKLT_KND"] for r in rows}
    for code, lot in lots.items():
        assert lot.lot_type == {"NS": "노상", "NW": "노외"}.get(kinds[code])
