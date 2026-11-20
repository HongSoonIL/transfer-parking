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


# ---------- 요일 유형 보정 (CardSubwayStatsNew 일별) ----------
def _factors(load_fixture):
    from batch.ridership import day_factors, parse_daily

    rows = load_fixture("seoul/CardSubwayStatsNew_sample.json")["CardSubwayStatsNew"]["row"]
    return parse_daily(rows), day_factors(parse_daily(rows))


def test_daily_merges_lines_by_station(load_fixture):
    daily, _ = _factors(load_fixture)
    d = date(2026, 10, 10)
    hongdae = [r for r in load_fixture("seoul/CardSubwayStatsNew_sample.json")["CardSubwayStatsNew"]["row"]
               if r["SBWY_STNS_NM"] == "홍대입구" and r["USE_YMD"] == "20261010"]
    assert len(hongdae) == 3  # 2호선·경의선·공항철도
    assert daily[("홍대입구", d)] == pytest.approx(sum(float(r["GTON_TNOPE"]) for r in hongdae))
    assert len({k[1] for k in daily if k[0] == "월롱"}) == 31


def test_day_factors_follow_station_character(load_fixture):
    from engine.models import DayType

    _, f = _factors(load_fixture)
    # 외곽 환승역: 평일이 평균보다 많고 주말엔 줄어든다
    assert f[("월롱", DayType.WEEKDAY)] > 1 > f[("월롱", DayType.SATURDAY)] > f[("월롱", DayType.HOLIDAY)]
    # 놀러 가는 역: 토요일이 평일보다 붐빈다
    assert f[("홍대입구", DayType.SATURDAY)] > f[("홍대입구", DayType.WEEKDAY)]


def test_day_factors_use_median_and_need_enough_days():
    from batch.ridership import day_factors
    from engine.models import DayType

    # 평일 5일 중 하루가 공휴일이라 적어도 중앙값은 흔들리지 않는다
    days = [date(2026, 10, d) for d in (5, 6, 7, 8, 9)]  # 월~금
    daily = {("가", d): v for d, v in zip(days, [100, 1000, 1000, 1000, 1000])}
    daily[("가", date(2026, 10, 10))] = 500  # 토요일 하루뿐 → 계수를 만들지 않는다
    f = day_factors(daily)
    mean = (100 + 4000 + 500) / 6
    assert f[("가", DayType.WEEKDAY)] == pytest.approx(1000 / mean)
    assert ("가", DayType.SATURDAY) not in f
