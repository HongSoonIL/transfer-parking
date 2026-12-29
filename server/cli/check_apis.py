"""외부 API가 이 서버에서 응답하는지 한 번씩 불러 본다 (해외 리전에서 국내 API가 막히는지 확인용).

    python -m cli.check_apis

실제 API를 부른다: 제공처마다 1건 (TMAP은 하루 10건 중 1건).
"""

import sys
import time

from adapters import kakao, kakao_transit, opinet, seoul_parking, tago, tmap
from engine.models import Point

WOLLONG, MYEONGDONG = Point(37.7963, 126.7925), Point(37.5609, 126.9863)

CHECKS = [
    ("카카오 장소 검색", lambda: kakao.fetch_keyword("명동역")),
    ("카카오 자동차 경로", lambda: kakao.fetch_drive(WOLLONG, MYEONGDONG, None)),
    ("카카오 대중교통", lambda: kakao_transit.fetch_routes(WOLLONG, MYEONGDONG)),
    ("TMAP 대중교통", lambda: tmap.fetch_routes(WOLLONG, MYEONGDONG, None)),
    ("서울 실시간 주차", seoul_parking.fetch_live),
    ("공공데이터포털(TAGO)", lambda: tago.fetch_stations("명동")),
    ("오피넷 유가", lambda: opinet.fetch_sido(opinet.PRODUCT_CODES["gasoline"])),
]


def run(checks=CHECKS) -> bool:
    ok = True
    for name, call in checks:
        start = time.monotonic()
        try:
            call()
            result = "정상"
        except Exception as e:  # 하나가 막혀도 나머지를 확인한다
            ok, result = False, f"실패: {e}"
        print(f"{name}: {result} ({time.monotonic() - start:.1f}초)", flush=True)
    return ok


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
