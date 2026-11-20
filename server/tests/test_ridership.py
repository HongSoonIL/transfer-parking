"""승차 인원 적재 (서울 열린데이터 CardSubwayTime). 저장된 샘플만 쓴다."""

from datetime import date

import pytest

from batch.ridership import parse_rows, per_day, recent_months


def test_parse_merges_lines_by_station(load_fixture):
    rows = load_fixture("seoul/CardSubwayTime_sample.json")["CardSubwayTime"]["row"]
    totals = parse_rows(rows)
    yeon = [r for r in rows if r["STTN"] == "연신내"]
    assert len(yeon) == 2  # 3호선·6호선
    assert totals[("연신내", 8)] == pytest.approx(sum(r["HR_8_GET_ON_NOPE"] for r in yeon))
    assert ("월롱", 7) in totals and ("서울", 7) in totals  # '서울역' → station_base '서울'
    assert {h for n, h in totals if n == "월롱"} == set(range(24))


def test_per_day_and_months():
    assert per_day({("월롱", 7): 3100.0}, "202610") == {("월롱", 7): pytest.approx(100.0)}
    assert recent_months(date(2026, 1, 15), 2) == ["202512", "202511"]
