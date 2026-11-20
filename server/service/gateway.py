"""외부 경로·유가 데이터와 지하철 시각표 접근. 플래너는 이 인터페이스만 보고, 테스트에서는 가짜 구현을 넣는다."""

from datetime import datetime, timedelta
from typing import Protocol

import config
from adapters import kakao, opinet, tmap
from adapters.cache import ResponseCache, grid
from engine.models import DriveLeg, Point, Timetable, TransitPath


class Gateway(Protocol):
    def drive(self, origin: Point, dest: Point, depart_at: datetime | None) -> DriveLeg: ...
    def transit(self, start: Point, end: Point, search_at: datetime | None, *,
                subway_only: bool = False) -> list[TransitPath]: ...
    def timetable(self, key: tuple, hint_min: float | None = None) -> Timetable | None: ...
    def fuel_price(self, address: str | None, fuel: str) -> tuple[float, str]: ...


class TimetableSource(Protocol):
    def timetable(self, key: tuple, hint_min: float | None = None) -> Timetable | None: ...


class NoTimetables:
    """시각표 데이터가 아직 없을 때. 첫 열차 대기·환승은 배차 간격 초기값, 막차는 계산하지 않는다."""

    def timetable(self, key: tuple, hint_min: float | None = None) -> Timetable | None:
        return None


def search_slot(t: datetime | None) -> datetime | None:
    """검색 시각을 config.TRANSIT_SEARCH_SLOT_MIN 단위로 내린다 (같은 시간대는 캐시를 함께 쓴다)."""
    if t is None:
        return None
    step = config.TRANSIT_SEARCH_SLOT_MIN
    minutes = (t.hour * 60 + t.minute) // step * step
    return t.replace(hour=minutes // 60, minute=minutes % 60, second=0, microsecond=0)


class LiveGateway:
    """실제 외부 API + DB 캐시 + DB 시각표."""

    def __init__(self, cache: ResponseCache, timetables: TimetableSource | None = None):
        self.cache = cache
        self.timetables = timetables or NoTimetables()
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

    def transit(self, start: Point, end: Point, search_at: datetime | None, *,
                subway_only: bool = False) -> list[TransitPath]:
        at = search_slot(search_at)
        slot = at.strftime("%Y%m%d%H%M") if at else "now"
        key = f"tmap_transit:{grid(start, self.g)}:{grid(end, self.g)}:{slot}"
        raw = self.cache.get_or_fetch(key, "tmap_transit", timedelta(hours=config.CACHE_TTL_TRANSIT_H),
                                      lambda: tmap.fetch_routes(start, end, at))
        return tmap.parse_routes(raw, subway_only=subway_only)

    def timetable(self, key: tuple, hint_min: float | None = None) -> Timetable | None:
        return self.timetables.timetable(key, hint_min)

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
