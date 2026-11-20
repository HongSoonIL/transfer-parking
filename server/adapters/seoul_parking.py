"""서울 열린데이터광장 주차장 API.

- GetParkInfo: 서울시 공영주차장 안내 정보 (좌표·요금·운영시간, 노상은 구간별 여러 줄)
- GetParkingInfo: 서울시 시영주차장 실시간 주차대수 (좌표 없음, PKLT_CD로 GetParkInfo와 연결)
- subwayStationMaster: 서울시 역사마스터 정보 (수도권 도시철도역 좌표)
- CardSubwayTime: 지하철 호선별 역별 시간대별 승하차 인원 (월 합계, 주차 상태 문구용)
- CardSubwayStatsNew: 지하철 호선별 역별 일별 승하차 인원 (요일 유형 보정 계수용)
"""

from config import env

from .http import ExternalApiError, get_json

BASE = "http://openapi.seoul.go.kr:8088"
PAGE = 1000


def _fetch_all(service: str, extra: str = "") -> list[dict]:
    key = env("SEOUL_OPEN_API_KEY")
    rows: list[dict] = []
    start = 1
    while True:
        data = get_json(f"{BASE}/{key}/json/{service}/{start}/{start + PAGE - 1}/{extra}", secret=key)
        body = data.get(service)
        if body is None:
            # 오류 시 {"RESULT": {"CODE": ..., "MESSAGE": ...}} 형태
            raise ExternalApiError(f"{service}: {data.get('RESULT')}")
        rows.extend(body.get("row", []))
        total = int(body.get("list_total_count", 0))
        start += PAGE
        if start > total:
            return rows


def fetch_park_info() -> list[dict]:
    return _fetch_all("GetParkInfo")


def fetch_live() -> list[dict]:
    return _fetch_all("GetParkingInfo")


def fetch_station_master() -> list[dict]:
    return _fetch_all("subwayStationMaster")


def fetch_card_subway_time(month: str) -> list[dict]:
    """month: YYYYMM. 보통 다음 달 초에 공개된다."""
    return _fetch_all("CardSubwayTime", f"{month}/")


def fetch_card_subway_daily(ymd: str) -> list[dict]:
    """ymd: YYYYMMDD. 그날 전 역 승하차 총량 (보통 3일 뒤 등록)."""
    return _fetch_all("CardSubwayStatsNew", f"{ymd}/")
