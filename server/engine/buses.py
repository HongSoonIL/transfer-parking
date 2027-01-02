"""버스 종류 → 화면 색 구분 (서울·경기 버스 색)과 정류장 이름 정리. 순수 함수.

카카오 대중교통은 버스마다 종류('간선', '지선', '마을', '광역', '순환', '일반', '좌석', '직행', '시외')를 준다.
TMAP은 노선 이름 앞에 붙여 준다 ('직행좌석:4402', '고속버스:안성한경-서울경부').
지역은 주지 않는데, 색이 지역에 따라 갈리는 건 마을버스뿐이다.
- 간선·지선·순환은 서울에만 있는 종류다.
- 일반·좌석·직행은 경기도(와 인천 등) 종류다.
- 마을버스는 서울은 '동작01'처럼 자치구 이름으로 시작하고, 경기도는 '075'처럼 번호만 쓴다.
앱은 이 값으로 색을 고른다 (app/lib/ui/lines.dart). 모르면 빈 글자 → 기본 버스 색.
"""

import re

SEOUL_TRUNK = "seoul_trunk"  # 서울 간선 (파랑)
SEOUL_BRANCH = "seoul_branch"  # 서울 지선 (초록)
SEOUL_CIRCULAR = "seoul_circular"  # 서울 순환 (노랑)
SEOUL_VILLAGE = "seoul_village"  # 서울 마을 (연두)
GYEONGGI_VILLAGE = "gyeonggi_village"  # 경기 마을 (노랑)
CITY = "city"  # 경기 일반 시내버스 (초록)
SEAT = "seat"  # 경기 좌석버스 (하늘)
EXPRESS = "express"  # 직행좌석·광역·M버스 (빨강)
INTERCITY = "intercity"  # 시외·고속버스 (보라)

# 차를 대고 갈아탈 만큼 멀리 가는 버스 (환승 지점, engine/hubs.py)
LONG_DISTANCE = (EXPRESS, INTERCITY)

_BY_TYPE = {
    "간선": SEOUL_TRUNK,
    "지선": SEOUL_BRANCH,
    "순환": SEOUL_CIRCULAR,
    "일반": CITY,
    "좌석": SEAT,
    "직행": EXPRESS,
    "직행좌석": EXPRESS,
    "광역": EXPRESS,
    "광역좌석": EXPRESS,
    "시외": INTERCITY,
    "시외버스": INTERCITY,
    "고속": INTERCITY,
    "고속버스": INTERCITY,
}

# 서울 마을버스 이름 앞에 붙는 자치구 이름 ('동작01', '영등포10', '종로05')
SEOUL_GU = ("종로", "중구", "용산", "성동", "광진", "동대문", "중랑", "성북", "강북", "도봉", "노원", "은평",
            "서대문", "마포", "양천", "강서", "구로", "금천", "영등포", "동작", "관악", "서초", "강남", "송파", "강동")


def is_seoul_village(name: str) -> bool:
    return any(name.startswith(gu) for gu in SEOUL_GU)


def bus_class(vehicle_type: str | None, name: str) -> str:
    """버스 종류와 노선 이름 → 색 구분. 모르는 종류(공항 등)는 빈 글자."""
    t = (vehicle_type or "").strip()
    if t == "마을":
        return SEOUL_VILLAGE if is_seoul_village(name.strip()) else GYEONGGI_VILLAGE
    return _BY_TYPE.get(t, "")


def is_night_bus(name: str) -> bool:
    """밤과 새벽에만 다니는 버스인지: 서울 올빼미버스('N61'), 경기도 심야버스('3100N'), 이름의 '(심야)'·'새벽' 표시."""
    return "심야" in name or "새벽" in name or re.search(r"^N\d|\dN$", name.strip()) is not None


def clean_stop_name(name: str) -> str:
    """정류장 이름 끝의 괄호를 뗀다: '평택시외버스터미널(시외)' → '평택시외버스터미널', '사당역(중)' → '사당역'."""
    cleaned = re.sub(r"(\s*\([^()]*\))+$", "", name).strip()
    return cleaned or name
