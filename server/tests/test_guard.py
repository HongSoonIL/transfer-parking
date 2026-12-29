"""API 보호: 앱 토큰, 접속 주소별 호출 제한, 외부 API 하루 상한. 실제 DB·외부 API를 쓰지 않는다."""

import pytest

import config
from adapters.cache import ResponseCache
from adapters.http import ExternalApiError, QuotaExceededError
from adapters.usage import DailyUsage
from api.guard import LIMITER, RateLimiter, client_key
from api.main import app, get_backend
from engine.models import Point
from service.gateway import LiveGateway

from .test_api import BODY, client  # noqa: F401  (fixture)

A, B = Point(37.8, 126.8), Point(37.5, 127.0)
ROUTES = [("GET", "/places?q=명동"), ("POST", "/plans"), ("POST", "/plans/x/replan"), ("GET", "/parking/x")]


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(config, "APP_TOKEN", "")
    LIMITER.clear()
    yield
    LIMITER.clear()


# ---------- 토큰 ----------
@pytest.mark.parametrize("method,path", ROUTES)
@pytest.mark.parametrize("headers", [{}, {"X-App-Token": "wrong"}, {"X-App-Token": "비밀".encode()}])
def test_token_required(client, monkeypatch, method, path, headers):  # noqa: F811
    monkeypatch.setattr(config, "APP_TOKEN", "right")

    def no_backend():
        raise AssertionError("토큰이 틀리면 DB를 열지 않아야 한다")

    app.dependency_overrides[get_backend] = no_backend
    assert client.request(method, path, headers=headers).status_code == 401


def test_right_token_passes_and_health_is_open(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "APP_TOKEN", "right")
    assert client.get("/health").status_code == 200
    assert client.get("/places", params={"q": "명동"}, headers={"X-App-Token": "right"}).status_code == 200
    assert client.post("/plans", json=BODY, headers={"X-App-Token": "right"}).status_code == 200


def test_every_route_is_guarded():
    from fastapi.routing import APIRoute

    open_routes = {r.path for r in app.routes if isinstance(r, APIRoute) and not r.dependencies}
    assert open_routes == {"/health"}


# ---------- 호출 제한 ----------
def test_rate_limit_returns_429(client, monkeypatch):  # noqa: F811
    monkeypatch.setitem(config.RATE_LIMITS, "places", [(2, 60)])
    codes = [client.get("/places", params={"q": "명동"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    res = client.get("/places", params={"q": "명동"})
    assert 0 < int(res.headers["retry-after"]) <= 60 and "너무 많아요" in res.json()["detail"]
    assert client.get("/parking/none").status_code == 404  # 다른 종류는 따로 센다


def test_limiter_windows():
    now = [0.0]
    lim = RateLimiter(clock=lambda: now[0])
    rules = [(2, 10), (3, 100)]
    assert lim.hit("a", "k", rules) is None
    now[0] = 4
    assert lim.hit("a", "k", rules) is None
    assert lim.hit("a", "k", rules) == 6  # 첫 호출이 10초 창에서 빠질 때
    assert lim.hit("b", "k", rules) is None  # 다른 사용자
    now[0] = 10
    assert lim.hit("a", "k", rules) is None
    now[0] = 50
    assert lim.hit("a", "k", rules) == 50  # 긴 창의 3번을 다 썼다
    now[0] = 100
    assert lim.hit("a", "k", rules) is None


def test_limiter_memory_is_bounded():
    lim = RateLimiter(max_keys=3)
    for i in range(10):
        lim.hit(str(i), "k", [(1, 60)])
    assert len(lim._calls) == 3


def test_client_key():
    assert client_key("1.2.3.4") == client_key("::ffff:1.2.3.4") == "1.2.3.4"
    assert client_key("2001:db8:1:2::1") == client_key("2001:db8:1:2:ffff::9") != client_key("2001:db8:1:3::1")
    assert client_key(None) == "unknown"


# ---------- 외부 API 하루 상한 ----------
class FakeConn:
    """api_usage의 '상한 아래면 1 늘리고 돌려준다'만 흉내 낸다."""

    def __init__(self):
        self.calls: dict[str, int] = {}

    def execute(self, sql, params):
        provider, cap = params
        n = self.calls.get(provider, 0)
        self.row = None
        if n < cap:
            self.calls[provider] = n + 1
            self.row = (n + 1,)
        return self

    def fetchone(self):
        return self.row

    def commit(self):
        pass


def gateway(caps):
    return LiveGateway(ResponseCache(None, enabled=False, usage=DailyUsage(FakeConn(), caps)))


def test_daily_cap_blocks_before_calling():
    usage = DailyUsage(FakeConn(), {"kakao_drive": 2, "off": 0})
    cache = ResponseCache(None, enabled=False, usage=usage)
    called = []
    for _ in range(2):
        cache.get_or_fetch("k", "kakao_drive", None, lambda: called.append(1) or {})
    with pytest.raises(QuotaExceededError):
        cache.get_or_fetch("k", "kakao_drive", None, lambda: called.append(1) or {})
    assert len(called) == 2 and cache.misses == 2
    with pytest.raises(QuotaExceededError):
        usage.take("off")
    usage.take("opinet")  # 상한이 없는 제공처


def test_transit_cap_is_reported_as_quota():
    with pytest.raises(QuotaExceededError, match="카카오·TMAP"):
        gateway({"kakao_transit": 0, "tmap_transit": 0}).transit(A, B, None)


def test_drive_cap_is_not_reported_as_transit_quota():
    with pytest.raises(ExternalApiError, match="자동차 경로") as e:
        gateway({"kakao_drive": 0}).drive(A, B, None)
    assert not isinstance(e.value, QuotaExceededError)
