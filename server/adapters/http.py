"""외부 API 공통 호출. 오류 메시지에 인증키가 섞이지 않게 URL을 가린다."""

import time

import httpx


class ExternalApiError(RuntimeError):
    pass


class NoRouteError(ExternalApiError):
    """경로 없음 (출발·도착이 너무 가깝거나 대중교통이 닿지 않음)."""


class QuotaExceededError(ExternalApiError):
    """일일 호출 한도 초과. 실패한 호출도 한도를 쓸 수 있어 그날은 더 부르지 않는다."""


def get_json(url: str, *, params: dict | None = None, headers: dict | None = None, secret: str = "",
             retries: int = 3, timeout: float = 60.0) -> dict:
    return _request("GET", url, params=params, headers=headers, secret=secret, retries=retries,
                    timeout=timeout)


def post_json(url: str, *, body: dict, headers: dict | None = None, secret: str = "",
              retries: int = 1, timeout: float = 60.0) -> dict:
    """POST JSON. 호출마다 요금·한도가 드는 API가 많아 기본은 다시 시도하지 않는다."""
    return _request("POST", url, json=body, headers=headers, secret=secret, retries=retries,
                    timeout=timeout)


def get_bytes(url: str, *, retries: int = 3, timeout: float = 60.0) -> bytes:
    """파일 내려받기 (공개 자료)."""
    return _request("GET", url, secret="", retries=retries, timeout=timeout, raw=True)


def _request(method: str, url: str, *, secret: str, retries: int, timeout: float, raw: bool = False, **kw):
    last: Exception | None = None
    for attempt in range(retries):
        try:
            resp = httpx.request(method, url, timeout=timeout, **kw)
            if resp.status_code >= 500:
                raise ExternalApiError(f"HTTP {resp.status_code}")
            if resp.status_code >= 400:
                body = resp.text[:300]
                raise ExternalApiError(f"HTTP {resp.status_code}: {_mask(body, secret)}")
            return resp.content if raw else resp.json()
        except ExternalApiError as e:
            if "HTTP 4" in str(e):
                raise
            last = e
        except (httpx.HTTPError, ValueError) as e:
            last = ExternalApiError(_mask(f"{type(e).__name__}: {e}", secret))
        if attempt + 1 < retries:
            time.sleep(2 * (attempt + 1))
    if retries == 1:
        raise last  # type: ignore[misc]
    raise ExternalApiError(f"{retries}번 시도 후 실패: {last}")


def _mask(text: str, secret: str) -> str:
    return text.replace(secret, "<KEY>") if secret else text
