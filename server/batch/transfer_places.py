"""환승주차장 목록에만 있고 전국주차장 데이터에 없는 주차장의 위치를 장소 검색으로 찾는다.

환승주차장 목록(국가철도공단 CSV)은 좌표가 없어 이름으로 전국 주차장과 잇는다 (matching.link_transfer_lots).
짝을 못 찾은 줄은 그 역 반경 안에서 '주차장' 분류로 장소를 검색해 좌표를 얻는다.
- 찾은 곳 근처(SAME_SPOT_M)에 이미 있는 주차장이 있으면 이름만 다른 같은 주차장으로 보고 그것과 잇는다.
- 없으면 목록의 면수·운영시간·요금(단위가 적힌 것만)으로 새 주차장(source 'transfer_list')을 만든다.
검색은 search 인자로 받아서 이 모듈은 외부 API를 직접 부르지 않는다 (batch.load가 카카오 로컬을 넘긴다).
"""

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

from .matching import GridIndex, TransferLink, names_similar
from .models import OperatingHours, ParkingLot, Station, TransferLot
from .parsers import normalize_name, parse_hours_range, parse_transfer_fee, station_base_name
from engine.geo import haversine_m

NO_NAME_MATCH = "근처에 이름이 맞는 주차장 없음"
FOUND_NEW = "장소 검색 · 새 주차장"
FOUND_EXISTING = "장소 검색 · 같은 자리 주차장"
NOT_FOUND = "장소 검색 · 못 찾음"

SAME_SPOT_M = 50  # 이 안에 전국 데이터 주차장이 있으면 같은 주차장으로 본다

Place = tuple[str, float, float, str]  # (장소명, 위도, 경도, 주소)
Search = Callable[[str, Station], list[Place]]  # (검색어, 역) → 그 역 반경 안 '주차장' 분류 장소


@dataclass
class PlacedResult:
    links: list[TransferLink]
    new_lots: list[ParkingLot]
    not_found: list[TransferLot]


def search_query(t: TransferLot) -> str:
    """'A주차장'처럼 역 이름이 없는 주차장명은 앞에 '{역}역'을 붙인다."""
    base = station_base_name(t.station_name)
    return t.lot_name if base and base in normalize_name(t.lot_name) else f"{base}역 {t.lot_name}"


def search_queries(t: TransferLot) -> list[str]:
    """처음 검색어에 맞는 곳이 없으면 '{역}역 주차장'으로 한 번 더 찾는다."""
    first = search_query(t)
    fallback = f"{station_base_name(t.station_name)}역 주차장"
    return [first] if fallback == first else [first, fallback]


_LOOSE_WORDS = ("주차빌딩", "주차장", "공영", "환승", "노외", "노상")


def loose_name(name: str, base: str) -> str:
    """느슨한 비교용: '{역}역'의 '역', 괄호 기호, 공백, 공영·환승 같은 말을 뺀다.

    '방화(서) 공영주차장'·'방화역 서 공영주차장' → '방화서', '오산대B'·'오산대역 B주차장' → '오산대B'.
    """
    s = name.replace(f"{base}역", base) if base else name
    s = re.sub(r"[()\[\]\s·\-_.,]", "", s)
    for w in _LOOSE_WORDS:
        s = s.replace(w, "")
    return s


def _loose_match(lot_name: str, place_name: str, base: str) -> bool:
    a, b = loose_name(lot_name, base), loose_name(place_name, base)
    if not a or not b:
        return False
    if a == b:
        return True
    if a == base:  # '천호역 공영주차장' → '천호'는 역 근처 아무 주차장에나 들어 있다
        return False
    return a in b and (len(a) >= 3 or base in b)


def pick_place(t: TransferLot, station: Station, places: list[Place], limit_m: float) -> Place | None:
    """이름이 맞는 곳 → 느슨한 이름이 맞는 곳 → 역 이름과 '환승'이 함께 들어간 곳(목록 이름에도 '환승'이 있을 때).

    같은 순위면 역에서 가까운 쪽. 맞는 곳이 없으면 None (가까운 아무 주차장을 고르지 않는다).
    """
    base = station_base_name(t.station_name)
    query = search_query(t)
    best: tuple[int, float, Place] | None = None
    for p in places:
        name, lat, lng, _ = p
        d = haversine_m(station.lat, station.lng, lat, lng)
        if d > limit_m:
            continue
        if names_similar(name, t.lot_name) or names_similar(name, query):
            rank = 0
        elif _loose_match(t.lot_name, name, base):
            rank = 1
        elif "환승" in t.lot_name and "환승" in name and base in normalize_name(name):
            rank = 2
        else:
            continue
        if best is None or (rank, d) < (best[0], best[1]):
            best = (rank, d, p)
    return best[2] if best else None


def transfer_lot_id(t: TransferLot) -> str:
    key = "|".join([t.line, t.station_name, t.lot_name, t.exit_no or ""])
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def lot_from_place(t: TransferLot, place: Place, reference_date: date | None) -> ParkingLot:
    _, lat, lng, address = place
    wo, wc = parse_hours_range(t.weekday_hours)
    ho, hc = parse_hours_range(t.holiday_hours)
    sid = transfer_lot_id(t)
    return ParkingLot(
        lot_id=f"transfer_list:{sid}", source="transfer_list", source_id=sid,
        name=t.lot_name, lat=lat, lng=lng, capacity=t.capacity, address=address or None,
        fee=parse_transfer_fee(t.fee_text),
        # 목록에는 평일·휴일만 있어 토요일은 휴일 시간을 쓴다
        hours=OperatingHours(wo, wc, ho, hc, ho, hc),
        reference_date=reference_date, is_transfer_lot=True,
    )


def place_unlinked(
    links: list[TransferLink],
    stations: list[Station],
    lots: list[ParkingLot],
    search: Search,
    *,
    limit_m: float,
    reference_date: date | None,
    same_spot_m: float = SAME_SPOT_M,
) -> PlacedResult:
    """이름으로 못 이은 줄(NO_NAME_MATCH)만 검색한다. '역 좌표 없음'(수도권 밖 역)은 그대로 둔다."""
    stations_by_name: dict[str, list[Station]] = {}
    for st in stations:
        stations_by_name.setdefault(station_base_name(st.name), []).append(st)
    used = {k.lot_id for k in links if k.lot_id}
    index = GridIndex(lots)

    out_links: list[TransferLink] = []
    new_lots: list[ParkingLot] = []
    by_spot: dict[tuple[float, float], str] = {}  # 같은 장소가 두 줄에 나오면(출구만 다름) 한 주차장
    not_found: list[TransferLot] = []
    for k in links:
        if k.lot_id or k.reason != NO_NAME_MATCH:
            out_links.append(k)
            continue
        t = k.transfer
        sts = stations_by_name.get(station_base_name(t.station_name)) or []
        station = next((s for s in sts if s.line == t.line), sts[0] if sts else None)
        place = None
        for q in search_queries(t) if station else []:
            if place := pick_place(t, station, search(q, station), limit_m):
                break
        if place is None:
            not_found.append(t)
            out_links.append(replace(k, reason=NOT_FOUND))
            continue
        _, lat, lng, _ = place
        spot = (round(lat, 6), round(lng, 6))
        if spot in by_spot:
            out_links.append(replace(k, lot_id=by_spot[spot], reason=FOUND_NEW))
            continue
        near = [(l, d) for l, d in index.within(lat, lng, same_spot_m) if l.lot_id not in used]
        if near:
            lot = min(near, key=lambda x: x[1])[0]
            used.add(lot.lot_id)
            by_spot[spot] = lot.lot_id
            out_links.append(replace(k, lot_id=lot.lot_id, reason=FOUND_EXISTING))
            continue
        lot = lot_from_place(t, place, reference_date)
        new_lots.append(lot)
        by_spot[spot] = lot.lot_id
        out_links.append(replace(k, lot_id=lot.lot_id, reason=FOUND_NEW))
    return PlacedResult(out_links, new_lots, not_found)
