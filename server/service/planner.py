"""경로 계획: 후보 역 → 구간별 시간·비용 → 순위 → 플랜 B → 귀가 마감 (PRD 계산 로직).

엔진(순수 함수)을 순서대로 부르고, 필요한 외부 데이터는 Gateway, DB 데이터는 Repo에서 받는다.
CLI(cli.plan)와 POST /plans가 같이 쓴다. 대중교통 경로는 카카오 대중교통(보조 TMAP, service/gateway.py),
지하철 시각표는 DB(TAGO 배치)에서 받는다.
'자리 없어요'(F8, POST /plans/{id}/replan)는 계획 때 받은 경로를 다시 쓰고 대중교통 API를 부르지 않는다.
"""

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

import config
from adapters.http import ExternalApiError, NoRouteError, QuotaExceededError
from engine import fees, parking_status, ranking
from engine.candidates import ordered_lots, select_candidates
from engine.deadline import drive_through_deadline, return_deadline
from engine.models import (
    Baseline, DayType, Deadline, Lot, Option, PlanB, Point, StationGroup, Timetable, TransitPath,
    station_base,
)
from engine.ranking import Replacement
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
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (역 이름, 이유)
    dominated: list[str] = field(default_factory=list)  # 자가용보다 비싸고 이점이 적어 뺀 역 (ranking.dominated_by_drive)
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
BUS_WAIT_NOTE = "버스 배차 간격을 몰라 버스 대기 시간은 빼고 계산했어요"


def fare_range_note(path: TransitPath) -> str | None:
    """요금이 탈 버스에 따라 다를 때 (카카오 대중교통). 요금은 높은 쪽으로 계산한다."""
    r = path.fare_range
    return f"대중교통 요금이 탈 버스에 따라 {r[0]:,}~{r[1]:,}원이라 높은 쪽으로 계산했어요" if r else None


def _has_bus(path: TransitPath) -> bool:
    return any(s.kind == "bus" for s in path.steps)


class Planner:
    TH = parking_status.Thresholds(
        relaxed_ratio=config.PARKING_RELAXED_RATIO, crowded_ratio=config.PARKING_CROWDED_RATIO,
        live_fresh_min=config.PARKING_LIVE_FRESH_MIN, live_lookahead_min=config.PARKING_LIVE_LOOKAHEAD_MIN,
        riders_per_space_relaxed=config.PARKING_RIDERS_PER_SPACE_RELAXED,
        riders_per_space_crowded=config.PARKING_RIDERS_PER_SPACE_CROWDED)

    def __init__(self, repo, gateway: Gateway, *, now: datetime | None = None):
        self.repo = repo
        self.gw = gateway
        self.now = now or datetime.now()
        self._outbound_paths: dict[str, list[TransitPath]] = {}  # 역 → 도착지 (대중교통 API 결과)
        self._return_paths: dict[str, list[TransitPath]] = {}
        self._return_errors: dict[str, str] = {}
        self._timetables: dict[tuple, Timetable | None] = {}
        self.dest_lots: list[Lot] = []  # 도착지 주차장 (선호 순). 자가용으로 끝까지·플랜 B ③
        self.quota_hit = False
        self.result: PlanResult | None = None

    # ---------- 진입점 ----------
    def plan(self, req: PlanRequest) -> PlanResult:
        depart = req.depart_at or self.now
        # 미래 출발 API는 지금보다 뒤 시각만 받는다. 곧 출발이면 실시간 경로를 쓴다.
        self.drive_at = depart if req.depart_at and depart > self.now + timedelta(minutes=5) else None
        self.req, self.depart = req, depart
        self.service_date: date = self._service_date()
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
            except QuotaExceededError:
                self.quota_hit = True
                skipped.append((g.name, QUOTA_SKIP))
            except ExternalApiError as e:
                skipped.append((g.name, str(e)))

        ranked = ranking.rank(options, req.order, drive_base, config.CANDIDATE_SHOW_LIMIT)
        dominated = [o.station.name for o in options if ranking.dominated_by_drive(o, drive_base)]
        for o in ranked:
            o.deadline = self._deadline(o.station, o.lot)
            self._deadline_warnings(o)
            o.parking_status = self._parking_status(o.lot, o.station, self._parked_at(o))
        for o in ranked:
            o.plan_b = self._plan_b(o, ranked)

        self.result = PlanResult(req, depart, self.dt, self.fuel_price, fuel_region, ranked,
                                 drive_base, transit_base, skipped, dominated, options,
                                 quota_exceeded=self.quota_hit, notices=[QUOTA_NOTICE] if self.quota_hit else [])
        return self.result

    # ---------- 후보 하나 ----------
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

    def _option(self, g: StationGroup) -> Option:
        req = self.req
        rough_stay = self._parked_min(self.depart, 0, 0)
        lots = ordered_lots(g, lambda l: self._fee(l, rough_stay).amount,
                            min_capacity=config.LOT_MIN_CAPACITY)
        lot = lots[0]
        drive = self.gw.drive(req.origin, lot.point, self.drive_at)
        parked_at = self.depart + timedelta(minutes=drive.duration_min)
        at_station = minutes_of(parked_at, self.depart.date()) + config.PARK_MIN + lot.walk_min
        at_station_dt = parked_at + timedelta(minutes=config.PARK_MIN + lot.walk_min)
        paths = self.gw.transit(g.point, req.dest, at_station_dt, day=self.out_dt)
        self._outbound_paths[g.key] = paths
        out = self._best_outbound(paths, g.name, at_station)
        path, transit_min = out.path, out.minutes
        arrive = parked_at + timedelta(minutes=config.PARK_MIN + lot.walk_min + transit_min)
        back = transit_min + lot.walk_min  # 오는 길은 가는 길과 같다고 본다
        parking = self._fee(lot, self._parked_min(parked_at, config.PARK_MIN + back, back))
        cost = fees.total_cost(drive_m=drive.distance_m, toll=drive.toll, km_per_l=req.km_per_l,
                               fuel_price=self.fuel_price, parking=parking, transit_fare=path.fare)
        opt = Option(station=g, lot=lot, drive=drive, transit=path, park_min=config.PARK_MIN,
                     transit_min=transit_min, first_wait_min=out.first_wait, cost=cost,
                     depart_at=self.depart, arrive_at=arrive, other_lots=lots[1:])
        if lot.lot_type == "부설":
            opt.warnings.append("부설주차장이라 건물 이용자만 댈 수 있을 수 있어요")
        if parking.amount is None:
            opt.warnings.append("주차 요금 정보가 없어 비용에서 뺐어요")
        if _has_bus(path):
            opt.warnings.append(BUS_WAIT_NOTE)
        if note := fare_range_note(path):
            opt.warnings.append(note)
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
    def _leave_estimate(self) -> datetime | None:
        """도착지에서 떠나는 대략의 시각 (후보마다 다른 이동 시간은 빼고 본다)."""
        if self.req.return_at:
            return self.req.return_at
        return self.depart + timedelta(minutes=self.req.stay_min) if self.req.stay_min is not None else None

    def _service_date(self) -> date:
        """귀가 마감(막차·주차장 종료)을 볼 날짜. 머무는 시간으로 새벽에 떠나게 되면 전날 막차를 본다."""
        if self.req.return_at or self.req.stay_min is None:
            return (self.req.return_at or self.depart).date()
        leave = self._leave_estimate() - timedelta(hours=config.SERVICE_DAY_START_HOUR)
        return max(leave.date(), self.depart.date())

    def _return_search_at(self) -> datetime:
        """귀가 경로를 볼 시각: 도착지에서 떠나는 시각, 모르면 그날 저녁."""
        return self._leave_estimate() or datetime.combine(self.service_date, datetime.min.time()).replace(
            hour=config.RETURN_SEARCH_DEFAULT_HOUR)

    def _paths_back(self, g: StationGroup) -> list[TransitPath]:
        """도착지 → 역의 지하철만 쓰는 경로. 가는 길(역 → 도착지) 결과에서 지하철만 쓰는 경로를 뒤집어 쓰고,
        없을 때만 귀가 시각으로 한 번 더 조회한다 (외부 호출을 아끼기 위해서)."""
        if g.key not in self._return_paths:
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
        if not (d and d.leave_by):
            return
        if ret:
            if d.leave_by < ret:
                o.warnings.append(f"귀가 예정 {ret:%H:%M}보다 마감 {d.leave_by:%H:%M}이 빨라요")
        elif self.req.stay_min is not None:
            leave = o.arrive_at + timedelta(minutes=self.req.stay_min)
            if d.leave_by < leave:
                o.warnings.append(f"머무는 시간대로면 {leave:%H:%M}에 떠나는데 귀가 마감 {d.leave_by:%H:%M}이 더 빨라요")

    # ---------- 플랜 B ----------
    def _replacement(self, current: Option | None, shown: list[Option], full: set[str]) -> Replacement | None:
        return ranking.next_replacement(current, shown, self.dest_lots, full,
                                        detour_factor=config.SHORT_DRIVE_DETOUR,
                                        m_per_min=config.ROUGH_DRIVE_M_PER_MIN)

    def _plan_b(self, o: Option, shown: list[Option]) -> PlanB | None:
        """① 같은 역 다른 주차장 → ② 다른 후보 역 → ③ 자가용으로 끝까지."""
        parked_at = self._parked_at(o)
        drive_at = parked_at if self.drive_at else None
        return self._to_plan_b(o, o.lot, self._replacement(o, shown, set()), drive_at, parked_at)

    @staticmethod
    def _parked_at(o: Option) -> datetime:
        return o.depart_at + timedelta(minutes=o.drive.duration_min)

    def _parking_status(self, lot: Lot, station: StationGroup | None, arrive_at: datetime):
        """주차 상태 문구 3단계: 서울 실시간이 있으면 실시간, 없으면 역 시간대별 승차 인원."""
        dt = DayType.HOLIDAY if self.req.holiday else day_type(arrive_at.date())
        live = self.repo.live_snapshot(lot.seoul_code, self.now, arrive_at, dt) if lot.seoul_code else None
        riders = self.repo.station_riders(station.name, arrive_at.hour, dt) if station else None
        return parking_status.predict(live=live, riders=riders, capacity=lot.capacity, now=self.now,
                                      arrive_at=arrive_at, th=self.TH)

    def _to_plan_b(self, cur: Option | None, cur_lot: Lot, r: Replacement | None,
                   drive_at: datetime | None, at: datetime) -> PlanB | None:
        """지금 주차장(cur_lot, at에 도착)에서 r로 옮겨 가는 플랜 B: 추가 시간, 그곳 기준 귀가 마감과 주차 상태.
        cur가 None이면 지금 주차장이 도착지 주차장(자가용으로 끝까지)이다."""
        b = self._to_plan_b_inner(cur, cur_lot, r, drive_at)
        if b is not None and b.lot is not None:
            station = b.station or (cur.station if cur and b.kind == "same_station" else None)
            b.parking_status = self._parking_status(b.lot, station, at + timedelta(minutes=b.extra_min))
        return b

    def _to_plan_b_inner(self, cur: Option | None, cur_lot: Lot, r: Replacement | None,
                         drive_at: datetime | None) -> PlanB | None:
        if r is None:
            return None
        if r.kind == "same_station":
            return ranking.plan_b_same_station(
                cur, r.lot, self._deadline(cur.station, r.lot),
                detour_factor=config.SHORT_DRIVE_DETOUR, m_per_min=config.SHORT_DRIVE_M_PER_MIN)
        if cur is None:
            return ranking.plan_b_dest_lot(cur_lot, r.lot, self._dest_deadline(r.lot),
                                           detour_factor=config.SHORT_DRIVE_DETOUR,
                                           m_per_min=config.SHORT_DRIVE_M_PER_MIN)
        try:
            if r.kind == "next_station":
                move = self.gw.drive(cur_lot.point, r.lot.point, drive_at)
                r.option.deadline = self._deadline(r.option.station, r.lot)
                return ranking.plan_b_next_station(cur, r.option, move.duration_min)
            move = self.gw.drive(cur_lot.point, r.lot.point if r.lot else self.req.dest, drive_at)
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

        r = self._replacement(cur, shown, full)
        switch = self._to_plan_b(cur, here, r, None, self.now)
        if r is None or switch is None:
            return Replan(None, None, None, list(full_lot_ids))
        full_after = full | ({r.lot.lot_id} if r.lot else set())
        if r.option is not None:
            new = replace(r.option, deadline=switch.deadline, parking_status=switch.parking_status, warnings=[])
            arrive = self.now + timedelta(minutes=switch.extra_min)
            new.plan_b = self._to_plan_b(new, new.lot, self._replacement(new, shown, full_after), None, arrive)
            return Replan(switch, new, new.plan_b, list(full_lot_ids))
        # 자가용으로 끝까지: 다음 플랜 B는 도착지의 다른 주차장
        arrive = self.now + timedelta(minutes=switch.extra_min)
        nxt = (self._to_plan_b(None, r.lot, self._replacement(None, shown, full_after), None, arrive)
               if r.lot else None)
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
            drive = self.gw.drive(req.origin, lot.point if lot else req.dest, self.drive_at)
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
            # 도착지 주차장이 차 있으면 도착지의 다른 주차장 (플랜 B, 새 조회 없음)
            base.plan_b = self._to_plan_b(None, lot, self._replacement(None, [], {lot.lot_id}), None, parked_at)
        return base, lot

    def _transit_baseline(self) -> Baseline | None:
        try:
            paths = self.gw.transit(self.req.origin, self.req.dest, self.depart, day=self.out_dt)
        except QuotaExceededError:
            self.quota_hit = True
            return Baseline("transit_only", None, None, False, QUOTA_SKIP)
        except ExternalApiError as e:
            return Baseline("transit_only", None, None, False, f"경로 없음: {e}")
        tables = self._tables_for(paths)
        for p in paths:
            self._fill_intervals(p, minutes_of(self.depart, self.depart.date()), tables, self.out_dt)
        p = min(paths, key=lambda p: (expected_min(p, config.TRANSIT_WAIT_FACTOR), p.fare))
        rides = [s.name for s in p.steps if s.kind != "walk"]
        notes = [n for n in (BUS_WAIT_NOTE if _has_bus(p) else None, fare_range_note(p)) if n]
        detail = " → ".join(rides) + (f" ({' · '.join(notes)})" if notes else "")
        first = p.first_ride
        first_wait = (first.interval_min or 0) * config.TRANSIT_WAIT_FACTOR if first else 0.0
        cost = fees.total_cost(drive_m=0, toll=0, km_per_l=self.req.km_per_l, fuel_price=self.fuel_price,
                               parking=fees.FeeEstimate(0, "free"), transit_fare=p.fare)
        return Baseline("transit_only", expected_min(p, config.TRANSIT_WAIT_FACTOR), 2 * p.fare, True, detail,
                        cost_detail=cost, transit=p, first_wait_min=first_wait, warnings=notes)
