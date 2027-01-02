"""경로 엔진 입출력 타입. 엔진은 이 타입만 주고받고 DB·외부 API를 모른다.

시간은 분(float 허용), 금액은 원(int), 거리는 m.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from .buses import INTERCITY
from .parking_status import ParkingStatus


def station_base(name: str) -> str:
    """'운정역' → '운정', '월롱(서영대학교)' → '월롱'. 역 이름 비교용."""
    name = re.sub(r"\(.*?\)", "", name).strip()
    return name[:-1] if name.endswith("역") and len(name) > 1 else name


# 환승 지점 종류 (StationGroup.kind)
SUBWAY = "subway"  # 전철역
RAIL = "rail"  # 기차역 (무궁화·ITX·KTX …)
BUS_STOP = "bus_stop"  # 광역·M·직행 버스 정류장
TERMINAL = "terminal"  # 시외·고속버스를 타는 곳

_STOP_SUFFIX = ("정류장", "정류소", "터미널", "환승센터")


def hub_label(name: str, kind: str = SUBWAY) -> str:
    """화면에 쓰는 환승 지점 이름: '월롱역', '서울역'(역을 두 번 붙이지 않는다), '신갈오거리 정류장', '안성종합버스터미널'."""
    if kind in (BUS_STOP, TERMINAL):
        return name if name.endswith(_STOP_SUFFIX) else f"{name} 정류장"
    return name if name.endswith("역") and len(name) > 1 else f"{name}역"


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
    """환승 지점 하나. 전철역은 같은 이름으로 가까이 붙어 있는 역들(노선별 행)을 한 후보로 묶은 것이다."""

    key: str
    name: str
    lines: list[str]  # 전철·기차는 노선(열차 종류), 버스 정류장은 타는 버스 이름
    point: Point
    lots: list[Lot]
    kind: str = SUBWAY
    has_riders: bool = True  # 이름이 승차 인원 자료(지하철역)와 같은 곳을 가리키는지. 버스 정류장은 이름만 같을 수 있어 False

    @property
    def label(self) -> str:
        return hub_label(self.name, self.kind)

    @property
    def is_bus(self) -> bool:
        return self.kind in (BUS_STOP, TERMINAL)


@dataclass
class DriveLeg:
    distance_m: float
    duration_min: float
    toll: int


@dataclass
class TransitStep:
    """대중교통 경로의 한 구간."""

    kind: str  # walk | subway | bus | train | other (항공 등 다루지 않는 것)
    minutes: float
    name: str = ""  # 화면용 노선 이름 (예: '경의중앙선', '버스 7011', '무궁화호 1172')
    start: str = ""
    end: str = ""
    line: str = ""  # 지하철 표준 노선 이름 (engine.lines.canonical_line). 시각표를 찾는 데 쓴다
    stops: list[str] = field(default_factory=list)  # 출발역~도착역 정차역 이름
    interval_min: float | None = None  # 배차 간격 (모르면 None)
    bus_type: str = ""  # 버스 색 구분 (engine.buses.bus_class). 버스가 아니거나 모르면 빈 글자
    wait_min: float | None = None  # 타기 전 대기를 알거나 정해 둔 경우 (기차 시각표, 광역급 버스 초기값, 첫차를 기다리는 시간). 없으면 배차 간격으로 계산
    vehicles: list[str] = field(default_factory=list)  # 이 구간에 탈 수 있는 버스 이름 전부 (name에는 세 개까지만)
    start_point: Point | None = None  # 타는 곳 좌표 (버스 정류장을 환승 지점으로 쓸 때)
    depart_min: float | None = None  # 기차가 떠나는 시각 (그날 0시 기준 분)
    arrive_min: float | None = None  # 기차가 닿는 시각
    fare: int | None = None  # 이 구간만 따로 내는 요금 (기차·고속버스). 경로 요금에 들어 있다

    @property
    def timetable_key(self) -> tuple[str, str, str, str] | None:
        """(노선, 탑승역, 다음 정차역, 하차역). 지하철이 아니면 None.

        다음 정차역으로 방향을 정하고, 하차역으로 그 역까지 실제로 가는 열차만 남긴다.
        """
        if self.kind != "subway" or not self.line:
            return None
        nxt = self.stops[1] if len(self.stops) >= 2 else self.end
        return (self.line, station_base(self.start), station_base(nxt), station_base(self.end))

    @property
    def ride_labels(self) -> list[str]:
        """환승 지점 카드의 노선 자리에 적는 것: 열차 종류('무궁화호'), '고속버스'·'시외버스', 버스 번호(세 개까지)."""
        if self.kind == "train":
            return [self.line]
        if self.bus_type == INTERCITY:
            return self.name.split()[:1]
        return self.vehicles[:3]

    def reversed(self) -> "TransitStep":
        """반대 방향 같은 구간 (귀가 경로를 가는 길에서 만들 때). 시각·배차·대기는 돌아올 때와 달라 비운다."""
        return TransitStep(self.kind, self.minutes, self.name, self.end, self.start, self.line,
                           list(reversed(self.stops)), bus_type=self.bus_type, vehicles=list(self.vehicles),
                           fare=self.fare)


@dataclass
class TransitPath:
    total_min: float
    fare: int  # 요금이 범위로 오면 높은 쪽 (비용을 적게 보이지 않게)
    steps: list[TransitStep]
    fare_min: int | None = None  # 요금이 범위로 왔을 때 낮은 쪽 (한 구간에 탈 수 있는 버스가 여럿이라 생김)
    unknown_fare: str = ""  # 요금을 몰라 fare에서 빠진 것 ('시외버스'). 비어 있으면 fare가 전부다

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

    @property
    def has_train(self) -> bool:
        return any(s.kind == "train" for s in self.steps)

    def reversed(self) -> "TransitPath":
        """반대 방향 경로 (구간 순서와 각 구간 방향을 뒤집는다). 요금·시간은 같다고 본다."""
        return TransitPath(self.total_min, self.fare, [s.reversed() for s in reversed(self.steps)], self.fare_min,
                           self.unknown_fare)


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
    transit_unknown: str = ""  # 요금을 몰라 transit에서 빠진 것 ('시외버스')

    @property
    def total(self) -> int:
        return self.fuel + self.toll + self.transit + (self.parking.amount or 0)

    @property
    def missing(self) -> list[str]:
        """몰라서 합계에서 빠진 항목 이름. 비어 있으면 합계가 전부다."""
        out = [] if self.parking.amount is not None else ["주차비"]
        return out + ([f"{self.transit_unknown} 요금"] if self.transit_unknown else [])

    @property
    def complete(self) -> bool:
        return not self.missing


@dataclass
class Deadline:
    """귀가 마감. leave_by가 None이면 계산 불가(막차·운영시간 정보 없음)이거나, limited_by가 open이면 마감이 없는 것."""

    leave_by: datetime | None
    last_train: datetime | None  # 도착지에서 막차로 갈 수 있는 마지막 출발 시각
    lot_close: datetime | None  # 주차장 운영 종료 시각 (24시간이면 None)
    limited_by: str  # last_train | lot_close | none | open(24시간 주차장에 두고 운전해서 돌아온다)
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
    move_min: float = 0.0  # 지금 주차장에서 그곳까지 운전 시간 (언제 닿는지)


@dataclass
class Option:
    """환승 지점 하나를 경유하는 결과 카드."""

    station: StationGroup
    lot: Lot
    drive: DriveLeg
    transit: TransitPath
    park_min: float
    transit_min: float  # 역에서 도착지까지, 대기 포함 (역 안 도보는 T_walk로 이미 셈)
    cost: Cost
    depart_at: datetime
    arrive_at: datetime  # 화면의 '총 N분'과 맞게 분으로 반올림한 도착 시각 (service.present.arrival)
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
    no_ride: bool = False  # 대중교통만: 경로는 있지만 막차가 끊겨 탈 수 없다
