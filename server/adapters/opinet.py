"""한국석유공사 오피넷 평균 유가.

- avgSidoPrice: 시도별 평균 (SIDOCD '00'은 전국)
- avgSigunPrice: 한 시도의 시군구별 평균 (SIGUNNM 예: '경기 파주시')
"""

from config import env

from .http import ExternalApiError, get_json

BASE = "http://www.opinet.co.kr/api"
TIMEOUT_S = 5.0  # 유가는 대신 쓸 값이 있어 오래 기다리지 않는다 (service/planner._fuel_price)

# 차량 설정의 유종 → 오피넷 제품 코드
PRODUCT_CODES = {"gasoline": "B027", "diesel": "D047", "lpg": "K015"}


def fetch_sido(product: str) -> dict:
    key = env("OPINET_API_KEY")
    return get_json(f"{BASE}/avgSidoPrice.do", secret=key, retries=1, timeout=TIMEOUT_S,
                    params={"out": "json", "code": key, "prodcd": product})


def fetch_sigun(sido_code: str, product: str) -> dict:
    key = env("OPINET_API_KEY")
    return get_json(f"{BASE}/avgSigunPrice.do", secret=key, retries=1, timeout=TIMEOUT_S,
                    params={"out": "json", "code": key, "sido": sido_code, "prodcd": product})


def parse_prices(raw: dict, code_key: str, name_key: str) -> list[tuple[str, str, float]]:
    """[(코드, 이름, 리터당 가격)]"""
    oil = (raw.get("RESULT") or {}).get("OIL")
    if oil is None:
        raise ExternalApiError(f"오피넷 응답 형식이 다름: {str(raw)[:200]}")
    return [(o[code_key], o[name_key].strip(), float(o["PRICE"])) for o in oil if o.get("PRICE")]


# 주소 첫 단어 → 오피넷 시도 이름에 들어 있는 짧은 이름 (예: 2026 통합 후 '전남광주')
_SIDO_SHORT = {
    "서울": "서울", "경기": "경기", "인천": "인천", "강원": "강원", "충북": "충북", "충청북": "충북",
    "충남": "충남", "충청남": "충남", "전북": "전북", "전라북": "전북", "전남": "전남", "전라남": "전남",
    "광주": "광주", "경북": "경북", "경상북": "경북", "경남": "경남", "경상남": "경남", "부산": "부산",
    "대구": "대구", "대전": "대전", "울산": "울산", "세종": "세종", "제주": "제주",
}


def _sido_short(address: str | None) -> str | None:
    if not address:
        return None
    first = address.split()[0]
    for prefix in sorted(_SIDO_SHORT, key=len, reverse=True):
        if first.startswith(prefix):
            return _SIDO_SHORT[prefix]
    return None


def match_sido(address: str | None, sido: list[tuple[str, str, float]]) -> str | None:
    """주소의 시도에 해당하는 오피넷 시도 코드."""
    short = _sido_short(address)
    if not short:
        return None
    return next((code for code, name, _ in sido if code != "00" and short in name), None)


def pick_price(address: str | None, sido: list[tuple[str, str, float]],
               sigun: list[tuple[str, str, float]]) -> tuple[float, str]:
    """시군구 평균 → 시도 평균 → 전국 평균 순으로 고른다. (가격, 지역 이름)"""
    words = (address or "").split()
    if len(words) >= 2:
        city = words[1]
        for _, name, price in sigun:
            # '경기 고양시'처럼 시도 + 시군. 주소가 '고양시 일산서구'여도 '고양시'로 맞춘다
            if name.split()[-1] == city:
                return price, name
    code = match_sido(address, sido)
    for c, name, price in sido:
        if c == code:
            return price, f"{name} 평균"
    for c, name, price in sido:
        if c == "00":
            return price, "전국 평균"
    raise ExternalApiError("오피넷 응답에 전국 평균이 없음")
