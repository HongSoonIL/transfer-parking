"""경로 계획: 환승 지점 후보 → 구간별 시간·비용 → 순위 → 플랜 B → 귀가 마감 (PRD 계산 로직).

엔진(순수 함수)을 순서대로 부르고, 필요한 외부 데이터는 Gateway, DB 데이터는 Repo에서 받는다.
CLI(cli.plan)와 POST /plans가 같이 쓴다. 대중교통 경로는 카카오 대중교통(보조 TMAP, service/gateway.py),
지하철 시각표는 DB(TAGO 배치), 기차는 코레일 시각표(DB, service/rail_routes.py)에서 받는다.
환승 지점은 전철역, 기차역, 광역급 버스 정류장, 시외·고속버스 터미널이다 (engine/models.py StationGroup.kind).
'자리 없어요'(F8, POST /plans/{id}/replan)는 계획 때 받은 경로를 다시 쓰고 대중교통 API를 부르지 않는다.
"""

import logging
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import TypeVar

import config
from adapters.http import ExternalApiError, NoRouteError, QuotaExceededError
from engine import fees, hubs, parking_status, ranking
from engine.candidates import ordered_lots, select_candidates
from engine.deadline import Trains, drive_through_deadline, return_deadline
from engine.hubs import BoardingStop, distance_m
from engine.models import (
    RAIL, SUBWAY, Baseline, DayType, Deadline, DriveLeg, Lot, Option, PlanB, Point, StationGroup, Timetable,
    TransitPath, TransitStep, station_base,
)
from engine.ranking import Replacement
from engine.timeutil import at_minutes, day_type, minutes_of, until_open
from engine.transit import (
    NoRideLeft, Outbound, ServiceDays, WaitRules, bus_wait, expected_min, outbound, ride_wait, starts_here, with_waits,
)

from .gateway import Gateway
from .present import arrival, duration_text
from .rail_routes import RailRoutes

log = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass
class PlanRequest:
    origin: Point
    dest: Point
    origin_label: str = ""
    dest_label: str = ""
    depart_at: datetime | None = None  # None이면 지금 출발 (실시간 교통)
    return_at: datetime | None = None  # 귀가 예정 시각 (도착지에서 떠나는 시각)
    stay_min: float | None = None  # 도착지에서 머무는 시간. return_at과 함께 쓰지 않는다 (있으면 return_at이 먼저)
    km_per_l: float = config.DEFAULT_KM_PER_L
    fuel: str = config.DEFAULT_FUEL
    order: str = ranking.FAST
    holiday: bool = False  # 공휴일이면 True (일요일 시각표·운영시간을 쓴다)


@dataclass
class PlanResult:
    request: PlanRequest
    depart_at: datetime
    day_type: DayType
    fuel_price: float
    fuel_region: str
    options: list[Option]
    drive_baseline: Baseline | None
    transit_baseline: Baseline | None
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (환승 지점 이름, 이유)
    no_ride: list[str] = field(default_factory=list)  # 막차가 끊겨 탈 수 있는 것이 없어 뺀 전철역 (engine.transit.with_waits)
    dominated: list[str] = field(default_factory=list)  # 자가용보다 비싸고 이점이 적어 뺀 곳 (ranking.dominated_by_drive)
    evaluated: list[Option] = field(default_factory=list)  # 정밀 계산한 후보 전체 (검증용)
    quota_exceeded: bool = False  # 대중교통 일일 한도(카카오·TMAP 모두)에 걸려 일부(또는 전부)를 계산하지 못함
    notices: list[str] = field(default_factory=list)  # 결과 전체에 대한 안내


@dataclass
class Replan:
    """'자리 없어요' 결과 (F8). switch가 None이면 더 안내할 주차장이 없다."""

    switch: PlanB | None  # 이번에 바꾼 곳: 종류·추가 시간·귀가 마감
    option: Option | None  # 역 경유면 그 역 후보(주차장을 바꾼 사본, 마감·다음 플랜 B 포함). 자가용이면 None
    plan_b: PlanB | None  # 바꾼 곳도 차 있을 때의 다음 플랜 B
    full_lot_ids: list[str]


QUOTA_NOTICE = ("오늘 대중교통 조회 한도(카카오·TMAP)를 다 썼어요. 최근에 같은 조건으로 찾은 경로만 계산했고, "
                "나머지 역은 빠졌어요. 내일 다시 검색해 주세요. 플랜 B 전환은 새 조회 없이 돼요.")
QUOTA_SKIP = "대중교통 조회 한도 초과"
NO_RIDE = "막차가 끊겨 탈 수 있는 전철·버스가 없어요"
EXPRESS_QUOTA_NOTICE = "오늘 고속버스 조회 한도를 다 써서 고속버스는 빼고 찾았어요."
BUS_WAIT_NOTE = "버스 배차 간격을 몰라 버스 대기 시간은 빼고 계산했어요"
CITY_BUS_WAIT_NOTE = "시내·마을버스는 배차 간격을 몰라 대기 시간을 빼고 계산했어요"
SEAT_NOTE = "기차는 좌석이 있는지 먼저 확인하고 예매하세요"


def fare_range_note(path: TransitPath) -> str | None:
    """요금이 탈 버스에 따라 다를 때 (카카오 대중교통). 요금은 높은 쪽으로 계산한다."""
    r = path.fare_range
    return f"대중교통 요금이 탈 버스에 따라 {r[0]:,}~{r[1]:,}원이라 높은 쪽으로 계산했어요" if r else None


def bus_wait_notes(path: TransitPath) -> list[str]:
    """버스 대기를 어떻게 계산했는지: 광역급은 정해 둔 값을 더했고, 시내·마을버스는 뺐다."""
    buses = [s for s in path.steps if s.kind == "bus"]
    guessed = [s for s in buses if s.wait_min is not None]
    notes = []
    if guessed:
        waits = "·".join(dict.fromkeys(duration_text(s.wait_min) for s in guessed))
        notes.append(f"버스 대기는 {waits}으로 어림했어요. 타기 전에 실제 도착 시각을 확인하세요")
    if len(buses) > len(guessed):
        notes.append(CITY_BUS_WAIT_NOTE if guessed else BUS_WAIT_NOTE)
    return notes


class Planner:
    WAITS = WaitRules(
        factor=config.TRANSIT_WAIT_FACTOR, max_wait=config.OFF_HOURS_MAX_WAIT_MIN,
        subway_interval=config.SUBWAY_DEFAULT_INTERVAL_MIN, subway_hours=config.SUBWAY_HOURS,
        express_bus=config.EXPRESS_BUS_WAIT_MIN, intercity_bus=config.INTERCITY_BUS_WAIT_MIN,
        bus_floor=config.BUS_WAIT_FLOOR_MIN, bus_hours=config.BUS_HOURS, intercity_hours=config.INTERCITY_BUS_HOURS)
    TH = parking_status.Thresholds(
        relaxed_ratio=config.PARKING_RELAXED_RATIO, crowded_ratio=config.PARKING_CROWDED_RATIO,
        live_fresh_min=config.PARKING_LIVE_FRESH_MIN, live_lookahead_min=config.PARKING_LIVE_LOOKAHEAD_MIN,
        riders_per_space_relaxed=config.PARKING_RIDERS_PER_SPACE_RELAXED,
        riders_per_space_crowded=config.PARKING_RIDERS_PER_SPACE_CROWDED)

    def __init__(self, repo, gateway: Gateway, *, now: datetime | None = None):
        self.repo = repo
        self.gw = gateway
        self.now = now or datetime.now()
        self._outbound_paths: dict[str, list[TransitPath]] = {}  # 환승 지점 → 도착지 (대중교통 API 결과)
        self._return_paths: dict[str, list[TransitPath]] = {}
        self._return_trains: dict[str, Trains] = {}  # 기차역: 돌아오는 날의 기차들
        self._return_errors: dict[str, str] = {}
        self.rail: RailRoutes | None = None  # 기차 시각표가 없으면 None
        self._timetables: dict[tuple, Timetable | None] = {}
        self._drives: dict[tuple, DriveLeg] = {}  # 같은 구간 운전을 두 번 부르지 않는다
        self.dest_lots: list[Lot] = []  # 도착지 주차장 (선호 순). 자가용으로 끝까지·플랜 B ③
        self.quota_hit = False
        self.notices: list[str] = []
        self.result: PlanResult | None = None

    # ---------- 진입점 ----------
    def plan(self, req: PlanRequest) -> PlanResult:
        depart = req.depart_at or self.now
        # 미래 출발 API는 지금보다 뒤 시각만 받는다. 곧 출발이면 실시간 경로를 쓴다.
        self.drive_at = depart if req.depart_at and depart > self.now + timedelta(minutes=5) else None
        self.req, self.depart = req, depart
        self.service_date: date = self._service_date()
        self.days, self.out_days = self._service_days(self.service_date), self._service_days(depart.date())
        self.dt, self.out_dt = self.days[1], self.out_days[1]
        self.fuel_price, fuel_region = self._fuel_price()

        groups = self.repo.station_groups(req.origin, config.CANDIDATE_RADIUS_M)
        cands = select_candidates(req.origin, req.dest, groups, radius_m=config.CANDIDATE_RADIUS_M,
                                  limit=config.CANDIDATE_PRECISE_LIMIT,
                                  min_from_origin_m=config.HUB_MIN_FROM_ORIGIN_M, behind_ok_m=config.HUB_BEHIND_OK_M)
        (drive_base, self.dest_lot), (direct, direct_error), express, *stations = self._together([
            self._drive_baseline, self._direct_paths, self._express_paths,
            *(lambda g=g: self._station_option(g) for g in cands)])
        options = [o for o in stations if isinstance(o, Option)]
        skipped = [o for o in stations if isinstance(o, tuple)]
        no_ride = [g.label for g, o in zip(cands, stations) if o is None]

        # 버스 정류장은 위에서 받은 경로에서 찾고, 기차역은 위 결과보다 한참 느린 곳을 미리 거른다
        rail_groups = self._rail_groups(groups)
        start = minutes_of(depart, depart.date())
        paths = self._with_waits([*direct, *express], start)
        known = [drive_base.total_min] if drive_base.total_min is not None else []
        known += [expected_min(p, config.TRANSIT_WAIT_FACTOR) for p in paths]
        within = min(known, default=float("inf")) + config.HUB_MAX_EXTRA_MIN
        options += self._extra_options([*self._bus_hubs([*direct, *self._seen_paths()], self._from_stop),
                                        *self._bus_hubs(express, self._rest_of_express),
                                        *self._rail_hubs(rail_groups, start, within)])
        transit_base = self._transit_baseline(paths, direct_error, rail_groups, start)
        if transit_base.total_min is None and (direct or express):
            transit_base.detail, transit_base.no_ride = NO_RIDE, True

        ranked = ranking.rank(options, req.order, drive_base, config.CANDIDATE_SHOW_LIMIT)
        dominated = list(dict.fromkeys(o.station.label for o in options if ranking.dominated_by_drive(o, drive_base)))
        self._together([lambda o=o: self._finish(o) for o in ranked])
        for o, plan_b in zip(ranked, self._together([lambda o=o: self._plan_b(o, ranked) for o in ranked])):
            o.plan_b = plan_b

        self.result = PlanResult(req, depart, self.dt, self.fuel_price, fuel_region, ranked,
                                 drive_base, transit_base, skipped, no_ride, dominated, options,
                                 quota_exceeded=self.quota_hit,
                                 notices=([QUOTA_NOTICE] if self.quota_hit else []) + self.notices)
        return self.result

    @staticmethod
    def _together(jobs: Iterable[Callable[[], T]]) -> list[T]:
        """외부 조회가 든 계산들을 동시에 돌린다 (결과는 준 순서대로). 걸리는 시간이 거의 다 응답을 기다리는 시간이다."""
        with ThreadPoolExecutor(config.SEARCH_WORKERS) as pool:
            return [f.result() for f in [pool.submit(job) for job in jobs]]

    def _fuel_price(self) -> tuple[float, str]:
        """(리터당 유가, 지역). 유가를 못 불러와도 검색은 되게 정해 둔 값으로 계산하고 알린다."""
        try:
            return self.gw.fuel_price(self.repo.nearest_address(self.req.origin), self.req.fuel)
        except ExternalApiError as e:
            log.warning("유가 조회 실패: %s", e)
            price = config.FUEL_PRICE_FALLBACK[self.req.fuel]
            self.notices.append(f"유가를 불러오지 못해 리터당 {price:,}원으로 어림해 계산했어요.")
            return price, "어림값"

    # ---------- 후보 하나 ----------
    def _station_option(self, g: StationGroup) -> Option | tuple[str, str] | None:
        """전철역 후보. 계산하지 못하면 (이름, 이유), 막차가 끊겨 탈 수 있는 것이 없으면 None."""
        try:
            return self._option(g, lambda at: self._from_station(g, at))
        except NoRideLeft:
            return None
        except QuotaExceededError:
            self.quota_hit = True
            return g.label, QUOTA_SKIP
        except ExternalApiError as e:
            return g.label, str(e)

    def _finish(self, o: Option) -> None:
        """보여줄 후보에만: 귀가 마감, 주차 상태."""
        o.deadline = self._deadline(o.station, o.lot)
        o.warnings += self._deadline_warnings(o.deadline, o.arrive_at)
        o.parking_status = self._parking_status(o.lot, o.station, self._parked_at(o))

    def _drive(self, a: Point, b: Point, at: datetime | None) -> DriveLeg:
        if (a, b, at) not in self._drives:
            self._drives[(a, b, at)] = self.gw.drive(a, b, at)
        return self._drives[(a, b, at)]

    def _lots(self, g: StationGroup) -> list[Lot]:
        """g에서 먼저 안내할 주차장 순서 (첫째가 대표 주차장)."""
        rough_stay = self._parked_min(self.depart, 0, 0)
        return ordered_lots(g, lambda l: self._fee(l, rough_stay).amount, min_capacity=config.LOT_MIN_CAPACITY)

    def _parked_min(self, parked_at: datetime, to_dest_min: float, back_min: float) -> float | None:
        """주차장에 차를 두는 시간. to_dest_min·back_min은 주차장 도착 → 도착지, 도착지 → 주차장 시간.

        머무는 시간이 있으면 가는 시간 + 머무는 시간 + 오는 시간 (역 주차장이면 대중교통 왕복이 들어간다).
        """
        if self.req.return_at:
            return max((self.req.return_at - parked_at).total_seconds() / 60 + back_min, 0)
        if self.req.stay_min is not None:
            return to_dest_min + self.req.stay_min + back_min
        return None

    def _fee(self, lot: Lot, stay_min: float | None):
        return fees.parking_fee(lot.fee, stay_min, config.ASSUMED_STAY_MIN)

    def _option(self, g: StationGroup, find_outbound: Callable[[float], Outbound]) -> Option:
        """g의 대표 주차장에 대고 갈아타는 결과 카드. find_outbound(분): 그 시각에 환승 지점에 닿았을 때 도착지까지."""
        req = self.req
        lots = self._lots(g)
        lot = lots[0]
        drive = self._drive(req.origin, lot.point, self.drive_at)
        parked_at = self.depart + timedelta(minutes=drive.duration_min)
        out = find_outbound(self._at_hub(parked_at, lot))
        path, transit_min = out.path, out.minutes
        arrive = arrival(self.depart, drive.duration_min + config.PARK_MIN + lot.walk_min + transit_min)
        back = transit_min + lot.walk_min  # 오는 길은 가는 길과 같다고 본다
        parking = self._fee(lot, self._parked_min(parked_at, config.PARK_MIN + back, back))
        cost = fees.total_cost(drive_m=drive.distance_m, toll=drive.toll, km_per_l=req.km_per_l,
                               fuel_price=self.fuel_price, parking=parking, transit_fare=path.fare,
                               transit_unknown=path.unknown_fare)
        opt = Option(station=_with_rides(g, path), lot=lot, drive=drive, transit=path, park_min=config.PARK_MIN,
                     transit_min=transit_min, first_wait_min=out.first_wait, cost=cost,
                     depart_at=self.depart, arrive_at=arrive, other_lots=lots[1:])
        if lot.lot_type == "부설":
            opt.warnings.append("부설주차장이라 건물 이용자만 댈 수 있을 수 있어요")
        if parking.amount is None:
            opt.warnings.append("주차 요금 정보가 없어 비용에서 뺐어요")
        opt.warnings += self._path_notes(path)
        first = path.first_ride
        if g.kind == SUBWAY and first and not self._starts_at(g, first):
            opt.warnings.append(f"이 역이 아니라 {first.start}에서 {first.name}을 타는 경로예요")
        return opt

    @staticmethod
    def _starts_at(g: StationGroup, first: TransitStep) -> bool:
        """이 역에서 바로 타는지. 역 이름이 바뀐 곳(운동장.송담대 → 용인중앙시장)은 이름이 달라도 같은 자리의 전철이다."""
        if station_base(first.start) == station_base(g.name):
            return True
        return (first.kind == "subway" and first.start_point is not None
                and distance_m(first.start_point, g.point) <= config.STATION_GROUP_RADIUS_M)

    def _at_hub(self, parked_at: datetime, lot: Lot) -> float:
        """주차장에 parked_at에 닿으면 몇 시에 환승 지점에 서 있는지 (출발일 0시 기준 분)."""
        return minutes_of(parked_at, self.depart.date()) + config.PARK_MIN + lot.walk_min

    def _path_notes(self, path: TransitPath) -> list[str]:
        """대중교통 경로를 어떻게 계산했는지 알려 주는 문구 (후보와 '대중교통만'이 함께 쓴다)."""
        notes = bus_wait_notes(path)
        if path.has_train:
            basis = self.rail.data.basis if self.rail else None
            notes.append("코레일 시각표" + (f"({basis:%Y-%m-%d} 기준)" if basis else "") + "로 계산했어요. " + SEAT_NOTE)
        if path.unknown_fare:
            notes.append(f"{path.unknown_fare} 요금은 알 수 없어 비용에서 뺐어요")
        if note := fare_range_note(path):
            notes.append(note)
        return notes

    def _find_transit(self, start: Point, at_min: float) -> list[TransitPath]:
        """start → 도착지 대중교통 (at_min: 출발일 0시 기준 분)."""
        return self.gw.transit(start, self.req.dest, at_minutes(self.depart.date(), at_min), day=self.out_dt)

    def _from_station(self, g: StationGroup, at_min: float) -> Outbound:
        paths = self._outbound_paths[g.key] = self._find_transit(g.point, at_min)
        return self._best_outbound(paths, g.name, at_min)

    # ---------- 전철역 말고 다른 환승 지점 ----------
    @staticmethod
    def _rough_drive(straight_m: float) -> float:
        """직선거리로 어림한 운전 시간 (어느 곳을 정밀 계산할지 고를 때만 쓴다)."""
        return straight_m * config.SHORT_DRIVE_DETOUR / config.ROUGH_DRIVE_M_PER_MIN

    def _extra_options(self, found: list[tuple[StationGroup, Callable[[float], Outbound]]]) -> list[Option]:
        """덤으로 찾은 환승 지점들. 계산하지 못한 곳은 이유를 알리지 않고 뺀다 (전철역 후보와 달리 찾아 본 곳일 뿐이다)."""
        def one(g: StationGroup, find_outbound: Callable[[float], Outbound]) -> Option | None:
            try:
                return self._option(g, find_outbound)
            except QuotaExceededError:
                self.quota_hit = True
            except (ExternalApiError, NoRideLeft) as e:
                log.info("환승 지점 %s 제외: %s", g.label, e)
            return None

        return [o for o in self._together([lambda f=f: one(*f) for f in found]) if o is not None]

    def _seen_paths(self) -> list[TransitPath]:
        """후보 전철역 → 도착지로 받은 경로들 (역 순서는 이름순으로 고정해 결과가 매번 같게 한다)."""
        return [p for _, paths in sorted(self._outbound_paths.items()) for p in paths]

    def _bus_hubs(self, paths: list[TransitPath], find: Callable[[StationGroup, BoardingStop, float], Outbound]):
        """광역급 버스 정류장과 시외·고속버스 터미널. 이미 받은 경로에 나온 승차 정류장에서 찾는다 (새로 조회하지 않는다)."""
        stops = hubs.boarding_stops(paths, min_ride_min=config.BUS_HUB_MIN_RIDE_MIN,
                                    same_stop_m=config.BUS_HUB_SAME_STOP_M)
        out, used = [], set()
        for s in hubs.rank_stops(self.req.origin, self.req.dest, stops, radius_m=config.CANDIDATE_RADIUS_M,
                                 min_from_origin_m=config.HUB_MIN_FROM_ORIGIN_M,
                                 behind_ok_m=config.HUB_BEHIND_OK_M, drive_min=self._rough_drive,
                                 wait_of=lambda step: bus_wait(step, self.WAITS) or 0):
            lots = hubs.good_lots(self.repo.lots_near(s.point, config.MATCH_WALK_LIMIT_M),
                                  min_capacity=config.LOT_MIN_CAPACITY)
            ids = frozenset(l.lot_id for l in lots)
            if not lots or ids in used:  # 주차장이 똑같은 옆 정류장은 하나만 본다
                continue
            used.add(ids)
            g = StationGroup(f"bus:{s.name}:{s.point.lat:.4f},{s.point.lng:.4f}", s.name, [], s.point,
                             hubs.no_transfer_discount(lots), s.kind, has_riders=False)
            out.append((g, lambda at, g=g, s=s: find(g, s, at)))
            if len(out) >= config.HUB_PRECISE_LIMIT:
                break
        return out

    def _from_stop(self, g: StationGroup, s: BoardingStop, at_min: float) -> Outbound:
        """정류장 → 도착지를 다시 조회해 그 정류장에서 바로 타는 경로만 쓴다. 없으면 정류장을 찾은 경로의 뒷부분."""
        try:
            paths = [p for p in self._find_transit(g.point, at_min)
                     if hubs.boards_at(p, s.name, s.point, near_m=config.BUS_HUB_SAME_STOP_M,
                                       min_ride_min=config.BUS_HUB_MIN_RIDE_MIN)]
        except NoRouteError:
            paths = []
        out = self._best_outbound(paths or [s.rest], g.name, at_min)
        self._outbound_paths[g.key] = [out.path]
        return out

    def _rest_of_express(self, g: StationGroup, s: BoardingStop, at_min: float) -> Outbound:
        self._outbound_paths[g.key] = [s.rest]
        return self._best_outbound([s.rest], g.name, at_min)

    def _express_paths(self) -> list[TransitPath]:
        """출발지 → 도착지 중 고속버스를 타는 경로. 먼 거리에서만, 밤늦게는 빼고 찾는다 (TMAP 무료 하루 10건)."""
        if distance_m(self.req.origin, self.req.dest) < config.EXPRESS_BUS_MIN_DISTANCE_M:
            return []
        closed = until_open(minutes_of(self.depart, self.depart.date()), config.INTERCITY_BUS_HOURS)
        if closed is not None and closed > config.RAIL_MAX_WAIT_MIN:  # 터미널까지 가는 시간을 더해도 첫차가 멀었다
            return []
        try:
            return self.gw.express_bus(self.req.origin, self.req.dest, self.depart)
        except QuotaExceededError:
            self.notices.append(EXPRESS_QUOTA_NOTICE)
        except ExternalApiError as e:
            log.info("고속버스 경로 없음: %s", e)
        return []

    def _weekday(self, d: date) -> int:
        return 6 if self.req.holiday else d.weekday()

    def _service_days(self, d: date) -> ServiceDays:
        """시각표를 볼 전날·그날·다음 날. 공휴일은 그날만 안다 (앱에서 고른다)."""
        return (day_type(d - timedelta(days=1)), DayType.HOLIDAY if self.req.holiday else day_type(d),
                day_type(d + timedelta(days=1)))

    def _rail_groups(self, subway: list[StationGroup]) -> list[StationGroup]:
        """출발지 근처 기차역들 (주차장을 모르는 역 포함)."""
        data = self.repo.rail_data()
        if data is None:
            return []
        self.rail = RailRoutes(data, self.req.dest, weekday=self._weekday(self.depart.date()),
                               weekday_back=self._weekday(self.service_date), find=self._find_transit,
                               best=self._best_outbound)
        return hubs.with_subway_lots(self.repo.rail_groups(self.req.origin, config.CANDIDATE_RADIUS_M), subway,
                                     config.STATION_GROUP_RADIUS_M)

    def _rail_hubs(self, groups: list[StationGroup], start: float, within: float):
        """기차역. 어림으로 고른 몇 곳의 운전 시간을 먼저 정확히 보고, 그 시각에 탈 수 있는 열차로 다시 고른다."""
        if self.rail is None or self.quota_hit:
            return []
        origin = self.req.origin
        lots = {g.name: self._lots(g)[0] for g in groups if g.lots}
        rough = self.rail.hubs(
            origin, [g for g in groups if g.lots], start,
            lambda g: self._rough_drive(distance_m(origin, g.point)) + config.PARK_MIN + lots[g.name].walk_min,
            radius_m=config.CANDIDATE_RADIUS_M, limit=config.RAIL_DRIVE_LIMIT,
            min_from_origin_m=config.HUB_MIN_FROM_ORIGIN_M, within_min=within)

        def reach(g: StationGroup) -> float | None:
            try:
                return self._drive(origin, lots[g.name].point, self.drive_at).duration_min
            except ExternalApiError:
                return None

        near = [h.group for h in rough]
        drives = {g.name: m for g, m in zip(near, self._together([lambda g=g: reach(g) for g in near])) if m is not None}
        found = self.rail.hubs(origin, [g for g in near if g.name in drives], start,
                               lambda g: drives[g.name] + config.PARK_MIN + lots[g.name].walk_min,
                               radius_m=config.CANDIDATE_RADIUS_M, limit=config.HUB_PRECISE_LIMIT, within_min=within)
        return [(h.group, lambda at, g=h.group: self._from_rail(g, at)) for h in found]

    def _from_rail(self, g: StationGroup, at_min: float, *, known_only: bool = False) -> Outbound:
        out = self.rail.outbound(g.name, at_min, known_only=known_only)
        if out is None:
            raise NoRideLeft(g.name)
        return out

    def _retimed(self, o: Option, parked_at: datetime) -> Option:
        """주차장에 parked_at에 닿았을 때의 o. 기차는 몇 분 차이로 탈 열차가 달라져 다시 고른다.
        다른 것은 막차가 끊기지 않았는지만 보고 그대로 둔다. 탈 수 있는 것이 없으면 NoRideLeft."""
        at = self._at_hub(parked_at, o.lot)
        if o.station.kind != RAIL:
            self._best_outbound([o.transit], o.station.name, at)
            return o
        out = self._from_rail(o.station, at, known_only=True)
        return replace(o, station=_with_rides(o.station, out.path), transit=out.path, transit_min=out.minutes,
                       first_wait_min=out.first_wait)

    def _timetable(self, step) -> Timetable | None:
        k = step.timetable_key
        if k not in self._timetables:
            self._timetables[k] = self.gw.timetable(k, step.minutes)
        return self._timetables[k]

    def _tables_for(self, paths: list[TransitPath]) -> dict[tuple, Timetable]:
        """경로들의 지하철 구간 시각표 (DB에서 읽어 외부 호출이 없다)."""
        tables = {}
        for p in paths:
            for s in p.steps:
                if (k := s.timetable_key) is not None and (tt := self._timetable(s)) is not None:
                    tables[k] = tt
        return tables

    def _with_waits(self, paths: list[TransitPath], start: float) -> list[TransitPath]:
        """start(출발일 0시 기준 분)에 나설 때의 대기를 넣은 경로들. 막차가 끊겨 탈 수 없는 경로는 뺀다."""
        tables = self._tables_for(paths)
        timed = [with_waits(p, start, tables, self.out_days, self.WAITS) for p in paths]
        return [p for p in timed if p is not None]

    def _best_outbound(self, paths: list[TransitPath], station_name: str, at_station_min: float) -> Outbound:
        """at_station_min에 환승 지점에 서 있을 때 도착지까지 가장 빠른 길. 탈 수 있는 것이 없으면 NoRideLeft."""
        tables = self._tables_for(paths)
        outs = []
        for p in paths:
            # 이 역에서 바로 타면 앞쪽 도보는 주차장 → 역 도보로 이미 셌다 (engine.transit.outbound)
            lead = p.leading_walk_min if starts_here(p, station_name) else 0
            timed = with_waits(p, at_station_min - lead, tables, self.out_days, self.WAITS)
            if timed is not None:
                outs.append(outbound(timed, station_name, at_station_min, tables, self.out_days, self.WAITS.factor))
        if not outs:
            raise NoRideLeft(station_name)
        return min(outs, key=lambda o: (self._for_choosing(o.path, o.minutes), o.path.fare))

    @staticmethod
    def _for_choosing(path: TransitPath, minutes: float) -> float:
        """경로끼리 비교할 때만 쓰는 시간. 대기를 몰라 빼고 계산한 시내·마을버스는 그만큼 늘 빨라 보여서,
        버스마다 조금 더해 준다 (역 앞에 내려 바로 탈 전철이 있는데 마을버스를 고르지 않게). 화면의 시간은 그대로다."""
        return minutes + config.UNKNOWN_BUS_WAIT_MIN * sum(s.kind == "bus" and s.wait_min is None for s in path.steps)

    # ---------- 귀가 마감 ----------
    def _leave_estimate(self) -> datetime | None:
        """도착지에서 떠나는 대략의 시각 (후보마다 다른 이동 시간은 빼고 본다)."""
        if self.req.return_at:
            return self.req.return_at
        return self.depart + timedelta(minutes=self.req.stay_min) if self.req.stay_min is not None else None

    def _service_date(self) -> date:
        """귀가 마감(막차·주차장 종료)을 볼 날짜. 새벽에 떠나게 되면(귀가 예정 00:30) 전날 밤 막차를 본다."""
        leave = self._leave_estimate()
        if leave is None:
            return self.depart.date()
        return max((leave - timedelta(hours=config.SERVICE_DAY_START_HOUR)).date(), self.depart.date())

    def _return_search_at(self) -> datetime:
        """귀가 경로를 볼 시각: 도착지에서 떠나는 시각, 모르면 그날 저녁."""
        return self._leave_estimate() or datetime.combine(self.service_date, datetime.min.time()).replace(
            hour=config.RETURN_SEARCH_DEFAULT_HOUR)

    def _paths_back(self, g: StationGroup) -> list[TransitPath]:
        """도착지 → 환승 지점 경로.

        전철역은 지하철만 쓰는 경로: 가는 길(역 → 도착지) 결과에서 지하철만 쓰는 경로를 뒤집어 쓰고, 없을 때만 귀가
        시각으로 한 번 더 조회한다 (외부 호출을 아끼기 위해서). 기차역은 기차를 타는 길, 버스는 가는 길을 뒤집은 것이다.
        """
        if g.key not in self._return_paths and g.kind == RAIL:
            self._return_paths[g.key], self._return_trains[g.key] = self.rail.back(g.name)
        elif g.key not in self._return_paths and g.is_bus:
            self._return_paths[g.key] = [p.reversed() for p in self._outbound_paths.get(g.key, [])]
        elif g.key not in self._return_paths:
            paths = [p.reversed() for p in self._outbound_paths.get(g.key, []) if p.subway_only]
            if not paths:
                try:
                    paths = self.gw.transit(self.req.dest, g.point, self._return_search_at(), subway_only=True,
                                            day=self.dt)
                except NoRouteError:
                    paths = []
                except QuotaExceededError as e:
                    paths = []
                    self.quota_hit = True
                    self._return_errors[g.key] = str(e)
                except ExternalApiError as e:
                    paths = []
                    self._return_errors[g.key] = str(e)
            self._return_paths[g.key] = paths[: config.RETURN_PATHS_FOR_LAST_TRAIN]
        return self._return_paths[g.key]

    def _deadline(self, g: StationGroup, lot: Lot) -> Deadline:
        paths = self._paths_back(g)
        tables = self._tables_for(paths)
        back_at = minutes_of(self._return_search_at(), self.service_date)
        paths = [with_waits(p, back_at, tables, self.days, self.WAITS, check_hours=False) for p in paths]
        d = return_deadline(service_date=self.service_date, dt=self.dt, lot=lot, return_paths=paths,
                            timetables=tables, trains=self._return_trains.get(g.key),
                            buffer_min=config.RETURN_BUFFER_MIN, wait_factor=config.TRANSIT_WAIT_FACTOR)
        if g.key in self._return_errors:
            d.notes = [f"귀가 경로 조회 실패: {self._return_errors[g.key]}"]
        return d

    def _deadline_warnings(self, d: Deadline, arrive_at: datetime) -> list[str]:
        """돌아올 때보다 귀가 마감이 빠르다는 경고 (환승 지점과 '자가용으로 끝까지'가 함께 쓴다)."""
        if d.leave_by is None or d.leave_by <= arrive_at:  # 도착하기도 전에 지나면 마감 줄에 그렇게 적는다
            return []
        if ret := self.req.return_at:
            return [f"귀가 예정 {ret:%H:%M}보다 마감 {d.leave_by:%H:%M}이 빨라요"] if d.leave_by < ret else []
        if self.req.stay_min is not None:
            leave = arrive_at + timedelta(minutes=self.req.stay_min)
            if d.leave_by < leave:
                return [f"머무는 시간대로면 {leave:%H:%M}에 떠나는데 귀가 마감 {d.leave_by:%H:%M}이 더 빨라요"]
        return []

    # ---------- 플랜 B ----------
    def _replacement(self, current: Option | None, shown: list[Option], full: set[str]) -> Replacement | None:
        return ranking.next_replacement(current, shown, self.dest_lots, full,
                                        detour_factor=config.SHORT_DRIVE_DETOUR,
                                        m_per_min=config.ROUGH_DRIVE_M_PER_MIN)

    def _plan_b(self, o: Option, shown: list[Option]) -> PlanB | None:
        """① 같은 역 다른 주차장 → ② 다른 환승 지점 → ③ 자가용으로 끝까지."""
        parked_at = self._parked_at(o)
        drive_at = parked_at if self.drive_at else None
        return self._next_place(o, o.lot, shown, set(), drive_at, parked_at)[0]

    def _next_place(self, cur: Option | None, cur_lot: Lot, shown: list[Option], full: set[str],
                    drive_at: datetime | None, at: datetime) -> tuple[PlanB | None, Replacement | None]:
        """cur_lot(at에 도착)이 차 있을 때 갈 곳과 그 플랜 B. 옮겨 가면 탈 기차가 없거나 막차가 끊기는 역은 건너뛴다."""
        skip = set(full)
        while (r := self._replacement(cur, shown, skip)) is not None:
            try:
                return self._to_plan_b(cur, cur_lot, r, drive_at, at), r
            except NoRideLeft:
                skip |= {l.lot_id for l in ranking.station_lots(r.option)} | {r.lot.lot_id}
        return None, None

    @staticmethod
    def _parked_at(o: Option) -> datetime:
        return o.depart_at + timedelta(minutes=o.drive.duration_min)

    def _parking_status(self, lot: Lot, station: StationGroup | None, arrive_at: datetime):
        """주차 상태 문구 3단계: 서울 실시간이 있으면 실시간, 없으면 역 시간대별 승차 인원."""
        dt = DayType.HOLIDAY if self.req.holiday else day_type(arrive_at.date())
        live = self.repo.live_snapshot(lot.seoul_code, self.now, arrive_at, dt) if lot.seoul_code else None
        riders = self.repo.station_riders(station.name, arrive_at.hour, dt) if station and station.has_riders else None
        return parking_status.predict(live=live, riders=riders, capacity=lot.capacity, now=self.now,
                                      arrive_at=arrive_at, th=self.TH)

    def _to_plan_b(self, cur: Option | None, cur_lot: Lot, r: Replacement | None,
                   drive_at: datetime | None, at: datetime) -> PlanB | None:
        """지금 주차장(cur_lot, at에 도착)에서 r로 옮겨 가는 플랜 B: 추가 시간, 그곳 기준 귀가 마감과 주차 상태.
        cur가 None이면 지금 주차장이 도착지 주차장(자가용으로 끝까지)이다."""
        b = self._to_plan_b_inner(cur, cur_lot, r, drive_at, at)
        if b is not None and b.lot is not None:
            station = b.station or (cur.station if cur and b.kind == "same_station" else None)
            b.parking_status = self._parking_status(b.lot, station, at + timedelta(minutes=b.move_min))
        return b

    def _to_plan_b_inner(self, cur: Option | None, cur_lot: Lot, r: Replacement | None,
                         drive_at: datetime | None, at: datetime) -> PlanB | None:
        if r is None:
            return None
        if cur is not None:
            try:
                cur = self._retimed(cur, at)  # '자리 없어요'를 누른 지금 자리가 있었다면 탔을 기차와 비교한다
            except NoRideLeft:
                pass
        if r.kind == "same_station":
            move_min = ranking.move_to_lot_min(cur_lot, r.lot, detour_factor=config.SHORT_DRIVE_DETOUR,
                                               m_per_min=config.SHORT_DRIVE_M_PER_MIN)
            r.option = self._retimed(r.option, at + timedelta(minutes=move_min))
            return ranking.plan_b_same_station(
                cur, r.lot, self._deadline(cur.station, r.lot), detour_factor=config.SHORT_DRIVE_DETOUR,
                m_per_min=config.SHORT_DRIVE_M_PER_MIN,
                transit_min=r.option.transit_min if cur.station.kind == RAIL else None)
        if cur is None:
            return ranking.plan_b_dest_lot(cur_lot, r.lot, self._dest_deadline(r.lot),
                                           detour_factor=config.SHORT_DRIVE_DETOUR,
                                           m_per_min=config.SHORT_DRIVE_M_PER_MIN)
        try:
            if r.kind == "next_station":
                move = self._drive(cur_lot.point, r.lot.point, drive_at)
                r.option = self._retimed(r.option, at + timedelta(minutes=move.duration_min))
                r.option.deadline = self._deadline(r.option.station, r.lot)
                return ranking.plan_b_next_station(cur, r.option, move.duration_min)
            move = self._drive(cur_lot.point, r.lot.point if r.lot else self.req.dest, drive_at)
        except ExternalApiError as e:
            cur.warnings.append(f"플랜 B 운전 시간을 계산하지 못했어요: {e}")
            return None
        walk = r.lot.walk_min if r.lot else 0
        return ranking.plan_b_drive_through(cur, move.duration_min, walk, config.PARK_MIN, r.lot,
                                            self._dest_deadline(r.lot) if r.lot else None)

    def _dest_deadline(self, lot: Lot) -> Deadline:
        return drive_through_deadline(service_date=self.service_date, dt=self.dt, lot=lot,
                                      buffer_min=config.RETURN_BUFFER_MIN)

    # ---------- 자리 없어요 (F8) ----------
    def replan(self, rank: int, full_lot_ids: list[str], now: datetime | None = None) -> Replan:
        """rank번째 후보로 가다가 full_lot_ids(자리 없던 순서대로) 주차장이 모두 차 있을 때 다음 갈 곳.

        마지막으로 자리 없던 주차장에서 출발한다고 보고, 플랜 B 우선순위를 그대로 따른다.
        운전은 지금 출발(실시간 교통), 대중교통은 계획 때 받은 경로를 다시 써서 대중교통 API를 부르지 않는다.
        떠날 시각보다 한참 전에 미리 눌러 본 것이면, 지금(막차 뒤일 수도 있다)이 아니라 계획대로 도착한 때로 계산한다.
        """
        if self.result is None:
            raise ValueError("계획이 없어요")
        if now is not None:
            self.now = now  # 주차 상태 문구는 지금 기준 (실시간 기록·도착까지 남은 시간)
        shown = self.result.options
        if not 1 <= rank <= len(shown):
            raise ValueError("후보 번호가 없어요")
        if not full_lot_ids:
            raise ValueError("자리 없던 주차장을 알려 주세요")
        full = set(full_lot_ids)
        here_id = full_lot_ids[-1]
        cur: Option | None = None
        here: Lot | None = None
        for o in [shown[rank - 1], *shown]:
            here = next((l for l in ranking.station_lots(o) if l.lot_id == here_id), None)
            if here:
                cur = replace(o, lot=here, warnings=[])
                break
        if here is None:
            here = next((l for l in self.dest_lots if l.lot_id == here_id), None)
        if here is None:
            raise ValueError("이 계획에 없는 주차장이에요")

        at, drive_at = self.now, None
        if self.now < self.depart - timedelta(minutes=config.REPLAN_EARLY_MIN):
            at = drive_at = self._parked_at(shown[rank - 1])
        switch, r = self._next_place(cur, here, shown, full, drive_at, at)
        if r is None or switch is None:
            return Replan(None, None, None, list(full_lot_ids))
        full_after = full | ({r.lot.lot_id} if r.lot else set())
        arrive = at + timedelta(minutes=switch.move_min)
        next_drive = arrive if drive_at else None
        if r.option is not None:
            new = replace(r.option, deadline=switch.deadline, parking_status=switch.parking_status, warnings=[])
            new.plan_b = self._next_place(new, new.lot, shown, full_after, next_drive, arrive)[0]
            return Replan(switch, new, new.plan_b, list(full_lot_ids))
        # 자가용으로 끝까지: 다음 플랜 B는 도착지의 다른 주차장
        nxt = self._next_place(None, r.lot, shown, full_after, next_drive, arrive)[0] if r.lot else None
        return Replan(switch, None, nxt, list(full_lot_ids))

    # ---------- 비교 기준 ----------
    def _drive_baseline(self) -> tuple[Baseline | None, Lot | None]:
        req = self.req
        lots = self.repo.dest_lots(req.dest, config.DEST_PARKING_RADIUS_M)
        lot = None
        if lots:
            self.dest_lots = ordered_lots(StationGroup("dest", "", [], req.dest, lots),
                                          lambda l: self._fee(l, self._parked_min(self.depart, 0, 0)).amount,
                                          min_capacity=config.LOT_MIN_CAPACITY)
            lot = self.dest_lots[0]
        try:
            drive = self._drive(req.origin, lot.point if lot else req.dest, self.drive_at)
        except ExternalApiError as e:
            return Baseline("drive_through", None, None, False, f"계산 실패: {e}"), lot
        walk = lot.walk_min if lot else 0
        parked_at = self.depart + timedelta(minutes=drive.duration_min)
        parking = self._fee(lot, self._parked_min(parked_at, config.PARK_MIN + walk, walk)) if lot else None
        cost = fees.total_cost(drive_m=drive.distance_m, toll=drive.toll, km_per_l=req.km_per_l,
                               fuel_price=self.fuel_price,
                               parking=parking or fees.FeeEstimate(None, "unknown"), transit_fare=0)
        detail = f"도착지 주차 {lot.name} (도보 {walk:.0f}분)" if lot else "도착지 주변 주차장 정보 없음"
        warnings = []
        if lot and parking and parking.amount is None:
            detail += " · 요금 정보 없음"
            warnings.append("주차 요금 정보가 없어 비용에서 뺐어요")
        base = Baseline("drive_through", drive.duration_min + config.PARK_MIN + walk, cost.total,
                        cost.complete, detail, cost_detail=cost, drive=drive, lot=lot, park_min=config.PARK_MIN,
                        warnings=warnings)
        if lot:
            base.deadline = self._dest_deadline(lot)
            base.warnings += self._deadline_warnings(base.deadline, arrival(self.depart, base.total_min))
            # 도착지 주차장이 차 있으면 도착지의 다른 주차장 (플랜 B, 새 조회 없음)
            base.plan_b = self._to_plan_b(None, lot, self._replacement(None, [], {lot.lot_id}), None, parked_at)
        return base, lot

    def _direct_paths(self) -> tuple[list[TransitPath], str]:
        """출발지 → 도착지 대중교통 경로들 (카카오, 보조 TMAP). 못 찾았으면 빈 목록과 이유."""
        try:
            return self.gw.transit(self.req.origin, self.req.dest, self.depart, day=self.out_dt), ""
        except QuotaExceededError:
            self.quota_hit = True
            return [], QUOTA_SKIP
        except ExternalApiError as e:
            return [], f"경로 없음: {e}"

    def _transit_baseline(self, paths: list[TransitPath], error: str, rail_groups: list[StationGroup],
                          start: float) -> Baseline:
        """대중교통만: 받은 경로(카카오·고속버스)와, 가까운 기차역까지 대중교통으로 가서 타는 기차 중 가장 빠른 것."""
        def minutes(p: TransitPath) -> float:
            return expected_min(p, config.TRANSIT_WAIT_FACTOR)

        def key(p: TransitPath) -> tuple:
            return self._for_choosing(p, minutes(p)), p.fare

        by_rail = self._by_rail_only(rail_groups, start, min(key(p)[0] for p in paths) if paths else float("inf"))
        if by_rail is not None:
            paths = [*paths, by_rail]
        if not paths:
            return Baseline("transit_only", None, None, False, error)
        p = min(paths, key=key)
        notes = self._path_notes(p)
        detail = " → ".join(s.name for s in p.steps if s.kind != "walk") + (f" ({' · '.join(notes)})" if notes else "")
        first = p.first_ride
        cost = fees.total_cost(drive_m=0, toll=0, km_per_l=self.req.km_per_l, fuel_price=self.fuel_price,
                               parking=fees.FeeEstimate(0, "free"), transit_fare=p.fare,
                               transit_unknown=p.unknown_fare)
        return Baseline("transit_only", minutes(p), cost.total, cost.complete, detail, cost_detail=cost, transit=p,
                        first_wait_min=ride_wait(first, config.TRANSIT_WAIT_FACTOR) if first else 0.0, warnings=notes)

    def _by_rail_only(self, groups: list[StationGroup], start: float, beat_min: float) -> TransitPath | None:
        """가까운 기차역까지 걷거나 대중교통으로 가서 기차를 타는 길. 어림해도 beat_min보다 느리면 조회하지 않는다."""
        if self.rail is None or self.quota_hit:
            return None
        found = self.rail.hubs(
            self.req.origin, groups, start,
            lambda g: distance_m(self.req.origin, g.point) / config.RAIL_ACCESS_M_PER_MIN,
            radius_m=config.RAIL_ACCESS_RADIUS_M, limit=1)
        if not found or found[0].rough_min >= beat_min:
            return None
        g = found[0].group
        try:
            access = self._access(g, start)
            at = start + expected_min(access, config.TRANSIT_WAIT_FACTOR)
            out = self.rail.outbound(g.name, at)
        except QuotaExceededError:
            self.quota_hit = True
            return None
        except (ExternalApiError, NoRideLeft) as e:
            log.info("기차역 %s까지 대중교통 없음: %s", g.name, e)
            return None
        if out is None:
            return None
        rest = out.path
        return TransitPath(access.total_min + rest.total_min, access.fare + rest.fare, [*access.steps, *rest.steps],
                           None, access.unknown_fare or rest.unknown_fare)

    def _access(self, g: StationGroup, start: float) -> TransitPath:
        """출발지 → 기차역. 걸어갈 거리면 걷는다."""
        straight = distance_m(self.req.origin, g.point)
        if straight <= config.RAIL_WALK_TO_DEST_M:
            walk = straight * config.WALK_DETOUR_FACTOR / config.WALK_SPEED_M_PER_MIN
            return TransitPath(walk, 0, [TransitStep("walk", walk)])
        paths = self._with_waits(self.gw.transit(self.req.origin, g.point, self.depart, day=self.out_dt), start)
        if not paths:
            raise NoRideLeft(g.name)
        return min(paths, key=lambda p: (self._for_choosing(p, expected_min(p, config.TRANSIT_WAIT_FACTOR)), p.fare))


def _with_rides(g: StationGroup, path: TransitPath) -> StationGroup:
    """기차역과 버스 정류장은 카드의 노선 자리에 이 경로가 실제로 타는 것을 적는다 (전철역은 그 역의 노선)."""
    first = path.first_ride
    return g if first is None or g.kind == SUBWAY else replace(g, lines=first.ride_labels)
