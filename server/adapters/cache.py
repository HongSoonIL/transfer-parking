"""외부 API 응답 캐시 (DB route_cache 테이블).

PRD: 운전은 '출발지 격자 × 역 × 시간대', 대중교통은 '역 × 도착지 격자 × 시간대' 단위로 캐시한다.
좌표는 격자로 반올림해 키를 만들고, 오류 응답은 저장하지 않는다.
각 서비스 약관의 결과 저장 허용 여부는 아직 확인 전이라 보관 기간을 짧게 둔다 (config.CACHE_TTL_*).
"""

from datetime import timedelta
from typing import Callable

from psycopg.types.json import Jsonb

from engine.models import Point

from .usage import DailyUsage


def grid(p: Point, step: float) -> str:
    """좌표를 step(도) 격자로 반올림한 키 조각."""
    return f"{round(p.lat / step) * step:.4f},{round(p.lng / step) * step:.4f}"


class ResponseCache:
    def __init__(self, conn, *, enabled: bool = True, usage: DailyUsage | None = None):
        self.conn = conn
        self.usage = usage  # 외부 API 하루 상한 (없으면 세지 않는다)
        self.enabled = enabled
        self.hits = 0
        self.misses = 0

    def get_or_fetch(self, key: str, provider: str, ttl: timedelta, fetch: Callable[[], dict]) -> dict:
        if self.enabled:
            row = self.conn.execute(
                "SELECT response FROM route_cache WHERE cache_key = %s AND expires_at > now()", (key,)
            ).fetchone()
            if row:
                self.hits += 1
                return row[0]
        if self.usage is not None:
            self.usage.take(provider)  # 상한이면 부르지 않고 QuotaExceededError
        self.misses += 1
        data = fetch()
        if self.enabled:
            self.conn.execute(
                "INSERT INTO route_cache (cache_key, provider, response, expires_at) "
                "VALUES (%s, %s, %s, now() + %s) ON CONFLICT (cache_key) DO UPDATE SET "
                "response = EXCLUDED.response, fetched_at = now(), expires_at = EXCLUDED.expires_at",
                (key, provider, Jsonb(data), ttl),
            )
            self.conn.commit()
        return data
