"""국토교통부(TAGO) 지하철정보 (공공데이터포털, 무료).

- GetKwrdFndSubwaySttnList: 역 이름으로 역 목록 (역 ID, 역 이름, 노선 이름). 전국 역이 섞여 나온다.
- GetSubwaySttnAcctoSchdulList: 역·요일(01 평일, 02 토, 03 일)·상하행(U, D)별 시각표.
  depTime·arrTime은 'HHMMSS'이고 그 역이 출발역인 열차는 arrTime이 '0'이다. 열차 번호는 없다.
- 코레일 구간은 토요일(02) 시각표가 비어 있고 일요일(03)만 있다 (휴일 시각표를 같이 쓰는 것으로 보인다).

.env의 DATA_GO_KR_SERVICE_KEY가 Encoding 키(%가 섞인 값)여도 되도록 한 번 디코딩해서 보낸다.
"""

from dataclasses import dataclass
from urllib.parse import unquote

from config import env

from .http import ExternalApiError, get_json

BASE = "https://apis.data.go.kr/1613000/SubwayInfo"
DAY_CODES = {"weekday": "01", "saturday": "02", "holiday": "03"}
UP_DOWN = ("U", "D")

# 수도권 역 ID 접두어. 이 밖의 접두어(부산 MTRBS, 대구 MTRDG, 대전 MTRDJ 등)는 버린다.
CAPITAL_PREFIXES = ("MTRS1", "MTRS9", "MTRKR", "MTRGX", "MTRAR", "MTRDX", "MTRIC", "MTRSW", "MTRNU",
                    "MTRUI", "MTRSL", "MTREV", "MTRGM", "MTRUL",
                    "MTRGU",  # 8호선 별내선 연장 (구리·동구릉·장자호수공원)
                    "MTRSR")  # GTX-A 남쪽 구간 (동탄 등)
# MTRIA(인천공항 자기부상)는 운행을 멈춰 넣지 않는다.


@dataclass(frozen=True)
class TagoStation:
    tago_id: str
    name: str
    line: str  # TAGO 노선 이름 원문 (예: '경의중앙', '4호선')

    @property
    def is_capital(self) -> bool:
        return self.tago_id.startswith(CAPITAL_PREFIXES)


@dataclass(frozen=True)
class TagoTrain:
    dep: str  # 'HHMMSS' 또는 '0'
    arr: str
    terminal: str


def _key() -> str:
    return unquote(env("DATA_GO_KR_SERVICE_KEY"))


def _get(op: str, **params) -> dict:
    key = _key()
    raw = get_json(f"{BASE}/{op}", secret=key,
                   params={"serviceKey": key, "_type": "json", "pageNo": 1, **params})
    header = (raw.get("response") or {}).get("header") or {}
    if header.get("resultCode") not in (None, "00"):
        raise ExternalApiError(f"TAGO {header.get('resultCode')}: {header.get('resultMsg')}")
    return raw


def _items(raw: dict) -> list[dict]:
    body = (raw.get("response") or {}).get("body") or {}
    items = body.get("items") or {}
    item = items.get("item", []) if isinstance(items, dict) else []
    return item if isinstance(item, list) else [item]


def fetch_stations(name: str) -> dict:
    return _get("GetKwrdFndSubwaySttnList", subwayStationName=name, numOfRows=200)


def parse_stations(raw: dict) -> list[TagoStation]:
    return [TagoStation(i["subwayStationId"], i["subwayStationName"], i.get("subwayRouteName", ""))
            for i in _items(raw)]


def fetch_schedule(tago_id: str, day_code: str, up_down: str) -> dict:
    return _get("GetSubwaySttnAcctoSchdulList", subwayStationId=tago_id, dailyTypeCode=day_code,
                upDownTypeCode=up_down, numOfRows=1000)


def parse_schedule(raw: dict) -> list[TagoTrain]:
    return [TagoTrain(str(i.get("depTime") or "0"), str(i.get("arrTime") or "0"),
                      i.get("endSubwayStationNm") or "") for i in _items(raw)]
