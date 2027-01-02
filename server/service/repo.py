"""경로 계산에 쓰는 DB 조회 (1단계에서 적재한 역·주차장·매칭, 코레일 시각표)."""

from datetime import date, datetime, timedelta

import config
from engine.fees import without_typos
from engine.geo import haversine_m
from engine.hubs import has_station_name
from engine.models import RAIL, DayType, FeeRule, Hours, Lot, Point, StationGroup, station_base
from engine.parking_status import LiveSnapshot, fill_rate, sensor_stuck
from engine.rail import RailData, RailTrain
from engine.timeutil import day_type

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
        fee=without_typos(FeeRule(is_free, bmin, bfee, umin, ufee, daily, tnote)),
        hours=Hours(wo, wc, so, sc, ho, hc, is_24h),
        reference_date=ref.isoformat() if isinstance(ref, date) else None,
        seoul_code=seoul_code,
    )


def _walk(straight_m: float) -> tuple[float, float]:
    """직선거리 → (도보 거리 m, 도보 시간 분)."""
    walk_m = straight_m * config.WALK_DETOUR_FACTOR
    return walk_m, round(walk_m / config.WALK_SPEED_M_PER_MIN, 1)


# 기차 시각표는 1,000여 편이라 검색마다 읽지 않고 프로세스가 함께 쓴다. 다시 적재하면(loaded_at) 새로 읽는다
_rail_cache: tuple[datetime, RailData] | None = None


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
        return [_lot(row, *_walk(haversine_m(dest.lat, dest.lng, row[2], row[3]))) for row in rows]

    def lots_near(self, p: Point, walk_limit_m: float) -> list[Lot]:
        """p에서 걸어서 walk_limit_m 안의 주차장 (버스 정류장용)."""
        return self.dest_lots(p, walk_limit_m / config.WALK_DETOUR_FACTOR)

    # ---------- 기차 (batch.rail) ----------
    def rail_data(self) -> RailData | None:
        """코레일 시각표·운임·역 좌표. 적재하지 않았으면 None."""
        global _rail_cache
        loaded = self.conn.execute("SELECT max(loaded_at) FROM rail_trains").fetchone()[0]
        if loaded is None:
            return None
        if _rail_cache is None or _rail_cache[0] != loaded:
            trains = [RailTrain(no, kind, frozenset(i for i, d in enumerate(days) if d == "1"),
                                tuple((name, minute) for name, minute in stops))
                      for no, days, kind, stops in self.conn.execute(
                          "SELECT train_no, days, kind, stops FROM rail_trains ORDER BY train_no, days")]
            points = {name: Point(lat, lng) for name, lat, lng in self.conn.execute(
                "SELECT name, ST_Y(geom::geometry), ST_X(geom::geometry) FROM rail_stations")}
            fares = {(g, a, b): fare for g, a, b, fare in self.conn.execute(
                "SELECT fare_group, station_a, station_b, fare FROM rail_fares")}
            basis = self.conn.execute("SELECT max(basis_date) FROM rail_trains").fetchone()[0]
            _rail_cache = (loaded, RailData(trains, points, fares, basis))
        return _rail_cache[1]

    def rail_groups(self, origin: Point, radius_m: float) -> list[StationGroup]:
        """출발지 반경 안의 기차역과 주차장. 주차장을 모르는 역도 넣는다 (lots가 빔, '대중교통만'에서 쓴다).

        걸어서 500m 안이거나 이름에 그 역이 들어간 1.5km 안의 주차장이다 (전철역 매칭과 같은 기준).
        """
        rows = self.conn.execute(
            f"""SELECT r.name, ST_Y(r.geom::geometry), ST_X(r.geom::geometry), ST_Distance(r.geom, l.geom), {_LOT_COLS}
                FROM rail_stations r LEFT JOIN parking_lots l ON ST_DWithin(r.geom, l.geom, %s)
                WHERE ST_DWithin(r.geom, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s)
                ORDER BY r.name, l.lot_id""",
            (config.TRANSFER_LINK_LIMIT_M, origin.lng, origin.lat, radius_m),
        ).fetchall()
        groups: dict[str, StationGroup] = {}
        for name, lat, lng, straight_m, *lot_row in rows:
            g = groups.setdefault(name, StationGroup(f"rail:{name}", name, [], Point(lat, lng), [], RAIL, False))
            if lot_row[0] is None:
                continue
            walk_m, walk_min = _walk(straight_m)
            if walk_m <= config.MATCH_WALK_LIMIT_M or has_station_name(lot_row[1], station_base(name)):
                g.lots.append(_lot(lot_row, walk_m, walk_min))
        return list(groups.values())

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

    def search_stations(self, text: str, limit: int = 5) -> list[tuple[str, str, Point]]:
        """역 이름 부분 검색 (F1 장소 검색). [(역 이름, 노선, 좌표)], 정확히 같은 이름 먼저 (서울역만 '역'까지 이름이다)."""
        base = text.strip()
        if base.endswith("역") and len(base) > 1:
            base = base[:-1]
        if not base:
            return []
        rows = self.conn.execute(
            """SELECT name, line, ST_Y(geom::geometry), ST_X(geom::geometry) FROM stations
               WHERE name LIKE %s
               ORDER BY (name IN (%s, %s)) DESC, length(name), name, station_id LIMIT %s""",
            (f"%{base}%", base, base + "역", limit),
        ).fetchall()
        return [(name, line, Point(lat, lng)) for name, line, lat, lng in rows]

    # ---------- 주차 상태 문구 (PRD 계산 로직 5) ----------
    def live_snapshot(self, seoul_code: str, now: datetime, arrive_at: datetime, dt: DayType) -> LiveSnapshot | None:
        """가장 최근 실시간 기록 + 지금부터 도착 시간대까지 같은 요일 유형에서 차는 속도.

        기록이 없거나 센서가 멈춘 곳(최근 며칠 값이 몇 가지뿐)이면 None → 승차 패턴으로 판단한다.
        """
        row = self.conn.execute(
            "SELECT available, capacity, observed_at FROM parking_live WHERE seoul_code = %s "
            "AND available IS NOT NULL AND capacity IS NOT NULL ORDER BY observed_at DESC LIMIT 1",
            (seoul_code,),
        ).fetchone()
        if not row:
            return None
        distinct, records = self.conn.execute(
            "SELECT count(DISTINCT available), count(*) FROM parking_live "
            "WHERE seoul_code = %s AND available IS NOT NULL AND observed_at > %s",
            (seoul_code, now - timedelta(days=config.PARKING_STUCK_DAYS)),
        ).fetchone()
        if sensor_stuck(distinct, records, max_distinct=config.PARKING_STUCK_MAX_DISTINCT,
                        min_records=config.PARKING_STUCK_MIN_RECORDS):
            return None
        hours = {(now + timedelta(hours=h)).hour
                 for h in range(int((arrive_at - now).total_seconds() // 3600) + 1)} | {arrive_at.hour}
        rows = self.conn.execute(
            "SELECT observed_at, available FROM parking_live WHERE seoul_code = %s AND available IS NOT NULL "
            "AND observed_at > %s AND extract(hour FROM observed_at) = ANY(%s)",
            (seoul_code, now - timedelta(days=config.PARKING_FILL_HISTORY_DAYS), list(hours)),
        ).fetchall()
        points = [(t, a) for t, a in rows if day_type(t.date()) == dt]
        rate = fill_rate(points, min_pairs=config.PARKING_FILL_MIN_PAIRS)
        return LiveSnapshot(row[0], row[1], row[2], rate)

    def station_riders(self, station_name: str, hour: int, dt: DayType) -> float | None:
        """첫차(4시)부터 hour시까지 그 역 누적 승차 인원 (dt 요일 유형의 하루). 자료가 없는 역이면 None.

        환승주차장은 아침에 차고 낮에 잘 비지 않아서, 그 시간 한 시간보다 그때까지 누적이 주차장 상태에 가깝다.
        월 평균 시간대별 승차에 역별 요일 유형 보정 계수를 곱한다 (batch.ridership). 계수가 없으면 1.
        """
        name = station_base(station_name)
        hours = list(range(4, hour + 1)) if hour >= 4 else [*range(4, 24), *range(0, hour + 1)]
        row = self.conn.execute(
            "SELECT count(*), sum(riders_per_day) FROM ridership_hourly WHERE station_name = %s AND hour = ANY(%s)",
            (name, hours),
        ).fetchone()
        if not row or not row[0]:
            return None
        f = self.conn.execute(
            "SELECT factor FROM ridership_day_factor WHERE station_name = %s AND day_type = %s", (name, dt.value),
        ).fetchone()
        return float(row[1]) * (float(f[0]) if f else 1.0)

    def lot_detail(self, lot_id: str) -> tuple[Lot, str | None] | None:
        """주차장 하나 (GET /parking/{id}). (Lot, 주소). 도보 거리는 역과 무관하므로 0."""
        row = self.conn.execute(
            f"SELECT {_LOT_COLS}, l.address FROM parking_lots l WHERE l.lot_id = %s", (lot_id,)
        ).fetchone()
        if not row:
            return None
        return _lot(row[:-1], 0.0, 0.0), row[-1]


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
