"""공개 주소로 열 때의 API 보호: 앱 토큰 + 접속 주소별 호출 제한.

- 토큰(X-App-Token)은 앱 안에 들어가 꺼내 볼 수 있으므로 무심코 들어온 접근만 막는다.
  한도를 지키는 것은 호출 제한(여기)과 외부 API 하루 상한(adapters/usage.py)이다.
- .env에 APP_TOKEN이 없으면 토큰을 검사하지 않는다 (PC 개발용). 공개 서버에는 반드시 넣는다.
- 호출 기록은 메모리에 둔다 (서버 프로세스 하나 기준, 다시 켜면 초기화).
"""

import ipaddress
import math
import secrets
import threading
import time
from collections import deque
from typing import Callable

from fastapi import HTTPException, Request

import config


class RateLimiter:
    """(접속 주소, 종류)마다 최근 window초 동안의 호출 수를 센다. 거절한 호출은 세지 않는다."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic, max_keys: int = 10_000):
        self.clock = clock
        self.max_keys = max_keys
        self._calls: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, client: str, kind: str, rules: list[tuple[int, int]]) -> int | None:
        """rules: [(횟수, 초)]. 허용하면 None, 넘으면 다시 시도할 수 있을 때까지의 초."""
        now = self.clock()
        longest = max(window for _, window in rules)
        with self._lock:
            key = (client, kind)
            calls = self._calls.pop(key, None) or deque()
            self._calls[key] = calls  # 최근에 쓴 순서로 둔다
            while len(self._calls) > self.max_keys:
                del self._calls[next(iter(self._calls))]
            while calls and calls[0] <= now - longest:
                calls.popleft()
            wait = 0.0
            for limit, window in rules:
                recent = [t for t in calls if t > now - window]
                if len(recent) >= limit:
                    wait = max(wait, recent[-limit] + window - now)
            if wait > 0:
                return math.ceil(wait)
            calls.append(now)
            return None

    def clear(self) -> None:
        with self._lock:
            self._calls.clear()


LIMITER = RateLimiter()


def client_key(host: str | None) -> str:
    """IPv6는 한 사용자가 /64를 통째로 받으므로 /64로 묶는다."""
    try:
        ip = ipaddress.ip_address(host or "")
    except ValueError:
        return host or "unknown"
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


def check_token(request: Request) -> None:
    if not config.APP_TOKEN:
        return
    given = request.headers.get("x-app-token", "")
    if not secrets.compare_digest(given.encode(), config.APP_TOKEN.encode()):
        raise HTTPException(401, "이 앱에서는 서버를 쓸 수 없어요. 앱을 최신 버전으로 바꿔 주세요.")


def guard(kind: str) -> Callable[[Request], None]:
    """라우트 의존성. DB를 열기 전에 토큰 → 호출 제한 순서로 확인한다."""

    def check(request: Request) -> None:
        check_token(request)
        # 프록시(Caddy) 뒤에서는 uvicorn --proxy-headers가 실제 접속 주소로 바꿔 준다
        wait = LIMITER.hit(client_key(request.client.host if request.client else None), kind,
                           config.RATE_LIMITS[kind])
        if wait is not None:
            after = f"{wait}초" if wait < 60 else f"{math.ceil(wait / 60)}분" if wait < 3600 \
                else f"{math.ceil(wait / 3600)}시간"
            raise HTTPException(429, f"요청이 너무 많아요. {after} 뒤에 다시 시도해 주세요.",
                                headers={"Retry-After": str(wait)})

    return check
