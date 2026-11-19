"""요일 구분과 주차장 운영 종료 시각. 순수 함수."""

from datetime import date, datetime, timedelta

from .models import DayType, Hours

END_OF_DAY = {"23:59", "24:00"}


def day_type(d: date, holidays: frozenset[date] = frozenset()) -> DayType:
    if d in holidays or d.weekday() == 6:
        return DayType.HOLIDAY
    if d.weekday() == 5:
        return DayType.SATURDAY
    return DayType.WEEKDAY


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def close_minutes(hours: Hours, dt: DayType) -> int | None:
    """그날 0시 기준 운영 종료 시각(분). 24시간 운영이거나 정보가 없으면 None.

    - 시작 00:00 + 종료 23:59/24:00/00:00 → 24시간
    - 종료 23:59/24:00 → 자정(1440)
    - 종료가 시작보다 이르거나 같으면 → 다음 날
    """
    if hours.is_24h:
        return None
    open_, close = {
        DayType.WEEKDAY: (hours.weekday_open, hours.weekday_close),
        DayType.SATURDAY: (hours.saturday_open, hours.saturday_close),
        DayType.HOLIDAY: (hours.holiday_open, hours.holiday_close),
    }[dt]
    if not close:
        return None
    if open_ == "00:00" and (close in END_OF_DAY or close == "00:00"):
        return None
    if close in END_OF_DAY:
        return 1440
    c = _minutes(close)
    if open_ and c <= _minutes(open_):
        c += 1440
    return c


def at_minutes(d: date, minutes: float) -> datetime:
    """그날 0시 + minutes."""
    return datetime.combine(d, datetime.min.time()) + timedelta(minutes=minutes)


def minutes_of(dt: datetime, base: date) -> float:
    """base 날짜 0시 기준 분."""
    return (dt - datetime.combine(base, datetime.min.time())).total_seconds() / 60
