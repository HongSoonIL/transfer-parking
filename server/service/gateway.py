"""외부 경로·유가 데이터 접근. 플래너는 이 인터페이스만 보고, 테스트에서는 가짜 구현을 넣는다."""

from datetime import datetime, timedelta
from typing import Protocol

import config
from adapters import kakao, odsay, opinet
from adapters.cache import ResponseCache, grid
from engine.models import DriveLeg, Point, Timetable, TransitPath


class Gateway(Protocol):
    def drive(self, origin: Point, dest: Point, depart_at: datetime | None) -> DriveLeg: ...
    def transit(self, start: Point, end: Point, *, subway_only: bool = False) -> list[TransitPath]: ...
    def timetable(self, station_id: int, way_code: int) -> Timetable: ...
    def fuel_price(self, address: str | None, fuel: str) -> tuple[float, str]: ...


class LiveGateway:
    """실제 외부 API + DB 캐시."""

    def __init__(self, cache: ResponseCache):
        self.cache = cache
        self.g = config.CACHE_GRID_DEG

    def drive(self, origin: Point, dest: Point, depart_at: datetime | None) -> DriveLeg:
        if depart_at is None:
            slot, ttl = "now", timedelta(minutes=config.CACHE_TTL_DRIVE_NOW_MIN)
        else:
            q = depart_at.replace(minute=depart_at.minute // 15 * 15, second=0, microsecond=0)
            slot, ttl = q.strftime("%Y%m%d%H%M"), timedelta(hours=config.CACHE_TTL_DRIVE_FUTURE_H)
        key = f"kakao_drive:{grid(origin, self.g)}:{grid(dest, self.g)}:{slot}"
        raw = self.cache.get_or_fetch(key, "kakao_drive", ttl,
                                      lambda: kakao.fetch_drive(origin, dest, depart_at))
        return kakao.parse_drive(raw)

    def transit(self, start: Point, end: Point, *, subway_only: bool = False) -> list[TransitPath]:
        key = f"odsay_path:{grid(start, self.g)}:{grid(end, self.g)}:{int(subway_only)}"
        raw = self.cache.get_or_fetch(key, "odsay_path", timedelta(hours=config.CACHE_TTL_TRANSIT_H),
                                      lambda: odsay.fetch_paths(start, end, subway_only=subway_only))
        return odsay.parse_paths(raw)

    def timetable(self, station_id: int, way_code: int) -> Timetable:
        key = f"odsay_timetable:{station_id}:{way_code}"
        raw = self.cache.get_or_fetch(key, "odsay_timetable", timedelta(days=config.CACHE_TTL_TIMETABLE_D),
                                      lambda: odsay.fetch_timetable(station_id, way_code))
        return odsay.parse_timetable(raw, way_code)

    def fuel_price(self, address: str | None, fuel: str) -> tuple[float, str]:
        product = opinet.PRODUCT_CODES[fuel]
        ttl = timedelta(hours=config.CACHE_TTL_FUEL_H)
        sido_raw = self.cache.get_or_fetch(f"opinet:sido:{product}", "opinet", ttl,
                                           lambda: opinet.fetch_sido(product))
        sido = opinet.parse_prices(sido_raw, "SIDOCD", "SIDONM")
        code = opinet.match_sido(address, sido)
        sigun = []
        if code:
            sigun_raw = self.cache.get_or_fetch(f"opinet:sigun:{code}:{product}", "opinet", ttl,
                                                lambda: opinet.fetch_sigun(code, product))
            sigun = opinet.parse_prices(sigun_raw, "SIGUNCD", "SIGUNNM")
        return opinet.pick_price(address, sido, sigun)
