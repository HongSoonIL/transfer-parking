"""테스트용 TMAP 대중교통 응답(가짜)을 만든다.

TMAP 약관상 받은 결과를 24시간 넘게 저장할 수 없어서 실제 응답은 저장소에 두지 않는다.
여기 JSON은 adapters/tmap.parse_routes가 읽는 필드만 같은 형식으로 채운 합성 데이터다.
- 역 이름·정차역 순서·지하철 구간 소요시간: 공개 시각표로 알 수 있는 값 (저장된 시각표 fixture와 맞물려야 함)
- 경로 조합·도보·요금·총 소요시간·버스 노선과 정류장: 지어낸 값

다시 만들기 (저장소 루트에서): python data/fixtures/tmap/make_fixtures.py
"""

import json
from pathlib import Path

OUT = Path(__file__).parent

GYEONGUI_WOLLONG_DAEGOK = ["월롱", "금촌", "금릉", "운정", "야당", "탄현", "일산", "풍산", "백마", "곡산", "대곡"]
GYEONGUI_SEOUL_WOLLONG = ["서울역", "신촌", "가좌", "디지털미디어시티", "수색", "한국항공대", "강매", "행신", "능곡", "대곡",
                          "곡산", "백마", "풍산", "일산", "탄현", "야당", "운정", "금릉", "금촌", "월롱"]
GTX_DAEGOK_SEOUL = ["대곡", "연신내", "서울역"]
LINE4_SEOUL_MYEONGDONG = ["서울역", "회현", "명동"]


def walk(sec, a="출발지", b="도착지"):
    return {"mode": "WALK", "sectionTime": sec, "start": {"name": a}, "end": {"name": b}}


def ride(mode, route, stops, sec):
    return {"mode": mode, "route": route, "sectionTime": sec, "start": {"name": stops[0]},
            "end": {"name": stops[-1]}, "passStopList": {"stations": [{"stationName": s} for s in stops]}}


def subway(route, stops, sec):
    return ride("SUBWAY", route, stops, sec)


def bus(route, stops, sec):
    return ride("BUS", route, stops, sec)


def itinerary(path_type, fare, legs):
    total = sum(leg["sectionTime"] for leg in legs)
    return {"pathType": path_type, "totalTime": total, "fare": {"regular": {"totalFare": fare}}, "legs": legs}


def response(*its):
    return {"_note": "가짜 TMAP 응답 (make_fixtures.py로 생성). 실제 API 결과가 아님",
            "metaData": {"plan": {"itineraries": list(its)}}}


def rev(stops):
    return list(reversed(stops))


# 월롱역 → 명동: 지하철만 1, 지하철+버스 1, 버스만 1, 시외버스 섞인 것 1 (파서가 뺀다)
wollong_to_myeongdong = response(
    itinerary(1, 4000, [
        walk(780, "출발지", "월롱"),
        subway("경의중앙선", GYEONGUI_WOLLONG_DAEGOK, 1620),
        walk(240, "대곡", "대곡"),
        subway("GTX-A_2", GTX_DAEGOK_SEOUL, 720),
        walk(330, "서울역", "서울역"),
        subway("수도권4호선", LINE4_SEOUL_MYEONGDONG, 240),
        walk(180, "명동", "도착지"),
    ]),
    itinerary(3, 3900, [
        walk(780, "출발지", "월롱"),
        subway("경의중앙선", GYEONGUI_WOLLONG_DAEGOK, 1620),
        walk(240, "대곡", "대곡"),
        subway("GTX-A_2", GTX_DAEGOK_SEOUL, 720),
        walk(60, "서울역", "가짜정류장A"),
        bus("간선:900", ["가짜정류장A", "가짜정류장B", "가짜정류장C"], 480),
        walk(150, "가짜정류장C", "도착지"),
    ]),
    itinerary(2, 3000, [
        walk(120, "출발지", "가짜정류장D"),
        bus("광역좌석:9900", ["가짜정류장D", "가짜정류장E", "가짜정류장F"], 5400),
        walk(300, "가짜정류장F", "도착지"),
    ]),
    itinerary(4, 12000, [
        walk(780, "출발지", "월롱"),
        subway("경의중앙선", GYEONGUI_WOLLONG_DAEGOK, 1620),
        walk(200, "대곡", "가짜터미널"),
        ride("EXPRESSBUS", "시외버스:가짜터미널-가짜", ["가짜터미널", "가짜"], 2400),
        walk(300, "가짜", "도착지"),
    ]),
)

# 명동 → 월롱역, 밤 10시 검색: 지하철만 2 (4호선→GTX-A→경의중앙선, 4호선→서울역 경의중앙선), 지하철+버스 1, 버스만 1
myeongdong_to_wollong_2200 = response(
    itinerary(3, 5000, [
        walk(150, "출발지", "명동"),
        subway("수도권4호선", rev(LINE4_SEOUL_MYEONGDONG), 240),
        walk(260, "서울역", "서울역"),
        subway("GTX-A_2", ["서울역", "연신내", "대곡", "킨텍스", "운정중앙"], 1260),
        walk(40, "운정중앙", "가짜정류장G"),
        bus("좌석:101", ["가짜정류장G", "가짜정류장H", "가짜정류장I"], 1380),
        walk(30, "가짜정류장I", "도착지"),
    ]),
    itinerary(1, 4000, [
        walk(150, "출발지", "명동"),
        subway("수도권4호선", rev(LINE4_SEOUL_MYEONGDONG), 240),
        walk(260, "서울역", "서울역"),
        subway("GTX-A_2", rev(GTX_DAEGOK_SEOUL), 720),
        walk(380, "대곡", "대곡"),
        subway("경의중앙선", rev(GYEONGUI_WOLLONG_DAEGOK), 1620),
        walk(90, "월롱", "도착지"),
    ]),
    itinerary(1, 2100, [
        walk(150, "출발지", "명동"),
        subway("수도권4호선", rev(LINE4_SEOUL_MYEONGDONG), 240),
        walk(380, "서울역", "서울역"),
        subway("경의중앙선", GYEONGUI_SEOUL_WOLLONG, 3420),
        walk(90, "월롱", "도착지"),
    ]),
    itinerary(2, 3000, [
        walk(160, "출발지", "가짜정류장J"),
        bus("간선:901", ["가짜정류장J", "가짜정류장K"], 600),
        walk(0, "가짜정류장K", "가짜정류장K"),
        bus("광역좌석:9901", ["가짜정류장K", "가짜정류장L"], 4800),
        walk(120, "가짜정류장L", "도착지"),
    ]),
)

# 출발지(파주 외곽) → 명동: '대중교통만' 비교 기준용. 버스로 역까지 간 뒤 지하철, 버스만
origin_to_myeongdong = response(
    itinerary(3, 3800, [
        walk(100, "출발지", "가짜정류장M"),
        bus("일반:90", ["가짜정류장M", "가짜정류장N", "금촌역"], 1800),
        walk(200, "금촌역", "금촌"),
        subway("경의중앙선", GYEONGUI_WOLLONG_DAEGOK[1:], 1500),
        walk(240, "대곡", "대곡"),
        subway("GTX-A_2", GTX_DAEGOK_SEOUL, 720),
        walk(330, "서울역", "서울역"),
        subway("수도권4호선", LINE4_SEOUL_MYEONGDONG, 240),
        walk(180, "명동", "도착지"),
    ]),
    itinerary(2, 3400, [
        walk(100, "출발지", "가짜정류장M"),
        bus("일반:90", ["가짜정류장M", "가짜정류장N", "가짜정류장O"], 2400),
        walk(0, "가짜정류장O", "가짜정류장O"),
        bus("광역좌석:9902", ["가짜정류장O", "가짜정류장P"], 4500),
        walk(400, "가짜정류장P", "도착지"),
    ]),
)

if __name__ == "__main__":
    for name, data in [("routes_wollong_to_myeongdong", wollong_to_myeongdong),
                       ("routes_myeongdong_to_wollong_2200", myeongdong_to_wollong_2200),
                       ("routes_origin_to_myeongdong", origin_to_myeongdong)]:
        (OUT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(name, len(data["metaData"]["plan"]["itineraries"]), "itineraries")
