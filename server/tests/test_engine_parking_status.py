"""주차 상태 문구 3단계 (PRD 계산 로직 5). 실시간 기준값은 config와 같은 5%·20%로 경계를 확인한다."""

import re
from datetime import datetime, timedelta

import pytest

from engine.parking_status import (
    CAUTION, CROWDED, RELAXED, TEXT, LiveSnapshot, Thresholds, fill_rate, from_pattern, predict, sensor_stuck,
)

TH = Thresholds(relaxed_ratio=0.2, crowded_ratio=0.05, live_fresh_min=30, live_lookahead_min=60,
                riders_per_space_relaxed=1.0, riders_per_space_crowded=5.0)
NOW = datetime(2026, 11, 20, 8, 0)


def snap(avail, cap=100, age_min=5, fill=None):
    return LiveSnapshot(avail, cap, NOW - timedelta(minutes=age_min), fill)


def live(s, ahead_min=20, riders=None, capacity=100):
    return predict(live=s, riders=riders, capacity=capacity, now=NOW,
                   arrive_at=NOW + timedelta(minutes=ahead_min), th=TH)


def test_texts_follow_prd_and_have_no_numbers_or_probability():
    assert TEXT[(RELAXED, True)] == "도착할 때쯤 자리가 있을 거예요"
    assert TEXT[(CROWDED, True)] == "지금 거의 찼어요"
    assert TEXT[(RELAXED, False)] == "평소엔 자리가 있는 시간이에요"
    assert TEXT[(CROWDED, False)] == "자리 찾기 어려운 시간이에요"
    assert TEXT[(CAUTION, True)] == TEXT[(CAUTION, False)] == "자리가 없을 수 있어요"
    for t in TEXT.values():
        assert not re.search(r"확률|퍼센트|%|\d", t)


@pytest.mark.parametrize("avail, level", [(60, RELAXED), (20, RELAXED), (19, CAUTION), (5, CAUTION), (4, CROWDED)])
def test_live_levels_by_available_spaces(avail, level):
    s = live(snap(avail))
    assert s.live and s.level == level
    assert "남은" in s.basis and "%" not in s.basis


def test_live_uses_fill_speed_until_arrival():
    # 지금 50면, 1분에 1면씩 차면 40분 뒤 10면 → 주의
    assert live(snap(50, fill=1.0), ahead_min=40).level == CAUTION
    assert live(snap(50, fill=1.0), ahead_min=10).level == RELAXED
    assert "차는 속도" in live(snap(50, fill=1.0)).basis


def test_stale_or_far_live_falls_back_to_pattern():
    assert not live(snap(60, age_min=90)).live  # 수집기를 꺼 둬서 기록이 오래됨
    assert not live(snap(60), ahead_min=120).live  # 차는 속도를 모르는데 도착이 멀다
    assert live(snap(60, fill=0.1), ahead_min=120).live  # 차는 속도를 알면 멀어도 쓴다


def test_pattern_without_ridership_is_cautious():
    s = from_pattern(None, 100, th=TH)
    assert s.level == CAUTION and not s.live and s.text == "자리가 없을 수 있어요"


@pytest.mark.parametrize("riders, level", [(80, RELAXED), (300, CAUTION), (600, CROWDED)])
def test_pattern_with_ridership(riders, level):
    s = from_pattern(riders, 100, th=TH)
    assert s.level == level and not s.live and "평소" in s.basis


def test_fill_rate_needs_enough_pairs():
    t = NOW
    pts = [(t + timedelta(minutes=5 * i), 100 - 5 * i) for i in range(8)]  # 5분에 5면 → 1분에 1면
    assert fill_rate(pts, min_pairs=6) == pytest.approx(1.0)
    assert fill_rate(pts[:3], min_pairs=6) is None
    # 하루 넘게 떨어진 기록은 잇지 않는다, 빈 면이 늘면 0
    gap = [(t, 50), (t + timedelta(days=1), 10)]
    assert fill_rate(gap, min_pairs=1) is None
    assert fill_rate([(t, 10), (t + timedelta(minutes=5), 20)], min_pairs=1) == 0.0


@pytest.mark.parametrize("distinct, records, stuck", [
    (1, 2016, True),   # 일주일 내내 한 값
    (2, 2016, True),   # 두 값 사이만 오감
    (3, 2016, False),  # 값이 움직인다
    (40, 2016, False),
    (1, 100, False),   # 수집을 막 시작해 기록이 하루치 미만이면 판단하지 않음
])
def test_sensor_stuck(distinct, records, stuck):
    assert sensor_stuck(distinct, records, max_distinct=2, min_records=288) is stuck
