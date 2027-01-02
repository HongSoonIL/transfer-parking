"""귀가 마감 시각 (PRD 계산 로직 7). 순수 함수.

t_leave = min(t_last, t_close − T_walk − T_transit) − 여유 시간
"""

import math
from datetime import date, datetime, timedelta

from .models import DayType, Deadline, Lot, Timetable, TransitPath
from .rail import RailLeg, last_leg
from .timeutil import at_minutes, close_minutes
from .transit import expected_min, ride_wait, terminal_reaches

Trains = dict[tuple[str, str], list[RailLeg]]  # (타는 역, 내리는 역) → 귀가하는 날의 기차들


def last_departure_min(path: TransitPath, timetables: dict[tuple, Timetable], dt: DayType, *,
                       trains: Trains | None = None, arrive_by: float = float("inf"),
                       wait_factor: float = 0.0) -> float | None:
    """귀가 경로에서, 도착지를 늦어도 몇 시(0시 기준 분)에 떠나야 끝까지 갈 수 있는지.

    마지막 구간부터 거꾸로: 다음 구간 출발 전에 도착하는 가장 늦은 열차를 고른다.
    지하철만 타는 경로(시각표가 하나라도 없으면 None)와 기차를 타는 경로만 계산한다. 기차를 타러 가는 길의 버스와
    시각표를 모르는 지하철은 다닌다고 보고 걸리는 시간만 뺀다 (기차 막차가 대개 더 이르다).
    """
    if not (path.subway_only or path.has_train):
        return None
    limit = arrive_by  # 다음 구간 출발역을 떠나야 하는 가장 늦은 시각
    walk_before = 0.0
    for step in reversed(path.steps):
        if step.kind == "walk":
            walk_before += step.minutes
            continue
        limit -= walk_before
        walk_before = 0.0
        if step.kind == "train":
            leg = last_leg((trains or {}).get((step.start, step.end), []), limit)
            if leg is None:
                return None
            limit = leg.dep
            continue
        tt = timetables.get(step.timetable_key) if step.kind == "subway" else None
        departures = tt.by_day.get(dt) if tt else None
        if not departures:
            if not path.has_train:
                return None
            limit -= step.minutes + ride_wait(step, wait_factor)
            continue
        latest_dep = limit - step.minutes
        ok = [dep for dep, term in departures if dep <= latest_dep and terminal_reaches(term, step)]
        if not ok:
            return None
        limit = max(ok)
    return limit - walk_before


BUS_LAST_NOTE = "버스 막차 시각은 알 수 없어요. 돌아오는 막차를 꼭 확인하세요"
NO_TRAIN_BACK_NOTE = "그날 돌아오는 기차가 없어요"


def return_deadline(*, service_date: date, dt: DayType, lot: Lot, return_paths: list[TransitPath],
                    timetables: dict[tuple, Timetable], buffer_min: float,
                    wait_factor: float, trains: Trains | None = None) -> Deadline:
    """귀가 마감. return_paths는 도착지 → 주차한 곳의 경로 후보들 (빠른 순 아님).

    전철역은 지하철만 쓰는 경로, 기차역은 기차를 타는 경로, 버스 정류장은 가는 길을 뒤집은 경로다 (막차를 모른다).
    """
    notes: list[str] = []
    by_train = any(p.has_train for p in return_paths)

    def last(p: TransitPath, arrive_by: float = float("inf")) -> float | None:
        return last_departure_min(p, timetables, dt, trains=trains, arrive_by=arrive_by, wait_factor=wait_factor)

    lasts = [m for p in return_paths if (m := last(p)) is not None]
    # 경로 시간이 초 단위라 분 단위로 내린다 (보수적)
    last_train = at_minutes(service_date, math.floor(max(lasts))) if lasts else None
    if not return_paths:
        notes.append("도착지에서 역까지 지하철 경로를 찾지 못했어요")
    elif last_train is None:
        if by_train:
            notes.append(NO_TRAIN_BACK_NOTE)
        elif not any(p.subway_only for p in return_paths):
            notes.append(BUS_LAST_NOTE)
        else:
            notes.append("막차 시각표를 확인하지 못했어요")

    close_m = close_minutes(lot.hours, dt)
    lot_close = at_minutes(service_date, close_m) if close_m is not None else None
    by_close = None
    if lot_close is not None and by_train:
        # 기차는 드물어서 평균 시간으로 어림하지 않고, 주차장이 닫기 전에 닿는 마지막 열차를 찾는다
        back = [m for p in return_paths if (m := last(p, close_m - lot.walk_min)) is not None]
        if back:
            by_close = at_minutes(service_date, math.floor(max(back)))
        elif last_train is not None:
            return Deadline(None, last_train, lot_close, "none",
                            [f"주차장이 닫는 {lot_close:%H:%M} 전에 돌아오는 기차가 없어요"])
    elif lot_close is not None and return_paths:
        back_min = min(expected_min(p, wait_factor) for p in return_paths) + lot.walk_min
        by_close = lot_close - timedelta(minutes=back_min)
    if close_m is None and not lot.hours.is_24h and not _has_hours(lot, dt):
        notes.append("주차장 운영시간 정보가 없어요")

    candidates = [(t, k) for t, k in ((last_train, "last_train"), (by_close, "lot_close")) if t]
    if not candidates:
        return Deadline(None, last_train, lot_close, "none", notes)
    leave, kind = min(candidates)
    return Deadline(_floor5(leave - timedelta(minutes=buffer_min)), last_train, lot_close, kind, notes)


def drive_through_deadline(*, service_date: date, dt: DayType, lot: Lot, buffer_min: float) -> Deadline:
    """자가용으로 끝까지: 차가 도착지 주차장에 있어 막차는 상관없고 운영 종료만 본다."""
    close_m = close_minutes(lot.hours, dt)
    if close_m is None:
        if lot.hours.is_24h or _has_hours(lot, dt):  # 00:00–24:00도 24시간으로 본다
            return Deadline(None, None, None, "open", ["24시간 주차장이라 귀가 마감이 없어요"])
        return Deadline(None, None, None, "none", ["주차장 운영시간 정보가 없어요"])
    lot_close = at_minutes(service_date, close_m)
    leave = lot_close - timedelta(minutes=lot.walk_min + buffer_min)
    return Deadline(_floor5(leave), None, lot_close, "lot_close", [])


def _has_hours(lot: Lot, dt: DayType) -> bool:
    h = lot.hours
    return bool({DayType.WEEKDAY: h.weekday_close, DayType.SATURDAY: h.saturday_close,
                 DayType.HOLIDAY: h.holiday_close}[dt])


def _floor5(t: datetime) -> datetime:
    """화면 표시용으로 5분 단위 내림 (보수적)."""
    t = t.replace(second=0, microsecond=0)
    return t - timedelta(minutes=t.minute % 5)
