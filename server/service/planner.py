"""경로 계획: 후보 역 → 구간별 시간·비용 → 순위 → 플랜 B → 귀가 마감 (PRD 계산 로직).

엔진(순수 함수)을 순서대로 부르고, 필요한 외부 데이터는 Gateway, DB 데이터는 Repo에서 받는다.
CLI(cli.plan)와 POST /plans가 같이 쓴다. 대중교통 경로는 TMAP, 지하철 시각표는 DB(TAGO 배치)에서 받는다.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import config
from adapters.http import ExternalApiError
from adapters.tmap import NoRouteError
from engine import fees, ranking
from engine.candidates import ordered_lots, select_candidates
from engine.deadline import return_deadline
from engine.models import (
    Baseline, DayType, Deadline, Lot, Option, Point, StationGroup, Timetable, TransitPath,
    station_base,
)
from engine.timeutil import day_type, minutes_of
from engine.transit import Outbound, expected_min, interval_from_timetable, outbound, starts_here

from .gateway import Gateway


@dataclass
class PlanRequest:
    origin: Point
    dest: Point
    origin_label: str = ""
    dest_label: str = ""
    depart_at: datetime | None = None  # None이면 지금 출발 (실시간 교통)
    return_at: datetime | None = None  # 귀가 예정 시각 (도착지에서 떠나는 시각)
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
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (역 이름, 이유)
    dominated: list[str] = field(default_factory=list)  # 자가용보다 느리고 비싸서 뺀 역
    evaluated: list[Option] = field(default_factory=list)  # 정밀 계산한 후보 전체 (검증용)


class Planner:
    def __init__(self, repo, gateway: Gateway, *, now: datetime | None = None):
        self.repo = repo
        self.gw = gateway
        self.now = now or datetime.now()
        self._outbound_paths: dict[str, list[TransitPath]] = {}  # 역 → 도착지 (TMAP 결과)
        self._return_paths: dict[str, list[TransitPath]] = {}
        self._return_errors: dict[str, str] = {}
        self._timetables: dict[tuple, Timetable | None] = {}

    # ---------- 진입점 ----------
    def plan(self, req: PlanRequest) -> PlanResult:
        depart = req.depart_at or self.now
        # 미래 출발 API는 지금보다 뒤 시각만 받는다. 곧 출발이면 실시간 경로를 쓴다.
        self.drive_at = depart if req.depart_at and depart > self.now + timedelta(minutes=5) else None
        self.req, self.depart = req, depart
        self.service_date: date = (req.return_at or depart).date()
        self.dt = DayType.HOLIDAY if req.holiday else day_type(self.service_date)
        self.out_dt = DayType.HOLIDAY if req.holiday else day_type(depart.date())
        self.fuel_price, fuel_region = self.gw.fuel_price(self.repo.nearest_address(req.origin), req.fuel)

        drive_base, self.dest_lot = self._drive_baseline()
        transit_base = self._transit_baseline()

        groups = self.repo.station_groups(req.origin, config.CANDIDATE_RADIUS_M)
        cands = select_candidates(req.origin, req.dest, groups, radius_m=config.CANDIDATE_RADIUS_M,
                                  limit=config.CANDIDATE_PRECISE_LIMIT)
        options, skipped = [], []
        for g in cands:
            try:
                options.append(self._option(g))
            except ExternalApiError as e:
                skipped.append((g.name, str(e)))

        ranked = ranking.rank(options, req.order, drive_base, config.CANDIDATE_SHOW_LIMIT)
        dominated = [o.station.name for o in options if ranking.dominated_by_drive(o, drive_base)]
        for o in ranked:
            o.deadline = self._deadline(o.station, o.lot)
            self._deadline_warnings(o)
        for o in ranked:
            o.plan_b = self._plan_b(o, ranked)

        return PlanResult(req, depart, self.dt, self.fuel_price, fuel_region, ranked,
                          drive_base, transit_base, skipped, dominated, options)

    # ---------- 후보 하나 ----------
    def _stay_min(self, parked_at: datetime, back_min: float) -> float | None:
        if not self.req.return_at:
            return None
        return max((self.req.return_at - parked_at).total_seconds() / 60 + back_min, 0)

    def _fee(self, lot: Lot, stay_min: float | None):
        return fees.parking_fee(lot.fee, stay_min, config.ASSUMED_STAY_MIN)

    def _option(self, g: StationGroup) -> Option:
        req = self.req
        rough_stay = self._stay_min(self.depart, 0)
        lots = ordered_lots(g, lambda l: self._fee(l, rough_stay).amount,
                            min_capacity=config.LOT_MIN_CAPACITY)
        lot = lots[0]
        drive = self.gw.drive(req.origin, lot.point, self.drive_at)
        parked_at = self.depart + timedelta(minutes=drive.duration_min)
        at_station = minutes_of(parked_at, self.depart.date()) + config.PARK_MIN + lot.walk_min
        at_station_dt = parked_at + timedelta(minutes=config.PARK_MIN + lot.walk_min)
        paths = self.gw.transit(g.point, req.dest, at_station_dt)
        self._outbound_paths[g.key] = paths
        out = self._best_outbound(paths, g.name, at_station)
        path, transit_min = out.path, out.minutes
        arrive = parked_at + timedelta(minutes=config.PARK_MIN + lot.walk_min + transit_min)
        parking = self._fee(lot, self._stay_min(parked_at, transit_min + lot.walk_min))
        cost = fees.total_cost(drive_m=drive.distance_m, toll=drive.toll, km_per_l=req.km_per_l,
                               fuel_price=self.fuel_price, parking=parking, transit_fare=path.fare)
        opt = Option(station=g, lot=lot, drive=drive, transit=path, park_min=config.PARK_MIN,
                     transit_min=transit_min, first_wait_min=out.first_wait, cost=cost,
                     depart_at=self.depart, arrive_at=arrive, other_lots=lots[1:])
        if lot.lot_type == "부설":
            opt.warnings.append("부설주차장이라 건물 이용자만 댈 수 있을 수 있어요")
        if parking.amount is None:
            opt.warnings.append("주차 요금 정보가 없어 비용에서 뺐어요")
        first = path.first_ride
        if first and station_base(first.start) != station_base(g.name):
            opt.warnings.append(f"이 역이 아니라 {first.start}에서 {first.name}을 타는 경로예요")
        return opt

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

    def _fill_intervals(self, path: TransitPath, start_min: float, tables: dict[tuple, Timetable],
                        dt: DayType) -> None:
        """배차 간격이 없는 지하철 구간에 그 시간대 시각표의 배차 간격을 넣는다 (환승 대기 계산용)."""
        t = start_min
        for s in path.steps:
            if s.kind == "subway" and s.interval_min is None:
                iv = interval_from_timetable(s, t, tables.get(s.timetable_key), dt)
                s.interval_min = iv if iv is not None else config.SUBWAY_DEFAULT_INTERVAL_MIN
            t += s.minutes

    def _best_outbound(self, paths: list[TransitPath], station_name: str, at_station_min: float) -> Outbound:
        tables = self._tables_for(paths)
        for p in paths:
            self._fill_intervals(p, at_station_min, tables, self.out_dt)
        outs = [outbound(p, station_name, at_station_min, tables, self.out_dt, config.TRANSIT_WAIT_FACTOR)
                for p in paths]
        return min(outs, key=lambda o: (o.minutes, o.path.fare))

    # ---------- 귀가 마감 ----------
    def _return_search_at(self) -> datetime:
        """귀가 경로를 볼 시각: 귀가 예정 시각, 없으면 그날 저녁."""
        return self.req.return_at or datetime.combine(self.service_date, datetime.min.time()).replace(
            hour=config.RETURN_SEARCH_DEFAULT_HOUR)

    def _paths_back(self, g: StationGroup) -> list[TransitPath]:
        """도착지 → 역의 지하철만 쓰는 경로. 가는 길(역 → 도착지) 결과에서 지하철만 쓰는 경로를 뒤집어 쓰고,
        없을 때만 귀가 시각으로 한 번 더 조회한다 (TMAP 호출을 아끼기 위해서)."""
        if g.key not in self._return_paths:
            paths = [p.reversed() for p in self._outbound_paths.get(g.key, []) if p.subway_only]
            if not paths:
                try:
                    paths = self.gw.transit(self.req.dest, g.point, self._return_search_at(), subway_only=True)
                except NoRouteError:
                    paths = []
                except ExternalApiError as e:
                    paths = []
                    self._return_errors[g.key] = str(e)
            self._return_paths[g.key] = paths[: config.RETURN_PATHS_FOR_LAST_TRAIN]
        return self._return_paths[g.key]

    def _deadline(self, g: StationGroup, lot: Lot) -> Deadline:
        paths = self._paths_back(g)
        tables = self._tables_for(paths)
        back_at = minutes_of(self._return_search_at(), self.service_date)
        for p in paths:
            self._fill_intervals(p, back_at, tables, self.dt)
        d = return_deadline(service_date=self.service_date, dt=self.dt, lot=lot, return_paths=paths,
                            timetables=tables,
                            buffer_min=config.RETURN_BUFFER_MIN, wait_factor=config.TRANSIT_WAIT_FACTOR)
        if g.key in self._return_errors:
            d.notes = [f"귀가 경로 조회 실패: {self._return_errors[g.key]}"]
        return d

    def _deadline_warnings(self, o: Option) -> None:
        d, ret = o.deadline, self.req.return_at
        if d and d.leave_by and ret and d.leave_by < ret:
            o.warnings.append(f"귀가 예정 {ret:%H:%M}보다 마감 {d.leave_by:%H:%M}이 빨라요")

    # ---------- 플랜 B ----------
    def _plan_b(self, o: Option, shown: list[Option]):
        """① 같은 역 다른 주차장 → ② 다른 후보 역 → ③ 자가용으로 끝까지."""
        parked_at = o.depart_at + timedelta(minutes=o.drive.duration_min)
        drive_at = parked_at if self.drive_at else None
        if o.other_lots:
            alt = o.other_lots[0]
            return ranking.plan_b_same_station(
                o, alt, self._deadline(o.station, alt),
                detour_factor=config.SHORT_DRIVE_DETOUR, m_per_min=config.SHORT_DRIVE_M_PER_MIN)
        nxt = ranking.pick_other_station(o, shown, detour_factor=config.SHORT_DRIVE_DETOUR,
                                         m_per_min=config.ROUGH_DRIVE_M_PER_MIN)
        try:
            if nxt is not None:
                move = self.gw.drive(o.lot.point, nxt.lot.point, drive_at)
                return ranking.plan_b_next_station(o, nxt, move.duration_min)
            target = self.dest_lot.point if self.dest_lot else self.req.dest
            move = self.gw.drive(o.lot.point, target, drive_at)
        except ExternalApiError as e:
            o.warnings.append(f"플랜 B 운전 시간을 계산하지 못했어요: {e}")
            return None
        walk = self.dest_lot.walk_min if self.dest_lot else 0
        return ranking.plan_b_drive_through(o, move.duration_min, walk, config.PARK_MIN)

    # ---------- 비교 기준 ----------
    def _drive_baseline(self) -> tuple[Baseline | None, Lot | None]:
        req = self.req
        lots = self.repo.dest_lots(req.dest, config.DEST_PARKING_RADIUS_M)
        lot = None
        if lots:
            lot = ordered_lots(StationGroup("dest", "", [], req.dest, lots),
                               lambda l: self._fee(l, self._stay_min(self.depart, 0)).amount,
                               min_capacity=config.LOT_MIN_CAPACITY)[0]
        try:
            drive = self.gw.drive(req.origin, lot.point if lot else req.dest, self.drive_at)
        except ExternalApiError as e:
            return Baseline("drive_through", None, None, False, f"계산 실패: {e}"), lot
        walk = lot.walk_min if lot else 0
        parked_at = self.depart + timedelta(minutes=drive.duration_min)
        parking = self._fee(lot, self._stay_min(parked_at, walk)) if lot else None
        cost = fees.total_cost(drive_m=drive.distance_m, toll=drive.toll, km_per_l=req.km_per_l,
                               fuel_price=self.fuel_price,
                               parking=parking or fees.FeeEstimate(None, "unknown"), transit_fare=0)
        detail = f"도착지 주차 {lot.name} (도보 {walk:.0f}분)" if lot else "도착지 주변 주차장 정보 없음"
        if lot and parking and parking.amount is None:
            detail += " · 요금 정보 없음"
        return Baseline("drive_through", drive.duration_min + config.PARK_MIN + walk, cost.total,
                        cost.complete, detail), lot

    def _transit_baseline(self) -> Baseline | None:
        try:
            paths = self.gw.transit(self.req.origin, self.req.dest, self.depart)
        except ExternalApiError as e:
            return Baseline("transit_only", None, None, False, f"경로 없음: {e}")
        tables = self._tables_for(paths)
        for p in paths:
            self._fill_intervals(p, minutes_of(self.depart, self.depart.date()), tables, self.out_dt)
        p = min(paths, key=lambda p: (expected_min(p, config.TRANSIT_WAIT_FACTOR), p.fare))
        rides = [s.name for s in p.steps if s.kind != "walk"]
        return Baseline("transit_only", expected_min(p, config.TRANSIT_WAIT_FACTOR), 2 * p.fare, True,
                        " → ".join(rides))
