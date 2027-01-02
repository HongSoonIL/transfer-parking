import pytest

from engine.fees import fuel_cost, parking_fee, total_cost, transfer_daily_fee, without_typos
from engine.models import FeeEstimate, FeeRule

# 파주 공영주차장 전형: 기본 30분 600원, 10분당 250원, 1일 9,000원
PAJU = FeeRule(is_free=False, basic_minutes=30, basic_fee=600, extra_unit_minutes=10, extra_unit_fee=250,
               daily_max_fee=9000)
ASSUME = 540


@pytest.mark.parametrize("stay, amount", [
    (20, 600),  # 기본 시간 안
    (30, 600),
    (31, 850),  # 1분 넘으면 한 단위
    (60, 600 + 3 * 250),
    (600, 9000),  # 상한
    (24 * 60 + 30, 9000 + 600),  # 이틀째는 다시 계산
])
def test_parking_fee_metered_with_daily_cap(stay, amount):
    est = parking_fee(PAJU, stay, ASSUME)
    assert (est.amount, est.basis) == (amount, "computed")


def test_parking_fee_without_return_time_uses_daily_fee():
    assert parking_fee(PAJU, None, ASSUME) == FeeEstimate(9000, "daily_max")


def test_parking_fee_without_return_time_or_daily_fee_assumes_stay():
    rule = FeeRule(basic_minutes=5, basic_fee=150, extra_unit_minutes=5, extra_unit_fee=150)
    est = parking_fee(rule, None, ASSUME)
    assert (est.amount, est.basis) == (150 * ASSUME // 5, "assumed_stay")


def test_parking_fee_free_and_unknown():
    assert parking_fee(FeeRule(is_free=True), 600, ASSUME).amount == 0
    assert parking_fee(FeeRule(), 600, ASSUME) == FeeEstimate(None, "unknown")


def test_impossible_extra_fee_is_a_typo():
    # 이촌1동 노상주차장 원본: 기본 5분 250원, 추가 '2분당 51,000원' → 하루 대면 1,476만 원으로 나왔다
    typo = without_typos(FeeRule(basic_minutes=5, basic_fee=250, extra_unit_minutes=2, extra_unit_fee=51_000))
    assert parking_fee(typo, 60, ASSUME).amount == 3_000  # 기본 단위를 반복한다
    # 기본요금이 0원이면 반복해도 0원이라 '무료'로 보인다 → 모르는 것으로 둔다
    hours = without_typos(FeeRule(basic_minutes=2, basic_fee=0, extra_unit_minutes=1, extra_unit_fee=1_000))
    assert parking_fee(hours, 600, ASSUME).amount is None
    assert without_typos(PAJU) is PAJU


def test_parking_fee_repeats_basic_unit_when_no_extra_rule():
    rule = FeeRule(basic_minutes=30, basic_fee=1000)
    assert parking_fee(rule, 70, ASSUME).amount == 3000


@pytest.mark.parametrize("note, fee", [
    ("2000(1일)", 2000), ("1일 2,000원", 2000), ("1일권 3,000원", 3000),
    ("800/기본 30분 / 300/10분 (1일 최대 1만)", None),  # 일반 상한이지 환승 할인이 아님
    ("600 / 200", None), (None, None),
    ("GTX-A 이용 시 반값 할인, 1일 7,500원", 7500),  # data/manual/manual_lots.csv 대곡역
    ("1500 / 500", None),  # 같은 주차장의 환승주차장 목록 원문 (단위가 없어 할인으로 읽지 않음)
])
def test_transfer_daily_fee(note, fee):
    assert transfer_daily_fee(note) == fee


def test_transfer_fee_applied_when_cheaper():
    rule = FeeRule(basic_minutes=30, basic_fee=600, extra_unit_minutes=10, extra_unit_fee=250,
                   daily_max_fee=9000, transfer_fee_note="2000(1일)")
    est = parking_fee(rule, 600, ASSUME)
    assert (est.amount, est.basis, est.note) == (2000, "transfer", "환승 할인 적용")
    assert parking_fee(rule, 20, ASSUME).amount == 600  # 짧게 대면 일반 요금이 더 쌈


def test_fuel_cost_is_round_trip():
    # 편도 30km, 12km/L, 1,800원 → 왕복 5L × 1,800
    assert fuel_cost(30_000, 12, 1800) == 9000


def test_total_cost_doubles_toll_and_transit():
    c = total_cost(drive_m=30_000, toll=1000, km_per_l=12, fuel_price=1800,
                   parking=FeeEstimate(9000, "daily_max"), transit_fare=1750)
    assert (c.fuel, c.toll, c.transit, c.total, c.complete) == (9000, 2000, 3500, 23500, True)
    unknown = total_cost(drive_m=0, toll=0, km_per_l=12, fuel_price=1800,
                         parking=FeeEstimate(None, "unknown"), transit_fare=0)
    assert not unknown.complete and unknown.total == 0
