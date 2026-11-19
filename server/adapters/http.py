"""외부 API 공통 호출. 오류 메시지에 인증키가 섞이지 않게 URL을 가린다."""

import time

import httpx


class ExternalApiError(RuntimeError):
    pass


def get_json(url: str, *, params: dict | None = None, headers: dict | None = None, secret: str = "",
             retries: int = 3, timeout: float = 60.0) -> dict:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            resp = httpx.get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code >= 500:
                raise ExternalApiError(f"HTTP {resp.status_code}")
            if resp.status_code >= 400:
                body = resp.text[:300]
                raise ExternalApiError(f"HTTP {resp.status_code}: {_mask(body, secret)}")
            return resp.json()
        except ExternalApiError as e:
            if "HTTP 4" in str(e):
                raise
            last = e
        except (httpx.HTTPError, ValueError) as e:
            last = ExternalApiError(_mask(f"{type(e).__name__}: {e}", secret))
        time.sleep(2 * (attempt + 1))
    raise ExternalApiError(f"{retries}번 시도 후 실패: {last}")


def _mask(text: str, secret: str) -> str:
    return text.replace(secret, "<KEY>") if secret else text
