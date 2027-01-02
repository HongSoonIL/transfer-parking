"""1단계 적재 파이프라인: 역 · 주차장 · 환승주차장 → 매칭 → DB.

    python -m batch.load            # 전체 적재 (원천 캐시가 있으면 재사용)
    python -m batch.load --refresh  # 외부 API를 다시 받아 캐시 갱신

원천 파일 위치 (data/raw는 커밋하지 않음):
    data/raw/stations/*.xlsx|csv   전국도시철도역사정보표준데이터 (없으면 서울 역사마스터 API)
    data/raw/parking/*.csv         전국주차장정보표준데이터 파일 버전 (API 대신 쓸 때)
    data/raw/transfer/*.csv        국가철도공단 노선별 환승주차장
API 응답은 data/raw/cache/에 JSON으로 저장해 다시 쓴다.
환승주차장 목록에만 있는 주차장은 카카오 로컬로 위치를 찾는다 (batch.transfer_places, .env의 KAKAO_REST_API_KEY).
"""

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import config
from adapters import data_go_kr, kakao, seoul_parking
from adapters.http import ExternalApiError
from db import connect, init_schema
from engine.models import Point

from . import matching, transfer_places
from .models import ParkingLot, Station, StationParking
from .parsers import (
    parse_manual_lots,
    parse_match_overrides,
    parse_national_parking,
    parse_seoul_info,
    parse_seoul_stations,
    parse_stations,
    parse_transfer_lots,
    read_table,
)

CACHE = config.RAW_DIR / "cache"


def _files(sub: str, *exts: str) -> list[Path]:
    d = config.RAW_DIR / sub
    return sorted(p for p in d.glob("*") if p.suffix.lower() in exts) if d.exists() else []


def _cached(name: str, fetch, refresh: bool) -> list[dict]:
    path = CACHE / f"{name}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    rows = fetch()
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def load_stations(refresh: bool) -> list[Station]:
    """전국 표준데이터 파일이 있으면 그것을, 없으면 서울 역사마스터 API(수도권)를 쓴다."""
    files = _files("stations", ".xlsx", ".csv")
    if files:
        print(f"  역: 파일 {len(files)}개 사용")
        return parse_stations(r for f in files for r in read_table(f))
    try:
        rows = _cached("seoul_station_master", seoul_parking.fetch_station_master, refresh)
    except ExternalApiError as e:
        sys.exit(
            f"서울 역사마스터 API 실패: {e}\n"
            "전국도시철도역사정보표준데이터 파일을 data/raw/stations/에 넣어도 됩니다."
        )
    print("  역: 서울 역사마스터 API 사용 (수도권만)")
    return parse_seoul_stations(rows)


def load_national(refresh: bool) -> list[ParkingLot]:
    files = _files("parking", ".csv", ".xlsx")
    if files:
        print(f"  전국주차장: 파일 {len(files)}개 사용")
        return parse_national_parking(r for f in files for r in read_table(f))

    def fetch():
        rows = []
        for page in data_go_kr.iter_parking_standard():
            rows.extend(page)
            print(f"    받는 중… {len(rows):,}건", flush=True)
        return rows

    try:
        rows = _cached("parking_standard", fetch, refresh)
    except ExternalApiError as e:
        sys.exit(
            f"전국주차장정보표준데이터 API 실패: {e}\n"
            "공공데이터포털에서 활용신청이 승인됐는지 확인하거나, 파일 버전을 "
            "data/raw/parking/에 넣어 주세요."
        )
    print(f"  전국주차장: API {len(rows):,}행")
    return parse_national_parking(rows)


class TransferPlaceSearch:
    """환승주차장 목록 줄 → 카카오 로컬 '주차장' 검색 결과. data/raw/cache/transfer_places.json에 저장해 다시 쓴다.

    결과(좌표)는 카카오 응답이라 data/raw(커밋하지 않음)에만 둔다. 한 번 적재에 못 이은 줄 수만큼(수십 건) 부른다.
    """

    def __init__(self, refresh: bool):
        self.path = CACHE / "transfer_places.json"
        self.cache: dict[str, list] = (
            json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() and not refresh else {}
        )
        self.calls = 0
        self.error: str | None = None

    def __call__(self, query: str, st: Station) -> list[transfer_places.Place]:
        key = f"{st.name}|{st.lat:.5f},{st.lng:.5f}|{query}"
        if key not in self.cache:
            if self.error:
                return []
            try:
                raw = kakao.fetch_keyword(query, near=Point(st.lat, st.lng),
                                          radius_m=config.TRANSFER_LINK_LIMIT_M, category=kakao.PARKING_CATEGORY)
            except (ExternalApiError, RuntimeError) as e:  # RuntimeError: .env에 키 없음
                self.error = str(e)
                return []
            self.calls += 1
            self.cache[key] = [[n, p.lat, p.lng, a] for n, p, a in kakao.parse_keyword(raw)]
        return [tuple(x) for x in self.cache[key]]

    def save(self) -> None:
        CACHE.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")


def _file_date(paths: list[Path]) -> date | None:
    """'..._20260630.CSV' → 2026-06-30 (가장 늦은 날짜)."""
    found = [m.group(1) for p in paths if (m := re.search(r"(20\d{6})", p.stem))]
    if not found:
        return None
    s = max(found)
    return date(int(s[:4]), int(s[4:6]), int(s[6:]))


def write_all(
    conn,
    stations: list[Station],
    lots: list[ParkingLot],
    pairs: list[StationParking],
    links: list[matching.TransferLink],
) -> None:
    with conn.transaction():
        # 기차역 주차장(batch.rail이 찾아 넣은 것)은 여기서 다시 만들지 않으므로 남겨 둔다
        conn.execute("CREATE TEMP TABLE keep_rail_lots ON COMMIT DROP AS "
                     "SELECT * FROM parking_lots WHERE source = 'rail_station'")
        conn.execute("TRUNCATE station_parking, transfer_lot_links, stations, parking_lots")
        conn.execute("INSERT INTO parking_lots SELECT * FROM keep_rail_lots")
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO stations (station_id, name, line, operator, geom) VALUES "
                "(%s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography)",
                [(s.station_id, s.name, s.line, s.operator, s.lng, s.lat) for s in stations],
            )
            cur.executemany(
                """INSERT INTO parking_lots (
                    lot_id, source, source_id, name, address, capacity, geom,
                    is_free, basic_minutes, basic_fee, extra_unit_minutes, extra_unit_fee,
                    daily_max_fee, monthly_pass_fee, is_transfer_lot, transfer_fee_note,
                    weekday_open, weekday_close, saturday_open, saturday_close,
                    holiday_open, holiday_close, is_24h, reference_date, seoul_code, lot_type
                ) VALUES (%s, %s, %s, %s, %s, %s,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                [
                    (
                        l.lot_id, l.source, l.source_id, l.name, l.address, l.capacity,
                        l.lng, l.lat,
                        l.fee.is_free, l.fee.basic_minutes, l.fee.basic_fee,
                        l.fee.extra_unit_minutes, l.fee.extra_unit_fee, l.fee.daily_max_fee,
                        l.fee.monthly_pass_fee, l.is_transfer_lot, l.fee.transfer_fee_note,
                        l.hours.weekday_open, l.hours.weekday_close,
                        l.hours.saturday_open, l.hours.saturday_close,
                        l.hours.holiday_open, l.hours.holiday_close, l.hours.is_24h,
                        l.reference_date, l.seoul_code, l.lot_type,
                    )
                    for l in lots
                ],
            )
            cur.executemany(
                "INSERT INTO station_parking (station_id, lot_id, straight_m, walk_m, walk_min, match_reason) VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    (p.station_id, p.lot_id, p.straight_m, p.walk_m, p.walk_min,
                     p.match_reason)
                    for p in pairs
                ],
            )
            cur.executemany(
                "INSERT INTO transfer_lot_links (line, station_name, lot_name, exit_no, "
                "capacity, fee_text, lot_id, reason) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    (k.transfer.line, k.transfer.station_name, k.transfer.lot_name,
                     k.transfer.exit_no, k.transfer.capacity, k.transfer.fee_text,
                     k.lot_id, k.reason)
                    for k in links
                ],
            )


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="외부 API 캐시를 무시하고 다시 받기")
    args = ap.parse_args(argv)

    print("1) 역")
    stations = load_stations(args.refresh)
    print(f"  역 {len(stations):,}곳")

    print("2) 주차장")
    national = load_national(args.refresh)
    seoul = parse_seoul_info(_cached("seoul_park_info", seoul_parking.fetch_park_info, args.refresh))
    lots = matching.merge_seoul_lots(national, seoul)
    linked = sum(1 for l in lots if l.source == "national" and l.seoul_code)
    print(f"  전국 {len(national):,} + 서울 단독 {len(lots) - len(national):,} "
          f"(서울 코드가 붙은 전국 주차장 {linked:,})")
    manual_path = config.MANUAL_DIR / "manual_lots.csv"
    manual = parse_manual_lots(read_table(manual_path)) if manual_path.exists() else []
    known = {l.lot_id for l in lots}
    lots += [l for l in manual if l.lot_id not in known]
    print(f"  직접 넣은 주차장 {len(manual)}곳: {', '.join(l.name for l in manual) or '없음'}")

    print("3) 환승주차장 목록")
    transfer_files = _files("transfer", ".csv", ".xlsx")
    transfers = parse_transfer_lots(r for f in transfer_files for r in read_table(f))
    links = matching.link_transfer_lots(transfers, lots, stations, config.TRANSFER_LINK_LIMIT_M)
    search = TransferPlaceSearch(args.refresh)
    placed = transfer_places.place_unlinked(links, stations, lots, search, limit_m=config.TRANSFER_LINK_LIMIT_M,
                                            reference_date=_file_date(transfer_files))
    search.save()
    links, lots = placed.links, lots + placed.new_lots
    lots = matching.mark_transfer_by_name(matching.apply_transfer_links(lots, links))
    print(f"  {len(transfers)}행, 연결 {sum(1 for k in links if k.lot_id)} · "
          f"사유별 {dict(Counter(k.reason for k in links))}")
    print(f"  장소 검색: 카카오 로컬 {search.calls}건 호출, 새 주차장 {len(placed.new_lots)}곳")
    if search.error:
        print(f"    검색 중단 (남은 줄은 다음 적재 때 다시 찾음): {search.error}")
    for t in placed.not_found:
        print(f"    못 찾음 → manual_lots.csv에 넣을 수 있음: {t.line} {t.station_name} '{t.lot_name}'")

    print("4) 역-주차장 매칭")
    pairs = matching.match_stations(
        stations, lots,
        walk_limit_m=config.MATCH_WALK_LIMIT_M,
        detour_factor=config.WALK_DETOUR_FACTOR,
        walk_speed_m_per_min=config.WALK_SPEED_M_PER_MIN,
        transfer_limit_m=config.TRANSFER_LINK_LIMIT_M,
        transfer_links=links,
    )
    overrides_path = config.MANUAL_DIR / "match_overrides.csv"
    overrides = parse_match_overrides(read_table(overrides_path)) if overrides_path.exists() else []
    pairs, unapplied = matching.apply_match_overrides(
        pairs, overrides, stations, lots,
        detour_factor=config.WALK_DETOUR_FACTOR,
        walk_speed_m_per_min=config.WALK_SPEED_M_PER_MIN,
    )
    print(f"  수동 보정 {len(overrides) - len(unapplied)}/{len(overrides)}건 적용")
    for o in unapplied:
        print(f"    적용 못 함 (역·주차장을 못 찾았거나 이미 같은 상태): {o.action} {o.station_name} {o.line} {o.lot_id}")
    matched_stations = len({p.station_id for p in pairs})
    print(f"  매칭 {len(pairs):,}쌍 · 주차장이 있는 역 {matched_stations:,}/{len(stations):,} · "
          f"사유별 {dict(Counter(p.match_reason for p in pairs))}")
    print(f"  환승주차장 표시 {sum(l.is_transfer_lot for l in lots):,}곳 · "
          f"부설 {sum(l.lot_type == '부설' for l in lots):,}곳")

    print("5) DB 저장")
    with connect() as conn:
        init_schema(conn)
        write_all(conn, stations, lots, pairs, links)
    print(f"완료 ({date.today().isoformat()})")


if __name__ == "__main__":
    main()
