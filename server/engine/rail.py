"""기차(무궁화·누리로·ITX·KTX …)로 갈아타기 (PRD 계산 로직 1·2·7). 순수 함수.

경로 API가 기차를 주지 않아 코레일 시각표(batch.rail → DB)로 탈 열차를 직접 고른다.
시각은 그날 0시 기준 분이고, 자정을 넘긴 정차는 1440 이상이다.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import date

from .hubs import distance_m, on_the_way
from .models import Point, StationGroup, TransitPath, TransitStep
from .timeutil import DAY_MIN

# 운임표 (rail_fares.fare_group). 열차 종류마다 쓰는 표가 다르다
KTX, ITX, MUGUNGHWA, ITXC = "ktx", "itx", "mugunghwa", "itx_cheongchun"


def fare_group(kind: str) -> str:
    """열차 종류 → 쓰는 운임표."""
    if kind == "ITX-청춘":
        return ITXC
    if kind.startswith(("KTX", "SRT")):
        return KTX
    return ITX if kind.startswith(("ITX", "새마을")) else MUGUNGHWA


@dataclass(frozen=True)
class RailTrain:
    no: str
    kind: str  # 화면 이름: 'KTX', 'KTX-산천', 'ITX-마음', '무궁화호' …
    days: frozenset[int]  # 다니는 요일 (월=0 … 일=6)
    stops: tuple[tuple[str, int], ...]  # 서는 역과 시각, 운행 순서


@dataclass
class RailData:
    """코레일 시각표·운임·역 좌표 (batch.rail이 넣은 것). 한 번 읽어 여러 검색이 함께 쓴다."""

    trains: list[RailTrain]
    points: dict[str, Point]  # 좌표를 아는 역만
    fares: dict[tuple[str, str, str], int]  # (운임표, 역, 역) → 일반실 요금. 두 역 이름은 가나다순
    basis: date | None = None  # 시각표 기준일
    _at: dict[str, list[RailTrain]] = field(init=False, repr=False)

    def __post_init__(self):
        self._at = defaultdict(list)
        for t in self.trains:
            for name, _ in t.stops:
                self._at[name].append(t)

    def at(self, station: str) -> list[RailTrain]:
        """그 역에 서는 열차들."""
        return self._at.get(station, [])

    def fare(self, kind: str, a: str, b: str) -> int | None:
        return self.fares.get((fare_group(kind), *sorted((a, b))))


@dataclass(frozen=True)
class RailLeg:
    """열차 하나로 start에서 end까지."""

    no: str
    kind: str
    start: str
    end: str
    dep: float
    arr: float

    @property
    def minutes(self) -> float:
        return self.arr - self.dep

    @property
    def name(self) -> str:
        return f"{self.kind} {self.no}".strip()


@dataclass
class RailHub:
    """차를 대고 기차로 갈아탈 역과 내릴 역 후보 (대략 빠른 순)."""

    group: StationGroup
    arrivals: list[str]
    rough_min: float  # 출발지 → 도착지 대략 걸리는 시간


def legs(trains: Iterable[RailTrain], start: str, end: str, weekday: int) -> list[RailLeg]:
    """그 요일에 start에서 타서 end에서 내릴 수 있는 열차들 (떠나는 순)."""
    out = []
    for t in trains:
        if weekday not in t.days:
            continue
        dep = None
        for name, at in t.stops:
            if name == start:
                dep = at
            elif name == end and dep is not None:
                out.append(RailLeg(t.no, t.kind, start, end, dep, at))
                break
    return sorted(out, key=lambda l: (l.dep, l.arr, l.no))


def next_leg(trains: Iterable[RailTrain], start: str, end: str, ready_min: float, weekday: int,
             max_wait_min: float) -> RailLeg | None:
    """ready_min(출발일 0시 기준)에 승강장에 있을 때 end에 가장 빨리 닿는 열차. max_wait_min 안에 떠나는 것만 본다.

    먼저 떠난 완행보다 나중에 떠나 앞지르는 열차가 있으면 그쪽이다. 자정을 넘기면 다음 날 시각표를 본다.
    """
    trains = list(trains)
    day = int(ready_min // DAY_MIN)
    best = None
    for d in (day - 1, day):  # 전날 밤에 떠나 자정을 넘겨 지나가는 열차도 있다
        for leg in legs(trains, start, end, (weekday + d) % 7):
            leg = replace(leg, dep=leg.dep + d * DAY_MIN, arr=leg.arr + d * DAY_MIN)
            if not ready_min <= leg.dep <= ready_min + max_wait_min:
                continue
            if best is None or (leg.arr, -leg.dep) < (best.arr, -best.dep):
                best = leg
    return best


def last_leg(options: Iterable[RailLeg], arrive_by: float = float("inf")) -> RailLeg | None:
    """arrive_by까지 닿는 열차 중 가장 늦게 떠나는 것."""
    ok = [l for l in options if l.arr <= arrive_by]
    return max(ok, key=lambda l: l.dep) if ok else None


def earliest(trains: Iterable[RailTrain], start: str, ready_min: float, weekday: int,
             max_wait_min: float) -> dict[str, float]:
    """ready_min에 start 승강장에 있을 때 갈 수 있는 역들과 가장 빨리 닿는 시각 (next_leg와 같은 규칙)."""
    trains = list(trains)
    day = int(ready_min // DAY_MIN)
    out: dict[str, float] = {}
    for d in (day - 1, day):
        for t in trains:
            if (weekday + d) % 7 not in t.days:
                continue
            boarded = False
            for name, at in t.stops:
                at += d * DAY_MIN
                if name == start:
                    boarded = ready_min <= at <= ready_min + max_wait_min
                elif boarded and at < out.get(name, float("inf")):
                    out[name] = at
    return out


def pick_hubs(origin: Point, dest: Point, groups: list[StationGroup], data: RailData, *, depart_min: float,
              weekday: int, radius_m: float, behind_ok_m: float, limit: int, arrivals: int,
              reach_min: Callable[[StationGroup], float], boarding_min: float, max_wait_min: float,
              transfer_min: float, onward_m_per_min: float, min_from_origin_m: float = 0,
              within_min: float = float("inf")) -> list[RailHub]:
    """출발지 반경 안(min_from_origin_m보다는 먼 곳), 도착지 쪽에 있는 기차역 중 대략 빠른 limit곳.

    reach_min(역)은 출발지를 떠나 그 역에 닿기까지의 시간. 내릴 역은 갈 수 있는 역(타는 역과 출발지보다 도착지에
    가까운 곳만) 중 도착지까지 대략 빠른 arrivals곳이다. 가까운 순으로 고르면 하루 몇 편뿐인 역(옥수)이 자리를
    차지한다. 탈 열차가 없거나 대략 within_min보다 오래 걸리면 뺀다.
    """
    d_origin = distance_m(origin, dest)
    out: list[RailHub] = []
    for g in groups:
        d_hub = min(distance_m(g.point, dest), d_origin)
        if (not min_from_origin_m <= distance_m(origin, g.point) <= radius_m
                or not on_the_way(origin, dest, g.point, behind_ok_m=behind_ok_m)):
            continue
        ends = []
        ready = depart_min + reach_min(g) + boarding_min
        for name, at in earliest(data.at(g.name), g.name, ready, weekday, max_wait_min).items():
            d_end = distance_m(data.points[name], dest) if name in data.points else d_hub
            if d_end < d_hub:
                ends.append((at + transfer_min + d_end / onward_m_per_min - depart_min, name))
        ends.sort()
        if ends and ends[0][0] <= within_min:
            out.append(RailHub(g, [name for _, name in ends[:arrivals]], ends[0][0]))
    out.sort(key=lambda h: (h.rough_min, h.group.key))
    return out[:limit]


def train_step(leg: RailLeg, at_station_min: float, fare: int | None) -> TransitStep:
    return TransitStep("train", leg.minutes, name=leg.name, start=leg.start, end=leg.end, line=leg.kind,
                       stops=[leg.start, leg.end], wait_min=leg.dep - at_station_min, depart_min=leg.dep,
                       arrive_min=leg.arr, fare=fare)


def join(train: TransitStep, transfer_min: float, onward: TransitPath, *, skip_lead: bool) -> TransitPath:
    """기차 → 갈아타기 → 내린 역에서 도착지까지를 한 경로로. 기차와 전철 사이에는 환승 할인이 없어 요금을 더한다.

    skip_lead: 내린 역에서 바로 전철을 타면 onward 앞쪽 도보(역 중심 → 승강장)는 갈아타는 시간에 들어 있다.
    """
    steps = list(onward.steps)
    while skip_lead and steps and steps[0].kind == "walk":
        steps.pop(0)
    steps = [train, TransitStep("walk", transfer_min), *steps]
    unknown = ("기차" if train.fare is None else "") or onward.unknown_fare
    return TransitPath(sum(s.minutes for s in steps), (train.fare or 0) + onward.fare, steps,
                       (train.fare or 0) + onward.fare_min if onward.fare_min is not None else None, unknown)


def way_back(onward: TransitPath, transfer_min: float, arrival: str, hub: str, minutes: float) -> TransitPath:
    """돌아오는 길: 도착지 → 내렸던 역(arrival) → 기차 → 차를 댄 역(hub). 열차는 시각표에서 따로 고른다."""
    back = [s.reversed() for s in reversed(onward.steps)]
    steps = [*back, TransitStep("walk", transfer_min),
             TransitStep("train", minutes, start=arrival, end=hub, stops=[arrival, hub])]
    return TransitPath(sum(s.minutes for s in steps), onward.fare, steps, None, onward.unknown_fare)
