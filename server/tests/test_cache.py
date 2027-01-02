"""외부 API 응답 캐시 (adapters/cache.py): 같은 조회는 한 번만, 용도별 몫, 유가의 지난 값. DB는 흉내만 낸다."""

import threading
import time
from datetime import timedelta

import pytest

from adapters.cache import ResponseCache
from adapters.http import ExternalApiError, QuotaExceededError

TTL = timedelta(hours=1)


class FakeDb:
    """route_cache 테이블 흉내. fresh에 없는 키는 기간이 지난 것이다."""

    def __init__(self):
        self.rows, self.fresh = {}, set()

    def execute(self, sql, params):
        if sql.startswith("INSERT"):
            self.rows[params[0]] = params[2].obj
            self.fresh.add(params[0])
            return self
        key, stale = params
        self.found = (self.rows[key],) if key in self.rows and (stale or key in self.fresh) else None
        return FakeCursor(self.found)

    def commit(self):
        pass


class FakeCursor:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class FakeUsage:
    def __init__(self, **caps):
        self.caps, self.taken = caps, []

    def take(self, provider):
        if self.taken.count(provider) >= self.caps.get(provider, 99):
            raise QuotaExceededError(provider)
        self.taken.append(provider)


def fail():
    raise ExternalApiError("HTTP 500")


def test_second_lookup_uses_the_cache():
    cache = ResponseCache(FakeDb())
    assert cache.get_or_fetch("k", "p", TTL, lambda: {"n": 1}) == {"n": 1}
    assert cache.get_or_fetch("k", "p", TTL, fail) == {"n": 1}
    assert (cache.misses, cache.hits) == (1, 1)


def test_same_key_at_the_same_time_is_fetched_once():
    """기차역 세 곳이 동시에 '서울역 → 도착지'를 물어도 외부 호출은 한 번이다."""
    cache, calls, out = ResponseCache(FakeDb()), [], []

    def slow():
        calls.append(1)
        time.sleep(0.05)
        return {"n": 1}

    threads = [threading.Thread(target=lambda: out.append(cache.get_or_fetch("k", "p", TTL, slow))) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1 and out == [{"n": 1}] * 5


def test_different_keys_do_not_wait_for_each_other():
    cache, inside = ResponseCache(FakeDb()), threading.Barrier(2, timeout=2)

    def meet():
        inside.wait()  # 둘이 함께 들어와 있어야 지나간다
        return {}

    threads = [threading.Thread(target=cache.get_or_fetch, args=(k, "p", TTL, meet)) for k in "ab"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert cache.misses == 2


def test_share_is_part_of_the_provider_quota():
    usage = FakeUsage(tmap_transit=3, tmap_express=1)
    cache = ResponseCache(FakeDb(), usage=usage)
    cache.get_or_fetch("a", "tmap_transit", TTL, dict, share="tmap_express")
    assert usage.taken == ["tmap_express", "tmap_transit"]  # 전체 한도에서도 한 건을 쓴다
    with pytest.raises(QuotaExceededError):  # 고속버스 몫을 다 써도
        cache.get_or_fetch("b", "tmap_transit", TTL, dict, share="tmap_express")
    cache.get_or_fetch("c", "tmap_transit", TTL, dict)  # 다른 용도의 조회는 남아 있다
    assert usage.taken.count("tmap_transit") == 2


def test_old_value_only_when_allowed():
    db = FakeDb()
    cache = ResponseCache(db)
    cache.get_or_fetch("fuel", "opinet", TTL, lambda: {"price": 1800})
    db.fresh.clear()  # 기간이 지났다
    assert cache.get_or_fetch("fuel", "opinet", TTL, fail, stale_ok=True) == {"price": 1800}
    with pytest.raises(ExternalApiError):
        cache.get_or_fetch("fuel", "opinet", TTL, fail)
    with pytest.raises(ExternalApiError):
        cache.get_or_fetch("other", "opinet", TTL, fail, stale_ok=True)
    assert cache.get_or_fetch("fuel", "opinet", TTL, lambda: {"price": 1900}, stale_ok=True) == {"price": 1900}


def test_works_without_a_database():
    cache = ResponseCache(None, enabled=False)
    assert cache.get_or_fetch("k", "p", TTL, lambda: {"n": 1}, stale_ok=True) == {"n": 1}
    with pytest.raises(ExternalApiError):
        cache.get_or_fetch("k", "p", TTL, fail, stale_ok=True)
