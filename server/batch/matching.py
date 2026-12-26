"""역-주차장 매칭과 원천 간 연결. 모두 순수 함수다 (DB·외부 API 없음)."""

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from math import cos, floor, radians
from typing import Generic, Iterable, TypeVar

from engine.geo import haversine_m

from .models import MatchOverride, ParkingLot, Station, StationParking, TransferLot
from .parsers import normalize_name, station_base_name

T = TypeVar("T")

_CELL_DEG = 0.01  # 위도 기준 약 1.1km

# StationParking.match_reason
MATCH_WALK = "walk"  # 도보 거리 기준 안
MATCH_TRANSFER_LIST = "transfer_list"  # 환승주차장 목록에 그 역 이름으로 올라 있음
MATCH_STATION_NAME = "station_name"  # 도보 기준 밖이지만 이름에 "역이름+역"이 들어 있음
MATCH_MANUAL = "manual"  # data/manual/match_overrides.csv로 직접 넣음


class GridIndex(Generic[T]):
    """좌표 격자 인덱스. 반경 검색을 전수 비교 없이 한다."""

    def __init__(self, items: Iterable[T], key=lambda x: (x.lat, x.lng)):
        self._key = key
        self._cells: dict[tuple[int, int], list[T]] = defaultdict(list)
        for item in items:
            lat, lng = key(item)
            self._cells[self._cell(lat, lng)].append(item)

    @staticmethod
    def _cell(lat: float, lng: float) -> tuple[int, int]:
        return floor(lat / _CELL_DEG), floor(lng / _CELL_DEG)

    def within(self, lat: float, lng: float, radius_m: float) -> list[tuple[T, float]]:
        """반경 안의 항목과 거리(m)를 가까운 순으로."""
        dlat = radius_m / 111_000
        dlng = radius_m / (111_000 * max(cos(radians(lat)), 0.1))
        r_lat = int(dlat / _CELL_DEG) + 1
        r_lng = int(dlng / _CELL_DEG) + 1
        c_lat, c_lng = self._cell(lat, lng)
        found = []
        for i in range(c_lat - r_lat, c_lat + r_lat + 1):
            for j in range(c_lng - r_lng, c_lng + r_lng + 1):
                for item in self._cells.get((i, j), ()):
                    ilat, ilng = self._key(item)
                    d = haversine_m(lat, lng, ilat, ilng)
                    if d <= radius_m:
                        found.append((item, d))
        found.sort(key=lambda t: t[1])
        return found


def names_similar(a: str | None, b: str | None) -> bool:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    # 짧은 이름(예: '다른')은 아무 데나 포함되므로 포함 비교는 3글자 이상일 때만
    short, long_ = sorted((na, nb), key=len)
    return len(short) >= 3 and short in long_


# ---------------------------------------------------------------- 1. 서울 코드 ↔ 전국 주차장


def merge_seoul_lots(
    national: list[ParkingLot], seoul: list[ParkingLot], radius_m: float = 150
) -> list[ParkingLot]:
    """전국 데이터에 서울 코드를 붙이고, 짝이 없는 서울 주차장은 그대로 추가한다.

    짝 조건: 반경 안에 있고 이름이 비슷한 가장 가까운 전국 주차장. 한 전국 주차장에는
    서울 코드 하나만 붙인다.
    """
    index = GridIndex(national)
    taken: dict[str, str] = {}  # national lot_id → seoul code
    extra: list[ParkingLot] = []
    for s in seoul:
        match = next(
            (
                lot
                for lot, _ in index.within(s.lat, s.lng, radius_m)
                if lot.lot_id not in taken and names_similar(lot.name, s.name)
            ),
            None,
        )
        if match is None:
            extra.append(s)
        else:
            taken[match.lot_id] = s.seoul_code
    merged = [replace(lot, seoul_code=taken.get(lot.lot_id, lot.seoul_code)) for lot in national]
    return merged + extra


# ---------------------------------------------------------------- 2. 환승주차장 CSV ↔ 주차장


@dataclass
class TransferLink:
    transfer: TransferLot
    lot_id: str | None  # None이면 좌표가 있는 주차장을 찾지 못함
    reason: str


def link_transfer_lots(
    transfers: list[TransferLot],
    lots: list[ParkingLot],
    stations: list[Station],
    limit_m: float,
) -> list[TransferLink]:
    """역 이름으로 역 좌표를 찾고, 그 근처에서 이름이 맞는 주차장을 고른다.

    우선순위: 주차장 이름 일치/포함 → 역 이름 + '환승'이 들어간 주차장. 같은 순위면 가까운 쪽.
    """
    stations_by_name: dict[str, list[Station]] = defaultdict(list)
    for st in stations:
        stations_by_name[station_base_name(st.name)].append(st)
    index = GridIndex(lots)

    links: list[TransferLink] = []
    used: set[str] = set()
    for t in transfers:
        base = station_base_name(t.station_name)
        sts = stations_by_name.get(base)
        if not sts:
            links.append(TransferLink(t, None, "역 좌표 없음"))
            continue
        best: tuple[int, float, ParkingLot] | None = None
        for st in sts:
            for lot, d in index.within(st.lat, st.lng, limit_m):
                if lot.lot_id in used:
                    continue
                if names_similar(lot.name, t.lot_name):
                    rank = 0
                elif base in normalize_name(lot.name) and "환승" in lot.name:
                    rank = 1
                else:
                    continue
                if best is None or (rank, d) < (best[0], best[1]):
                    best = (rank, d, lot)
        if best is None:
            links.append(TransferLink(t, None, "근처에 이름이 맞는 주차장 없음"))
        else:
            used.add(best[2].lot_id)
            links.append(
                TransferLink(t, best[2].lot_id, "이름 일치" if best[0] == 0 else "역명+환승")
            )
    return links


def apply_transfer_links(lots: list[ParkingLot], links: list[TransferLink]) -> list[ParkingLot]:
    by_lot = {l.lot_id: l.transfer for l in links if l.lot_id}
    out = []
    for lot in lots:
        t = by_lot.get(lot.lot_id)
        if t is None:
            out.append(lot)
            continue
        out.append(
            replace(
                lot,
                is_transfer_lot=True,
                # 직접 넣은 주차장(data/manual/manual_lots.csv)의 할인 문구가 목록 원문보다 정확하면 그것을 둔다
                fee=replace(lot.fee, transfer_fee_note=lot.fee.transfer_fee_note or t.fee_text),
                capacity=lot.capacity or t.capacity,
            )
        )
    return out


def mark_transfer_by_name(lots: list[ParkingLot]) -> list[ParkingLot]:
    """이름에 '환승'이 들어간 주차장은 환승주차장 목록에 없어도 환승주차장으로 표시한다.

    국가철도공단 목록에 빠진 노선(예: 경의중앙선)의 환승주차장을 잡기 위해서다.
    """
    return [
        replace(lot, is_transfer_lot=True) if not lot.is_transfer_lot and "환승" in lot.name else lot
        for lot in lots
    ]


def named_after_station(lot_name: str, station_name: str) -> bool:
    """'일산역 공영주차장'처럼 주차장 이름에 '역이름+역'이 들어 있는지."""
    base = station_base_name(station_name)
    if not base:
        return False
    # 앞에 한글이 붙으면 다른 역('신방화역'≠'방화역'), 뒤가 '사'면 '역사거리' 같은 지명이다
    pattern = rf"(?<![가-힣]){re.escape(base)}역(?!사)"
    return re.search(pattern, normalize_name(lot_name)) is not None


# ---------------------------------------------------------------- 3. 역 ↔ 주차장


def match_stations(
    stations: list[Station],
    lots: list[ParkingLot],
    *,
    walk_limit_m: float,
    detour_factor: float,
    walk_speed_m_per_min: float,
    transfer_limit_m: float,
    transfer_links: list[TransferLink] = (),
) -> list[StationParking]:
    """역마다 도보 walk_limit_m 안의 주차장을 매칭한다.

    다음 주차장은 transfer_limit_m(직선)까지 허용한다.
    - 환승주차장 목록에 그 역 이름으로 올라 있는 주차장
    - 이름에 '역이름+역'이 들어간 주차장 (예: 일산역의 '일산역' 주차장)
    역 좌표는 역사 중심이라 출입구까지의 실제 도보와 차이가 있다 (초기값으로 보정).
    """
    index = GridIndex(lots)
    transfer_by_station: dict[str, set[str]] = defaultdict(set)
    for link in transfer_links:
        if link.lot_id:
            transfer_by_station[station_base_name(link.transfer.station_name)].add(link.lot_id)

    straight_limit = walk_limit_m / detour_factor
    search_m = max(straight_limit, transfer_limit_m)
    result: list[StationParking] = []
    for st in stations:
        listed = transfer_by_station.get(station_base_name(st.name), set())
        for lot, d in index.within(st.lat, st.lng, search_m):
            if lot.lot_id in listed:
                reason = MATCH_TRANSFER_LIST
            elif d <= straight_limit:
                reason = MATCH_WALK
            elif named_after_station(lot.name, st.name):
                reason = MATCH_STATION_NAME
            else:
                continue
            walk = d * detour_factor
            result.append(
                StationParking(
                    station_id=st.station_id,
                    lot_id=lot.lot_id,
                    straight_m=round(d, 1),
                    walk_m=round(walk, 1),
                    walk_min=round(walk / walk_speed_m_per_min, 1),
                    match_reason=reason,
                )
            )
    return result


# ---------------------------------------------------------------- 4. 수동 보정


def apply_match_overrides(
    pairs: list[StationParking],
    overrides: list[MatchOverride],
    stations: list[Station],
    lots: list[ParkingLot],
    *,
    detour_factor: float,
    walk_speed_m_per_min: float,
) -> tuple[list[StationParking], list[MatchOverride]]:
    """보정을 적용하고, 대상을 찾지 못해 적용하지 못한 보정을 함께 돌려준다.

    역은 (이름, 노선)으로 찾는다. 역 원천이 바뀌어도 역번호와 달리 그대로 쓸 수 있다.
    """
    station_ids = {(st.name, st.line): st for st in stations}
    lot_by_id = {lot.lot_id: lot for lot in lots}
    out = list(pairs)
    unapplied: list[MatchOverride] = []
    for o in overrides:
        st = station_ids.get((o.station_name, o.line))
        lot = lot_by_id.get(o.lot_id)
        if st is None or lot is None:
            unapplied.append(o)
            continue
        existing = [p for p in out if p.station_id == st.station_id and p.lot_id == lot.lot_id]
        if o.action == "exclude":
            if not existing:
                unapplied.append(o)
            out = [p for p in out if not (p.station_id == st.station_id and p.lot_id == lot.lot_id)]
        elif o.action == "include":
            if existing:
                unapplied.append(o)  # 이미 규칙으로 매칭됨: 보정이 필요 없어졌다
                continue
            d = haversine_m(st.lat, st.lng, lot.lat, lot.lng)
            walk = d * detour_factor
            out.append(
                StationParking(
                    station_id=st.station_id,
                    lot_id=lot.lot_id,
                    straight_m=round(d, 1),
                    walk_m=round(walk, 1),
                    walk_min=round(walk / walk_speed_m_per_min, 1),
                    match_reason=MATCH_MANUAL,
                )
            )
        else:
            unapplied.append(o)
    return out, unapplied
