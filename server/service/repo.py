"""경로 계산에 쓰는 DB 조회 (1단계에서 적재한 역·주차장·매칭)."""

from datetime import date

import config
from engine.geo import haversine_m
from engine.models import FeeRule, Hours, Lot, Point, StationGroup

_LOT_COLS = """
    l.lot_id, l.name, ST_Y(l.geom::geometry), ST_X(l.geom::geometry), l.capacity, l.lot_type,
    l.is_transfer_lot, l.is_free, l.basic_minutes, l.basic_fee, l.extra_unit_minutes,
    l.extra_unit_fee, l.daily_max_fee, l.transfer_fee_note,
    l.weekday_open, l.weekday_close, l.saturday_open, l.saturday_close,
    l.holiday_open, l.holiday_close, l.is_24h, l.reference_date, l.seoul_code
"""


def _lot(row, walk_m: float, walk_min: float) -> Lot:
    (lot_id, name, lat, lng, capacity, lot_type, is_transfer, is_free, bmin, bfee, umin, ufee,
     daily, tnote, wo, wc, so, sc, ho, hc, is_24h, ref, seoul_code) = row
    return Lot(
        lot_id=lot_id, name=name, point=Point(lat, lng), walk_m=walk_m, walk_min=walk_min,
        capacity=capacity, lot_type=lot_type, is_transfer_lot=is_transfer,
        fee=FeeRule(is_free, bmin, bfee, umin, ufee, daily, tnote),
        hours=Hours(wo, wc, so, sc, ho, hc, is_24h),
        reference_date=ref.isoformat() if isinstance(ref, date) else None,
        has_live=seoul_code is not None,
    )


class Repo:
    def __init__(self, conn):
        self.conn = conn

    def station_groups(self, origin: Point, radius_m: float) -> list[StationGroup]:
        """출발지 반경 안에서 주차장이 매칭된 역. 같은 이름의 가까운 역(노선별 행)은 하나로 묶는다."""
        rows = self.conn.execute(
            f"""SELECT s.station_id, s.name, s.line, ST_Y(s.geom::geometry), ST_X(s.geom::geometry),
                       sp.walk_m, sp.walk_min, {_LOT_COLS}
                FROM stations s
                JOIN station_parking sp USING (station_id)
                JOIN parking_lots l USING (lot_id)
                WHERE ST_DWithin(s.geom, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s)
                ORDER BY s.station_id, sp.walk_m""",
            (origin.lng, origin.lat, radius_m),
        ).fetchall()
        stations: dict[str, dict] = {}
        for sid, name, line, slat, slng, walk_m, walk_min, *lot_row in rows:
            st = stations.setdefault(sid, {"name": name, "line": line, "point": Point(slat, slng), "lots": {}})
            st["lots"].setdefault(lot_row[0], _lot(lot_row, walk_m, walk_min))
        return group_stations(stations, config.STATION_GROUP_RADIUS_M)

    def dest_lots(self, dest: Point, radius_m: float) -> list[Lot]:
        """도착지 주변 주차장 ('자가용으로 끝까지' 비교 기준용). 도보는 직선 × 보정 계수."""
        rows = self.conn.execute(
            f"""SELECT {_LOT_COLS} FROM parking_lots l
                WHERE ST_DWithin(l.geom, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s)""",
            (dest.lng, dest.lat, radius_m),
        ).fetchall()
        lots = []
        for row in rows:
            walk_m = haversine_m(dest.lat, dest.lng, row[2], row[3]) * config.WALK_DETOUR_FACTOR
            lots.append(_lot(row, walk_m, round(walk_m / config.WALK_SPEED_M_PER_MIN, 1)))
        return lots

    def nearest_address(self, p: Point) -> str | None:
        """좌표에서 가장 가까운 주차장 주소 (유가 지역을 정할 때 씀. 외부 API 없이 시군구를 얻는다)."""
        row = self.conn.execute(
            """SELECT address FROM parking_lots WHERE address IS NOT NULL
               ORDER BY geom <-> ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography LIMIT 1""",
            (p.lng, p.lat),
        ).fetchone()
        return row[0] if row else None

    def find_station(self, name: str) -> tuple[str, Point] | None:
        """역 이름으로 좌표 찾기 ('명동', '명동역' 모두)."""
        base = name.strip()
        candidates = [base, base[:-1]] if base.endswith("역") and len(base) > 1 else [base, base + "역"]
        row = self.conn.execute(
            "SELECT name, ST_Y(geom::geometry), ST_X(geom::geometry) FROM stations "
            "WHERE name = ANY(%s) ORDER BY station_id LIMIT 1",
            (candidates,),
        ).fetchone()
        return (row[0], Point(row[1], row[2])) if row else None


def group_stations(stations: dict[str, dict], radius_m: float) -> list[StationGroup]:
    """이름이 같고 radius_m 안에 있는 역을 묶는다. 이름이 같아도 멀면(예: 경의중앙선 운정 vs GTX-A 운정) 따로."""
    groups: list[StationGroup] = []
    for sid in sorted(stations):
        st = stations[sid]
        for g in groups:
            if g.name == st["name"] and haversine_m(
                    g.point.lat, g.point.lng, st["point"].lat, st["point"].lng) <= radius_m:
                if st["line"] not in g.lines:
                    g.lines.append(st["line"])
                known = {l.lot_id for l in g.lots}
                g.lots.extend(l for lid, l in st["lots"].items() if lid not in known)
                break
        else:
            groups.append(StationGroup(key=sid, name=st["name"], lines=[st["line"]],
                                       point=st["point"], lots=list(st["lots"].values())))
    return groups
