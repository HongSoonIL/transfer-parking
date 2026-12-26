"""배치에서 쓰는 레코드 타입. DB 테이블과 1:1로 대응한다."""

from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass
class Station:
    station_id: str  # 원천 데이터의 역번호
    name: str  # 역사명 (예: "운정중앙")
    line: str  # 노선명
    lat: float
    lng: float
    operator: str | None = None


@dataclass
class OperatingHours:
    """HH:MM 문자열. None이면 정보 없음. close가 "24:00"이면 24시간 운영."""

    weekday_open: str | None = None
    weekday_close: str | None = None
    saturday_open: str | None = None
    saturday_close: str | None = None
    holiday_open: str | None = None
    holiday_close: str | None = None

    @property
    def is_24h(self) -> bool:
        pairs = [
            (self.weekday_open, self.weekday_close),
            (self.saturday_open, self.saturday_close),
            (self.holiday_open, self.holiday_close),
        ]
        known = [p for p in pairs if p[0] and p[1]]
        return bool(known) and all(o == "00:00" and c == "24:00" for o, c in known)


@dataclass
class FeeRule:
    """요금 규칙. 금액은 원, 시간은 분. None이면 정보 없음."""

    is_free: bool | None = None
    basic_minutes: int | None = None
    basic_fee: int | None = None
    extra_unit_minutes: int | None = None
    extra_unit_fee: int | None = None
    daily_max_fee: int | None = None  # 1일 주차권 / 일 최대 요금
    monthly_pass_fee: int | None = None
    transfer_fee_note: str | None = None  # 환승주차장 데이터의 요금 원문


@dataclass
class ParkingLot:
    lot_id: str  # "{source}:{source_id}"
    source: str  # "national" | "seoul"
    source_id: str
    name: str
    lat: float
    lng: float
    capacity: int | None
    address: str | None
    fee: FeeRule = field(default_factory=FeeRule)
    hours: OperatingHours = field(default_factory=OperatingHours)
    reference_date: date | None = None  # 데이터 기준일 (상세 화면에 표시)
    seoul_code: str | None = None  # 서울 실시간 API의 PKLT_CD
    is_transfer_lot: bool = False
    lot_type: str | None = None  # 노상 | 노외 | 부설 (부설은 건물 이용자 전용일 수 있음)


@dataclass
class TransferLot:
    """국가철도공단 환승주차장 CSV 한 줄. 좌표가 없어 이름으로 주차장과 잇는다."""

    line: str
    station_name: str
    lot_name: str
    exit_no: str | None
    capacity: int | None
    fee_text: str | None
    operator: str | None
    weekday_hours: str | None = None  # 원문 (예: '00:00~23:59', '무인(24시간)')
    holiday_hours: str | None = None


@dataclass
class StationParking:
    station_id: str
    lot_id: str
    straight_m: float
    walk_m: float
    walk_min: float
    match_reason: str  # MATCH_WALK | MATCH_TRANSFER_LIST | MATCH_STATION_NAME (batch.matching)


@dataclass
class LiveSnapshot:
    seoul_code: str
    capacity: int | None
    occupied: int | None
    available: int | None
    observed_at: datetime  # 원천 데이터의 갱신 시각 (KST, naive)


@dataclass
class MatchOverride:
    """data/manual/match_overrides.csv 한 줄. 지도 검증에서 규칙으로 못 잡는 예외를 고친다."""

    action: str  # "include" | "exclude"
    station_name: str
    line: str
    lot_id: str
    note: str = ""
