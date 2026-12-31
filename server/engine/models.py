"""경로 엔진 입출력 타입. 엔진은 이 타입만 주고받고 DB·외부 API를 모른다.

시간은 분(float 허용), 금액은 원(int), 거리는 m.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from .parking_status import ParkingStatus


def station_base(name: str) -> str:
    """'운정역' → '운정', '월롱(서영대학교)' → '월롱'. 역 이름 비교용."""
    name = re.sub(r"\(.*?\)", "", name).strip()
    return name[:-1] if name.endswith("역") and len(name) > 1 else name


@dataclass(frozen=True)
class Point:
    lat: float
    lng: float


class DayType(str, Enum):
    """주차장 운영시간과 지하철 시각표의 요일 구분."""

    WEEKDAY = "weekday"
    SATURDAY = "saturday"
    HOLIDAY = "holiday"  # 일요일·공휴일


@dataclass
class FeeRule:
    """주차 요금 규칙 (batch.models.FeeRule과 같은 의미). None이면 정보 없음."""

    is_free: bool | None = None
    basic_minutes: int | None = None
    basic_fee: int | None = None
    extra_unit_minutes: int | None = None
    extra_unit_fee: int | None = None
    daily_max_fee: int | None = None
    transfer_fee_note: str | None = None


@dataclass
class Hours:
    """운영시간 'HH:MM'. 종료가 '24:00'·'23:59'면 자정까지."""

    weekday_open: str | None = None
    weekday_close: str | None = None
    saturday_open: str | None = None
    saturday_close: str | None = None
    holiday_open: str | None = None
    holiday_close: str | None = None
    is_24h: bool = False


@dataclass
class Lot:
    """역에 매칭된 주차장 하나 (station_parking + parking_lots)."""

    lot_id: str
    name: str
    point: Point
    walk_m: float
    walk_min: float
    capacity: int | None = None
    lot_type: str | None = None  # 노상 | 노외 | 부설
    is_transfer_lot: bool = False
    fee: FeeRule = field(default_factory=FeeRule)
    hours: Hours = field(default_factory=Hours)
    reference_date: str | None = None  # 'YYYY-MM-DD'
    seoul_code: str | None = None  # 서울 실시간 주차장 코드 (있으면 주차 문구를 실시간으로 판단)

    @property
    def has_live(self) -> bool:
        return self.seoul_code is not None


@dataclass
class StationGroup:
    """같은 이름으로 가까이 붙어 있는 역들(노선별 행)을 한 후보로 묶은 것."""

    key: str
    name: str
    lines: list[str]
    point: Point
    lots: list[Lot]


@dataclass
class DriveLeg:
    distance_m: float
    duration_min: float
    toll: int


@dataclass
class TransitStep:
    """대중교통 경로의 한 구간."""

    kind: str  # walk | subway | bus | other (고속·시외버스, 기차 등)
    minutes: float
    name: str = ""  # 화면용 노선 이름 (예: '경의중앙선', '버스 7011')
    start: str = ""
    end: str = ""
    line: str = ""  # 지하철 표준 노선 이름 (engine.lines.canonical_line). 시각표를 찾는 데 쓴다
    stops: list[str] = field(default_factory=list)  # 출발역~도착역 정차역 이름
    interval_min: float | None = None  # 배차 간격 (모르면 None)
    bus_type: str = ""  # 버스 색 구분 (engine.buses.bus_class). 버스가 아니거나 모르면 빈 글자

    @property
    def timetable_key(self) -> tuple[str, str, str, str] | None:
        """(노선, 탑승역, 다음 정차역, 하차역). 지하철이 아니면 None.

        다음 정차역으로 방향을 정하고, 하차역으로 그 역까지 실제로 가는 열차만 남긴다.
        """
        if self.kind != "subway" or not self.line:
            return None
        nxt = self.stops[1] if len(self.stops) >= 2 else self.end
        return (self.line, station_base(self.start), station_base(nxt), station_base(self.end))

    def reversed(self) -> "TransitStep":
        """반대 방향 같은 구간 (귀가 경로를 가는 길에서 만들 때)."""
        return TransitStep(self.kind, self.minutes, self.name, self.end, self.start, self.line,
                           list(reversed(self.stops)), self.interval_min, self.bus_type)


@dataclass
class TransitPath:
    total_min: float
    fare: int  # 요금이 범위로 오면 높은 쪽 (비용을 적게 보이지 않게)
    steps: list[TransitStep]
    fare_min: int | None = None  # 요금이 범위로 왔을 때 낮은 쪽 (한 구간에 탈 수 있는 버스가 여럿이라 생김)

    @property
    def fare_range(self) -> tuple[int, int] | None:
        """요금이 탈 노선에 따라 다르면 (낮은 쪽, 높은 쪽)."""
        if self.fare_min is None or self.fare_min >= self.fare:
            return None
        return self.fare_min, self.fare

    @property
    def first_ride(self) -> TransitStep | None:
        return next((s for s in self.steps if s.kind != "walk"), None)

    @property
    def leading_walk_min(self) -> float:
        total = 0.0
        for s in self.steps:
            if s.kind != "walk":
                break
            total += s.minutes
        return total

    @property
    def subway_only(self) -> bool:
        return any(s.kind == "subway" for s in self.steps) and all(
            s.kind in ("walk", "subway") for s in self.steps)

    def reversed(self) -> "TransitPath":
        """반대 방향 경로 (구간 순서와 각 구간 방향을 뒤집는다). 요금·시간은 같다고 본다."""
        return TransitPath(self.total_min, self.fare, [s.reversed() for s in reversed(self.steps)], self.fare_min)


@dataclass
class Timetable:
    """한 역·한 방향의 출발 시각표. minutes는 그날 0시 기준 분 (자정 넘으면 1440 이상)."""

    key: tuple  # TransitStep.timetable_key
    by_day: dict[DayType, list[tuple[int, str]]]  # [(출발 분, 종착역 이름)]


@dataclass
class FeeEstimate:
    amount: int | None  # None이면 요금 정보 없음
    basis: str  # free | computed | daily_max | assumed_stay | transfer | unknown
    note: str = ""
    stay_min: float | None = None  # 시간으로 계산했으면 그 주차 시간


@dataclass
class Cost:
    fuel: int
    toll: int
    parking: FeeEstimate
    transit: int

    @property
    def total(self) -> int:
        return self.fuel + self.toll + self.transit + (self.parking.amount or 0)

    @property
    def complete(self) -> bool:
        return self.parking.amount is not None


@dataclass
class Deadline:
    """귀가 마감. leave_by가 None이면 계산 불가(막차·운영시간 정보 없음)."""

    leave_by: datetime | None
    last_train: datetime | None  # 도착지에서 막차로 갈 수 있는 마지막 출발 시각
    lot_close: datetime | None  # 주차장 운영 종료 시각 (24시간이면 None)
    limited_by: str  # last_train | lot_close | none
    notes: list[str] = field(default_factory=list)


@dataclass
class PlanB:
    kind: str  # same_station | next_station | drive_through
    label: str  # 화면 한 줄 (예: '같은 역 다른 주차장 · 탄현 제1')
    extra_min: float
    lot: Lot | None
    station: StationGroup | None
    deadline: Deadline | None
    parking_status: ParkingStatus | None = None  # 플랜 B 주차장에 도착할 때쯤 주차 상태


@dataclass
class Option:
    """후보 역 하나를 경유하는 결과 카드."""

    station: StationGroup
    lot: Lot
    drive: DriveLeg
    transit: TransitPath
    park_min: float
    transit_min: float  # 역에서 도착지까지, 대기 포함 (역 안 도보는 T_walk로 이미 셈)
    cost: Cost
    depart_at: datetime
    arrive_at: datetime
    first_wait_min: float = 0.0  # 첫 열차 대기 (transit_min에 포함)
    other_lots: list[Lot] = field(default_factory=list)  # 같은 역의 다른 주차장 (선호 순)
    deadline: Deadline | None = None
    plan_b: PlanB | None = None
    parking_status: ParkingStatus | None = None  # 대표 주차장 도착 때 주차 상태 문구
    warnings: list[str] = field(default_factory=list)

    @property
    def total_min(self) -> float:
        return self.drive.duration_min + self.park_min + self.lot.walk_min + self.transit_min


@dataclass
class Baseline:
    """비교 기준: 자가용으로 끝까지 / 대중교통만."""

    kind: str  # drive_through | transit_only
    total_min: float | None
    cost: int | None
    cost_complete: bool
    detail: str = ""
    # 경로 상세 (비교 기준을 눌렀을 때). 계산하지 못했으면 비어 있다
    cost_detail: Cost | None = None
    drive: DriveLeg | None = None  # 자가용으로 끝까지: 출발지 → 도착지 주차장
    lot: Lot | None = None  # 자가용으로 끝까지: 도착지 주차장 (없으면 도착지로 바로)
    park_min: float = 0.0
    transit: TransitPath | None = None  # 대중교통만: 고른 경로
    first_wait_min: float = 0.0  # 대중교통만: 첫 탑승 대기 (배차 간격 × wait_factor, total_min에 포함)
    deadline: Deadline | None = None  # 자가용으로 끝까지: 도착지 주차장 운영 종료 기준
    plan_b: PlanB | None = None  # 자가용으로 끝까지: 도착지 주차장이 차 있을 때 다른 주차장
    warnings: list[str] = field(default_factory=list)
