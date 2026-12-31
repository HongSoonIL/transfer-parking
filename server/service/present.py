"""화면 문구 (CLI와 HTTP API가 함께 쓴다). 주차 관련 문구에 확률·퍼센트를 쓰지 않는다."""

import config
from engine.fees import transfer_daily_fee
from engine.models import DayType, Deadline, FeeEstimate, FeeRule, Hours

DAY_LABEL = {DayType.WEEKDAY: "평일", DayType.SATURDAY: "토요일", DayType.HOLIDAY: "일요일·공휴일"}
FUEL_LABEL = {"gasoline": "휘발유", "diesel": "경유", "lpg": "LPG"}
PARK_BASIS = {"free": "무료", "daily_max": "1일 요금", "computed": "체류 시간 기준",
              "assumed_stay": f"{config.ASSUMED_STAY_MIN // 60}시간 주차 가정", "transfer": "환승 할인 적용",
              "unknown": "요금 정보 없음"}
PLAN_B_KIND = {"same_station": "같은 역 다른 주차장", "next_station": "다른 후보 역",
               "drive_through": "자가용으로 끝까지"}


def duration_text(minutes: float) -> str:
    h, m = divmod(round(minutes), 60)
    return " ".join(p for p in (f"{h}시간" if h else "", f"{m}분" if m or not h else "") if p)


def parking_basis(e: FeeEstimate) -> str:
    """주차비를 무엇으로 계산했는지. 시간으로 계산했으면 그 시간을 보여준다 ('5시간 12분 주차 기준')."""
    if e.basis == "computed" and e.stay_min is not None:
        return f"{duration_text(e.stay_min)} 주차 기준"
    return PARK_BASIS[e.basis]


def fee_text(f: FeeRule) -> str:
    if f.is_free:
        return "무료"
    parts = []
    if f.basic_minutes is not None and f.basic_fee is not None:
        parts.append(f"기본 {f.basic_minutes}분 {f.basic_fee:,}원")
    if f.extra_unit_minutes and f.extra_unit_fee is not None:
        parts.append(f"추가 {f.extra_unit_minutes}분당 {f.extra_unit_fee:,}원")
    if f.daily_max_fee is not None:
        parts.append(f"1일 {f.daily_max_fee:,}원")
    if (transfer := transfer_daily_fee(f.transfer_fee_note)) is not None:
        parts.append(f"환승 할인 1일 {transfer:,}원")
    return ", ".join(parts) or "요금 정보 없음"


def hours_text(h: Hours, dt: DayType) -> str:
    if h.is_24h:
        return "24시간"
    o, c = {DayType.WEEKDAY: (h.weekday_open, h.weekday_close),
            DayType.SATURDAY: (h.saturday_open, h.saturday_close),
            DayType.HOLIDAY: (h.holiday_open, h.holiday_close)}[dt]
    return f"{DAY_LABEL[dt]} {o}–{c}" if o and c else "운영시간 정보 없음"


def deadline_basis(d: Deadline) -> str:
    """'막차 기준' · '주차장 운영 종료 22:00 기준' 과 보조 설명."""
    basis = "막차 기준" if d.limited_by == "last_train" else f"주차장 운영 종료 {d.lot_close:%H:%M} 기준"
    extra = []
    if d.limited_by == "lot_close" and d.last_train:
        extra.append(f"막차로는 {d.last_train:%H:%M}까지")
    if d.limited_by == "last_train" and d.lot_close:
        extra.append(f"주차장 운영 종료 {d.lot_close:%H:%M}")
    return basis + (f" · {', '.join(extra)}" if extra else "")


def deadline_text(d: Deadline | None) -> str:
    if d is None or d.leave_by is None:
        why = f" ({'; '.join(d.notes)})" if d and d.notes else ""
        return f"귀가 마감을 계산하지 못했어요{why}"
    return f"{d.leave_by:%H:%M}까지 도착지에서 출발하세요 ({deadline_basis(d)})"
