"""PRD 규칙: 주차 관련 사용자 문구에 확률·퍼센트를 쓰지 않는다.

지도 검증 페이지를 여기서 보고, 경로 결과 출력(cli.plan)은 tests/test_planner.py에서 본다.
주차 상태 문구 3단계(engine.parking_status)도 여기서 본다.
"""

import re

FORBIDDEN = re.compile(r"확률|퍼센트|\d+\s*%")


def test_map_page_has_no_probability_wording():
    from batch import export_map

    visible = re.sub(r"<style>.*?</style>", "", export_map.TEMPLATE, flags=re.S)
    assert not FORBIDDEN.search(visible)


def test_parking_status_texts_have_no_probability_wording():
    from engine import parking_status

    for text in parking_status.TEXT.values():
        assert not FORBIDDEN.search(text)
    for riders in (None, 10, 300, 900):
        s = parking_status.from_pattern(riders, 100, th=_th())
        assert not FORBIDDEN.search(s.text + s.basis)


def _th():
    from service.planner import Planner

    return Planner.TH
