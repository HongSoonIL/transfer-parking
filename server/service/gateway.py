"""외부 경로·유가 데이터와 지하철 시각표 접근. 플래너는 이 인터페이스만 보고, 테스트에서는 가짜 구현을 넣는다.

대중교통 경로는 카카오 대중교통이 기본, TMAP이 보조다 (TMAP은 무료 하루 10건이라 검색 1번이면 한도에 닿는다).
TMAP을 부르는 경우:
- 카카오가 한도 초과·장애로 실패했을 때 (카카오가 '경로 없음'이면 TMAP도 대개 없어 부르지 않는다)
- 막차 계산에 쓸 지하철만 쓰는 경로를 카카오가 주지 않았을 때 (TMAP은 검색 시각을 받아 다른 경로를 줄 수 있다)
- 고속버스를 찾을 때 (카카오는 고속버스를 주지 않는다). 하루 10건 중 정해 둔 몫(tmap_express)만 쓴다
기차는 두 곳 다 쓸 만하게 주지 않아 코레일 시각표(DB, engine/rail.py)로 계산한다.
"""

import logging
from datetime import datetime, timedelta
from typing import Protocol

import config
from adapters import kakao, kakao_transit, opinet, tmap
from adapters.cache import ResponseCache, grid
from adapters.http import ExternalApiError, NoRouteError, QuotaExceededError
from engine.models import DayType, DriveLeg, Point, Timetable, TransitPath

log = logging.getLogger(__name__)
QUOTA_MESSAGE = "오늘 대중교통 조회 한도(카카오·TMAP)를 다 썼어요"


class Gateway(Protocol):
    def drive(self, origin: Point, dest: Point, depart_at: datetime | None) -> DriveLeg: ...
    def transit(self, start: Point, end: Point, search_at: datetime | None, *,
                subway_only: bool = False, day: DayType | None = None) -> list[TransitPath]: ...
    def express_bus(self, start: Point, end: Point, search_at: datetime | None) -> list[TransitPath]: ...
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
        try:
            raw = self.cache.get_or_fetch(key, "kakao_drive", ttl,
                                          lambda: kakao.fetch_drive(origin, dest, depart_at))
        except QuotaExceededError as e:  # 플래너는 QuotaExceededError를 대중교통 한도로 안내한다
            raise ExternalApiError(str(e)) from e
        return kakao.parse_drive(raw)

    def transit(self, start: Point, end: Point, search_at: datetime | None, *,
                subway_only: bool = False, day: DayType | None = None) -> list[TransitPath]:
        """search_at: 출발지를 떠나는 시각 (None이면 지금). day: 요일 구분 (공휴일 반영용, 없으면 날짜로)."""
        try:
            paths = self._kakao(start, end, search_at, day)
        except NoRouteError:
            raise
        except ExternalApiError as e:  # 한도 초과·장애
            log.warning("카카오 대중교통 실패, TMAP으로 조회: %s", e)
            try:
                return self._tmap(start, end, search_at, subway_only)
            except QuotaExceededError:
                if isinstance(e, QuotaExceededError):
                    raise QuotaExceededError(QUOTA_MESSAGE) from e
                raise e from None  # 카카오 장애가 원인이면 그 오류를 알린다
        if not subway_only:
            return paths
        only = [p for p in paths if p.subway_only]
        if only:
            return only
        try:
            return self._tmap(start, end, search_at, True)
        except QuotaExceededError as e:
            # 본 결과는 멀쩡하므로 한도 안내 대신 '지하철 경로 없음'으로 다룬다
            raise NoRouteError("지하철만 쓰는 경로 없음 (카카오, TMAP은 오늘 한도 초과)") from e

    def _kakao(self, start: Point, end: Point, search_at: datetime | None,
               day: DayType | None) -> list[TransitPath]:
        # 카카오는 검색 시각을 받지 않으므로 캐시 키에 시각을 넣지 않고, 시각은 파싱 때 반영한다
        key = f"kakao_transit:{grid(start, self.g)}:{grid(end, self.g)}"
        raw = self.cache.get_or_fetch(key, "kakao_transit", timedelta(hours=config.CACHE_TTL_KAKAO_TRANSIT_H),
                                      lambda: kakao_transit.fetch_routes(start, end))
        return kakao_transit.parse_routes(raw, start, end, search_at, day)

    def _tmap(self, start: Point, end: Point, search_at: datetime | None, subway_only: bool,
              share: str | None = None) -> list[TransitPath]:
        if not tmap.has_key():  # 한도를 세기 전에 멈추고, 한도를 다 썼을 때와 똑같이 다룬다
            raise QuotaExceededError("TMAP_APP_KEY가 없어 TMAP으로 찾지 않음")
        at = search_slot(search_at)
        slot = at.strftime("%Y%m%d%H%M") if at else "now"
        key = f"tmap_transit:{grid(start, self.g)}:{grid(end, self.g)}:{slot}"
        raw = self.cache.get_or_fetch(key, "tmap_transit", timedelta(hours=config.CACHE_TTL_TRANSIT_H),
                                      lambda: tmap.fetch_routes(start, end, at), share=share)
        return tmap.parse_routes(raw, subway_only=subway_only, at=search_at)

    def express_bus(self, start: Point, end: Point, search_at: datetime | None) -> list[TransitPath]:
        """고속버스를 타는 경로 (TMAP). 고속버스는 구간 요금(step.fare)이 따로 오는 것으로 알아본다."""
        if not tmap.has_key():
            return []
        paths = self._tmap(start, end, search_at, False, share="tmap_express")
        return [p for p in paths if any(s.kind == "bus" and s.fare is not None for s in p.steps)]

    def timetable(self, key: tuple, hint_min: float | None = None) -> Timetable | None:
        return self.timetables.timetable(key, hint_min)

    def fuel_price(self, address: str | None, fuel: str) -> tuple[float, str]:
        product = opinet.PRODUCT_CODES[fuel]
        ttl = timedelta(hours=config.CACHE_TTL_FUEL_H)
        sido_raw = self.cache.get_or_fetch(f"opinet:sido:{product}", "opinet", ttl,
                                           lambda: opinet.fetch_sido(product), stale_ok=True)
        sido = opinet.parse_prices(sido_raw, "SIDOCD", "SIDONM")
        code = opinet.match_sido(address, sido)
        sigun = []
        if code:
            sigun_raw = self.cache.get_or_fetch(f"opinet:sigun:{code}:{product}", "opinet", ttl,
                                                lambda: opinet.fetch_sigun(code, product), stale_ok=True)
            sigun = opinet.parse_prices(sigun_raw, "SIGUNCD", "SIGUNNM")
        return opinet.pick_price(address, sido, sigun)
