"""테스트용 카카오맵 대중교통 응답(가짜)을 만든다.

카카오 운영정책상 받은 결과를 저장·재배포하지 않으므로 실제 응답은 저장소에 두지 않는다.
여기 JSON은 adapters/kakao_transit.parse_routes가 읽는 필드만 같은 형식으로 채운 합성 데이터다.
- 역 이름·정차역 순서·노선 이름 표기('경의중앙선', 'GTX-A', '4호선', 'N16(심야)'처럼 괄호로 붙는 시간 한정 표시): 실제 형식
- 경로 조합·소요시간·요금·좌표·버스 노선 조합: 지어낸 값
- totalTime은 일부러 구간 합보다 크게 넣는다 (실제 응답도 처음·마지막 도보와 대기로 보이는 시간이 더해져 있음).
  파서가 totalTime을 쓰지 않는지 확인하려고.

다시 만들기 (저장소 루트에서): python data/fixtures/kakao_transit/make_fixtures.py
"""

import json
from pathlib import Path

OUT = Path(__file__).parent

WOLLONG = (126.792587, 37.796188)  # 월롱역 (경도, 위도)
MYEONGDONG = (126.9863, 37.5609)  # 명동역

GYEONGUI_WOLLONG_DAEGOK = ["월롱", "금촌", "금릉", "운정", "야당", "탄현", "일산", "풍산", "백마", "곡산", "대곡"]
GYEONGUI_WOLLONG_SEOUL = GYEONGUI_WOLLONG_DAEGOK + ["능곡", "행신", "강매", "한국항공대", "수색", "디지털미디어시티",
                                                   "가좌", "신촌", "서울역"]
GTX_DAEGOK_SEOUL = ["대곡", "연신내", "서울역"]
LINE4_SEOUL_MYEONGDONG = ["서울역", "회현", "명동"]


def step(kind, minutes, *, start, end, vehicles=(), stops=(), distance=0):
    """start·end: 이 구간 좌표의 처음·끝 (경도, 위도)."""
    props = {"guidance": "", "type": kind, "distance": distance, "time": round(minutes * 60)}
    if kind != "WALKING":
        props["stops"] = [{"name": s} for s in stops]
        props["vehicles"] = [{"type": t, "name": n} for t, n in vehicles]
    return {"properties": props, "path": {"points": [list(start), list(end)]}}


def route(kind, fare, steps, extra_min):
    total = sum(s["properties"]["time"] for s in steps) + extra_min * 60
    return {"properties": {"type": kind, "totalDistance": 0, "totalTime": total, "transfers": 0, "fare": fare},
            "steps": steps}


def response(*routes):
    return {"_note": "가짜 카카오 대중교통 응답 (make_fixtures.py로 생성). 실제 API 결과가 아님",
            "status": "OK", "properties": {"total": len(routes)}, "routes": list(routes)}


WOLLONG_ST = (126.79258, 37.79621)  # 역 중심에서 약 3m
DAEGOK = (126.8162, 37.6318)
SEOUL = (126.9707, 37.5547)
NEAR_DEST = (126.98630, 37.56099)  # 도착지에서 약 10m → 도보를 넣지 않음
BUS_STOP_DEST = (126.98510, 37.56110)  # 도착지에서 약 110m → 마지막 도보 약 2분
SINHAN = (126.9787, 37.5620)  # 도착지에서 약 680m
WOLLONG_BUS = (126.7935, 37.7966)  # 역 중심에서 약 90m → 처음 도보 약 2분

GYEONGUI = [("일반", "경의중앙선"), ("급행", "경의중앙선")]

wollong_to_myeongdong = response(
    # 지하철만: 경의중앙선 → GTX-A → 4호선
    route("SUBWAY", {"value": 4200}, [
        step("SUBWAY", 28, start=WOLLONG_ST, end=DAEGOK, vehicles=GYEONGUI, stops=GYEONGUI_WOLLONG_DAEGOK),
        step("WALKING", 8, start=DAEGOK, end=DAEGOK, distance=182),
        step("SUBWAY", 12, start=DAEGOK, end=SEOUL, vehicles=[("일반", "GTX-A")], stops=GTX_DAEGOK_SEOUL),
        step("WALKING", 8, start=SEOUL, end=SEOUL, distance=226),
        step("SUBWAY", 4, start=SEOUL, end=NEAR_DEST, vehicles=[("일반", "4호선"), ("급행", "4호선")],
             stops=LINE4_SEOUL_MYEONGDONG),
    ], extra_min=3),
    # 지하철 + 버스: 마지막 버스 구간에 심야 버스가 섞여 요금이 범위로 온다
    route("BUS_AND_SUBWAY", {"min": 2250, "max": 3300}, [
        step("SUBWAY", 56, start=WOLLONG_ST, end=SEOUL, vehicles=[("일반", "경의중앙선")], stops=GYEONGUI_WOLLONG_SEOUL),
        step("WALKING", 7, start=SEOUL, end=SEOUL, distance=348),
        step("BUS", 6, start=SEOUL, end=BUS_STOP_DEST,
             vehicles=[("간선", "421"), ("간선", "507"), ("광역", "반딧불이01(심야)")],
             stops=["서울역9번출구.서울스퀘어빌딩앞", "회현역", "명동역4번출구"]),
    ], extra_min=2),
    # 버스만: 평일에만 다니는 직행
    route("BUS", {"value": 3200}, [
        step("BUS", 107, start=WOLLONG_BUS, end=SINHAN, vehicles=[("직행", "7111(평일)")],
             stops=["월롱역", "금촌역", "신한은행본점"]),
    ], extra_min=23),
    # 문서에 없는 수단이 섞인 경로는 뺀다
    route("BUS_AND_SUBWAY", {"value": 9900}, [
        step("TRAIN", 40, start=WOLLONG_ST, end=SEOUL, vehicles=[("일반", "가상열차")], stops=["월롱", "서울역"]),
    ], extra_min=0),
)

if __name__ == "__main__":
    path = OUT / "routes_wollong_to_myeongdong.json"
    path.write_text(json.dumps(wollong_to_myeongdong, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote", path)
