"""카카오 API.

- 카카오모빌리티 자동차 길찾기: 지금 출발은 /v1/directions(실시간), 미래 출발은 /v1/future/directions
- 카카오 로컬 키워드 검색: 장소명 → 좌표. 카카오 디벨로퍼스 앱에서 '카카오맵' 사용 설정이 켜져 있어야 한다.
"""

import re
from datetime import datetime
from math import ceil

from config import env
from engine.models import DriveLeg, Point

from .http import ExternalApiError, get_json

NAVI = "https://apis-navi.kakaomobility.com"
LOCAL = "https://dapi.kakao.com/v2/local"


LOCAL_DISABLED_MESSAGE = (
    "카카오맵 API가 꺼져 있어요. 카카오 디벨로퍼스 > 내 애플리케이션 > 제품 설정 > "
    "카카오맵에서 사용 설정을 켜 주세요. 그 전에는 '위도,경도'나 역 이름으로 입력하면 돼요."
)


def auth_headers() -> tuple[dict, str]:
    """카카오 REST API 키 헤더 (카카오모빌리티 길찾기·카카오 로컬·카카오맵 대중교통 공용)."""
    key = env("KAKAO_REST_API_KEY")
    return {"Authorization": f"KakaoAK {key}"}, key


def fetch_drive(origin: Point, dest: Point, depart_at: datetime | None) -> dict:
    headers, key = auth_headers()
    params = {
        "origin": f"{origin.lng},{origin.lat}",
        "destination": f"{dest.lng},{dest.lat}",
        "priority": "RECOMMEND",
        "summary": "true",
    }
    if depart_at is None:
        url = f"{NAVI}/v1/directions"
    else:
        url = f"{NAVI}/v1/future/directions"
        params["departure_time"] = depart_at.strftime("%Y%m%d%H%M")
    return get_json(url, params=params, headers=headers, secret=key)


def parse_drive(raw: dict) -> DriveLeg:
    routes = raw.get("routes") or []
    if not routes:
        raise ExternalApiError(f"카카오 길찾기 응답에 경로가 없음: {str(raw)[:200]}")
    r = routes[0]
    if r.get("result_code") != 0:
        raise ExternalApiError(f"카카오 길찾기 실패: {r.get('result_code')} {r.get('result_msg')}")
    s = r["summary"]
    return DriveLeg(
        distance_m=float(s["distance"]),
        duration_min=float(ceil(s["duration"] / 60)),
        toll=int((s.get("fare") or {}).get("toll") or 0),
    )


PARKING_CATEGORY = "PK6"  # 카카오 로컬 카테고리 그룹: 주차장


def fetch_keyword(query: str, *, near: Point | None = None, radius_m: int | None = None,
                  category: str | None = None, size: int = 5) -> dict:
    """near·radius_m을 주면 그 반경(최대 20km) 안에서만, category를 주면 그 분류만 찾는다."""
    headers, key = auth_headers()
    params: dict = {"query": query, "size": size}
    if near is not None:
        params.update(x=near.lng, y=near.lat)
        if radius_m:
            params["radius"] = min(int(radius_m), 20000)
    if category:
        params["category_group_code"] = category
    try:
        return get_json(f"{LOCAL}/search/keyword.json", params=params, headers=headers, secret=key)
    except ExternalApiError as e:
        if "OPEN_MAP_AND_LOCAL" in str(e):
            raise ExternalApiError(LOCAL_DISABLED_MESSAGE) from e
        raise


def parse_rail_stations(raw: dict, station: str) -> list[tuple[str, Point, str]]:
    """키워드 검색 결과에서 그 이름의 기차역만: [(장소명, 좌표, 주소)].

    분류가 '교통,수송 > 기차,철도 > 기차역'(또는 그 아래 'KTX정차역')이고 이름이 '{station}역'인 것. 같은 이름의 지하철역,
    역 안 가게, 출구는 뺀다. '김천(구미)역', '판교역(충남)'처럼 괄호가 섞여 있어 괄호를 떼거나 풀어서 비교한다.
    """
    def same(place: str) -> bool:
        s = place.replace(" ", "")
        return f"{station}역" in (re.sub(r"\(.*?\)", "", s), re.sub(r"[()]", "", s))

    docs = [d for d in raw.get("documents", [])
            if "기차,철도 > 기차역" in (d.get("category_name") or "") and same(d.get("place_name") or "")]
    return parse_keyword({"documents": docs})


def parse_keyword(raw: dict) -> list[tuple[str, Point, str]]:
    """[(장소명, 좌표, 주소)]"""
    return [
        (d["place_name"], Point(float(d["y"]), float(d["x"])),
         d.get("road_address_name") or d.get("address_name") or "")
        for d in raw.get("documents", [])
    ]
