"""PRD 규칙: 주차 관련 사용자 문구에 확률·퍼센트를 쓰지 않는다.

지금 사용자에게 보이는 문구는 지도 검증 페이지뿐이다. 엔진의 주차 상태 문구가 생기면 여기에 추가한다.
"""

import re

FORBIDDEN = re.compile(r"확률|퍼센트|\d+\s*%")


def test_map_page_has_no_probability_wording():
    from batch import export_map

    visible = re.sub(r"<style>.*?</style>", "", export_map.TEMPLATE, flags=re.S)
    assert not FORBIDDEN.search(visible)
