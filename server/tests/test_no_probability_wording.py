"""PRD 규칙: 주차 관련 사용자 문구에 확률·퍼센트를 쓰지 않는다.

지도 검증 페이지를 여기서 보고, 경로 결과 출력(cli.plan)은 tests/test_planner.py에서 본다.
4단계에서 주차 상태 문구가 생기면 여기에 추가한다.
"""

import re

FORBIDDEN = re.compile(r"확률|퍼센트|\d+\s*%")


def test_map_page_has_no_probability_wording():
    from batch import export_map

    visible = re.sub(r"<style>.*?</style>", "", export_map.TEMPLATE, flags=re.S)
    assert not FORBIDDEN.search(visible)
