"""외부 API 응답 캐시 (DB route_cache 테이블).

PRD: 운전은 '출발지 격자 × 역 × 시간대', 대중교통은 '역 × 도착지 격자 × 시간대' 단위로 캐시한다.
좌표는 격자로 반올림해 키를 만들고, 오류 응답은 저장하지 않는다.
각 서비스 약관의 결과 저장 허용 여부는 아직 확인 전이라 보관 기간을 짧게 둔다 (config.CACHE_TTL_*).
"""

from collections import defaultdict
from datetime import timedelta
from threading import Lock
from typing import Callable

from psycopg.types.json import Jsonb

from engine.models import Point

from .http import ExternalApiError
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
        # 플래너가 여러 구간을 동시에 조회한다. 같은 키는 한 번만 부르고 나머지는 기다렸다가 캐시를 쓴다
        self._locks: defaultdict[str, Lock] = defaultdict(Lock)

    def get_or_fetch(self, key: str, provider: str, ttl: timedelta, fetch: Callable[[], dict], *,
                     share: str | None = None, stale_ok: bool = False) -> dict:
        """share: 같은 제공처의 한도 안에서 이 용도에만 정해 둔 몫 (예: TMAP 10건 중 고속버스 6건).

        stale_ok: 조회에 실패하면 기간이 지난 응답이라도 쓴다 (천천히 바뀌고 보관 기간 제한이 없는 유가만)."""
        with self._locks[key]:
            try:
                return self._get_or_fetch(key, provider, ttl, fetch, share)
            except ExternalApiError:
                old = self._stored(key, stale=True) if stale_ok else None
                if old is None:
                    raise
                return old

    def _stored(self, key: str, *, stale: bool = False) -> dict | None:
        """저장해 둔 응답. stale이면 기간이 지난 것도."""
        if not self.enabled:
            return None
        row = self.conn.execute(
            "SELECT response FROM route_cache WHERE cache_key = %s AND (%s OR expires_at > now())", (key, stale)
        ).fetchone()
        return row[0] if row else None

    def _get_or_fetch(self, key: str, provider: str, ttl: timedelta, fetch: Callable[[], dict],
                      share: str | None) -> dict:
        found = self._stored(key)
        if found is not None:
            self.hits += 1
            return found
        if self.usage is not None:
            if share is not None:
                self.usage.take(share)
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
