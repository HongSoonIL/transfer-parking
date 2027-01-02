"""비용 계산 (PRD 계산 로직 3). 순수 함수.

C = 2 · (D_drive / E) · P_fuel + F_park(t_stay) + 2 · F_transit + 2 · F_toll
"""

import re
from dataclasses import replace
from math import ceil

from .models import Cost, FeeEstimate, FeeRule

DAY_MIN = 24 * 60
MAX_FEE_PER_HOUR = 30_000  # 추가요금이 이보다 비싸면 입력 오류로 본다 (수도권 공영주차장은 비싸도 시간당 12,000원)

# 환승주차장 요금 원문 중 '1일 요금'으로 읽을 수 있는 형태만 쓴다. 예: '2000(1일)', '1일 2,000원'
_DAILY_PATTERNS = [
    re.compile(r"(\d[\d,]*)\s*원?\s*\(\s*1일\s*\)"),
    re.compile(r"1일\s*(?:권\s*)?(\d[\d,]*)\s*원"),
]


def transfer_daily_fee(note: str | None) -> int | None:
    """환승주차장 요금 원문에서 1일 요금을 읽는다. '1일 최대'(일반 상한)는 할인으로 보지 않는다."""
    if not note or "최대" in note:
        return None
    for pat in _DAILY_PATTERNS:
        m = pat.search(note)
        if m:
            return int(m.group(1).replace(",", ""))
    return None


def without_typos(rule: FeeRule) -> FeeRule:
    """말이 안 되게 비싼 추가요금을 뺀 규칙. 예: 이촌1동 노상주차장 원본 '추가 2분당 51,000원' (시간당 153만 원).

    기본요금이 있으면 그 단위를 반복해 계산하고(_metered), 없으면 요금을 모르는 것으로 둔다.
    """
    if not (rule.extra_unit_fee and rule.extra_unit_minutes):
        return rule
    if rule.extra_unit_fee / rule.extra_unit_minutes * 60 <= MAX_FEE_PER_HOUR:
        return rule
    rule = replace(rule, extra_unit_minutes=None, extra_unit_fee=None)
    return rule if rule.basic_fee else replace(rule, basic_minutes=None, basic_fee=None)


def _metered(rule: FeeRule, minutes: float) -> int | None:
    """상한 없이 기본요금 + 추가요금. 계산할 수 없으면 None."""
    if rule.basic_fee is None and rule.extra_unit_fee is None:
        return None
    basic_min = rule.basic_minutes or 0
    amount = rule.basic_fee or 0
    extra = minutes - basic_min
    if extra > 0:
        if not rule.extra_unit_minutes or rule.extra_unit_fee is None:
            # 추가요금 규칙이 없으면 기본요금 단위를 반복 적용
            if not basic_min or rule.basic_fee is None:
                return None
            return ceil(minutes / basic_min) * rule.basic_fee
        amount += ceil(extra / rule.extra_unit_minutes) * rule.extra_unit_fee
    return amount


def parking_fee(rule: FeeRule, stay_min: float | None, assumed_stay_min: float) -> FeeEstimate:
    """체류 시간의 주차비. 1일 요금을 하루 단위 상한으로 둔다.

    stay_min이 None(머무는 시간도 귀가 예정 시각도 없음)이면 1일 요금을 쓰고, 1일 요금이 없으면 assumed_stay_min으로 계산한다.
    """
    if rule.is_free:
        return FeeEstimate(0, "free")

    transfer = transfer_daily_fee(rule.transfer_fee_note)
    basis = "computed"
    if stay_min is None:
        if rule.daily_max_fee is not None:
            est = FeeEstimate(rule.daily_max_fee, "daily_max")
            return _apply_transfer(est, transfer)
        stay_min, basis = assumed_stay_min, "assumed_stay"

    days, rest = divmod(max(stay_min, 0), DAY_MIN)
    part = _metered(rule, rest) if rest else 0
    if part is None:
        return _apply_transfer(FeeEstimate(None, "unknown"), transfer)
    cap = rule.daily_max_fee
    if cap is not None:
        part = min(part, cap)
        amount = int(days) * cap + part
    elif days:
        full = _metered(rule, DAY_MIN)
        if full is None:
            return FeeEstimate(None, "unknown")
        amount = int(days) * full + part
    else:
        amount = part
    return _apply_transfer(FeeEstimate(amount, basis, stay_min=stay_min), transfer)


def _apply_transfer(est: FeeEstimate, transfer: int | None) -> FeeEstimate:
    if transfer is None:
        return est
    if est.amount is None or transfer < est.amount:
        return FeeEstimate(transfer, "transfer", "환승 할인 적용")
    return est


def fuel_cost(one_way_m: float, km_per_l: float, price_per_l: float) -> int:
    """왕복 유류비."""
    return round(2 * (one_way_m / 1000) / km_per_l * price_per_l)


def total_cost(*, drive_m: float, toll: int, km_per_l: float, fuel_price: float,
               parking: FeeEstimate, transit_fare: int, transit_unknown: str = "") -> Cost:
    """transit_unknown: 요금을 몰라 transit_fare에서 빠진 것 ('시외버스'). 비용 미상으로 표시한다."""
    return Cost(
        fuel=fuel_cost(drive_m, km_per_l, fuel_price),
        toll=2 * toll,
        parking=parking,
        transit=2 * transit_fare,
        transit_unknown=transit_unknown,
    )
