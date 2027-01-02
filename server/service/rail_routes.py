"""기차로 갈아타는 길 (PRD 계산 로직 1·2·7). 코레일 시각표로 탈 열차를 고르고, 내린 역부터는 대중교통 경로를 잇는다.

내린 역 → 도착지 대중교통은 기차역마다 한 번만 조회한다 (여러 기차역이 같은 역에서 내리면 게이트웨이 캐시가 외부 호출을
한 번으로 줄인다). 플랜 B와 '자리 없어요'에서 늦게 닿아 탈 열차를 다시 고를 때는 새로 조회하지 않는다.
"""

import logging
from collections.abc import Callable
from dataclasses import replace

import config
from adapters.http import ExternalApiError, QuotaExceededError
from engine.deadline import Trains
from engine.hubs import distance_m
from engine.models import Point, StationGroup, TransitPath, TransitStep
from engine.rail import RailData, RailHub, join, legs, next_leg, pick_hubs, train_step, way_back
from engine.transit import NoRideLeft, Outbound, outbound, starts_here

log = logging.getLogger(__name__)


class RailRoutes:
    """한 검색의 기차 계산. 시각은 출발일 0시 기준 분, 요일은 월=0 … 일=6 (공휴일은 일요일로 본다)."""

    def __init__(self, data: RailData, dest: Point, *, weekday: int, weekday_back: int,
                 find: Callable[[Point, float], list[TransitPath]],
                 best: Callable[[list[TransitPath], str, float], Outbound]):
        """find(역 좌표, 분): 도착지까지 대중교통 경로 (외부 조회). best(경로들, 역 이름, 분): 대기까지 더해 가장 빠른 것."""
        self.data = data
        self.dest = dest
        self.weekday, self.weekday_back = weekday, weekday_back
        self._find, self._best = find, best
        self._arrivals: dict[str, list[str]] = {}  # 타는 역 → 내릴 역 후보
        # (타는 역, 내린 역) → 도착지까지 경로들. 타는 역마다 내리는 시각이 달라 (출퇴근·심야 노선) 따로 둔다
        self._onward: dict[tuple[str, str], list[TransitPath]] = {}

    def hubs(self, origin: Point, groups: list[StationGroup], depart_min: float,
             reach_min: Callable[[StationGroup], float], *, radius_m: float, limit: int, min_from_origin_m: float = 0,
             within_min: float = float("inf")) -> list[RailHub]:
        """대략 빠른 기차역 limit곳 (외부 조회 없음, engine.rail.pick_hubs)."""
        found = pick_hubs(origin, self.dest, groups, self.data, depart_min=depart_min, weekday=self.weekday,
                          min_from_origin_m=min_from_origin_m, radius_m=radius_m,
                          behind_ok_m=config.HUB_BEHIND_OK_M, limit=limit,
                          arrivals=config.RAIL_ARRIVALS, reach_min=reach_min, within_min=within_min,
                          boarding_min=config.RAIL_BOARDING_MIN, max_wait_min=config.RAIL_MAX_WAIT_MIN,
                          transfer_min=config.RAIL_TRANSFER_MIN, onward_m_per_min=config.RAIL_ONWARD_M_PER_MIN)
        for h in found:
            self._arrivals[h.group.name] = list(dict.fromkeys([*self._arrivals.get(h.group.name, []), *h.arrivals]))
        return found

    def _onward_paths(self, hub: str, arrival: str, at_min: float) -> list[TransitPath]:
        """내린 역 → 도착지. 걸어갈 거리면 조회하지 않는다. 경로가 없으면 빈 목록."""
        key = (hub, arrival)
        if key not in self._onward:
            point = self.data.points[arrival]
            straight = distance_m(point, self.dest)
            if straight <= config.RAIL_WALK_TO_DEST_M:
                walk = straight * config.WALK_DETOUR_FACTOR / config.WALK_SPEED_M_PER_MIN
                self._onward[key] = [TransitPath(walk, 0, [TransitStep("walk", walk)])]
            else:
                try:
                    self._onward[key] = self._find(point, at_min)
                except QuotaExceededError:
                    raise
                except ExternalApiError as e:
                    log.info("기차역 %s에서 도착지까지 경로 없음: %s", arrival, e)
                    self._onward[key] = []
        return self._onward[key]

    def outbound(self, hub: str, at_min: float, *, known_only: bool = False) -> Outbound | None:
        """at_min에 hub역에 닿았을 때 도착지까지 가장 빠른 길. 탈 기차가 없으면 None.

        known_only: 이미 조회한 내릴 역만 본다 (플랜 B·'자리 없어요'에서 탈 열차만 다시 고를 때).
        """
        best = None
        for arrival in self._arrivals.get(hub, []):
            if known_only and (hub, arrival) not in self._onward:
                continue
            leg = next_leg(self.data.at(hub), hub, arrival, at_min + config.RAIL_BOARDING_MIN, self.weekday,
                           config.RAIL_MAX_WAIT_MIN)
            if leg is None:
                continue
            ready = leg.arr + config.RAIL_TRANSFER_MIN
            paths = self._onward_paths(hub, arrival, ready)
            if not paths:
                continue
            try:
                onward = self._best(paths, arrival, ready)
            except NoRideLeft:  # 내린 역에서 막차가 끊겼다
                continue
            train = train_step(leg, at_min, self.data.fare(leg.kind, hub, arrival))
            path = join(train, config.RAIL_TRANSFER_MIN, _with_first_wait(onward),
                        skip_lead=starts_here(onward.path, arrival))
            out = outbound(path, hub, at_min, {}, None, config.TRANSIT_WAIT_FACTOR)
            if best is None or (out.minutes, out.path.fare) < (best.minutes, best.path.fare):
                best = out
        return best

    def back(self, hub: str) -> tuple[list[TransitPath], Trains]:
        """도착지 → hub역으로 돌아오는 길들과 그날의 기차들 (귀가 마감 계산용). 지하철로 기차역까지 가는 길을 먼저 본다."""
        paths: list[TransitPath] = []
        trains: Trains = {}
        for arrival in self._arrivals.get(hub, []):
            if not (onward := self._onward.get((hub, arrival))):
                continue
            options = legs(self.data.at(arrival), arrival, hub, self.weekday_back)
            trains[(arrival, hub)] = options
            minutes = min((l.minutes for l in options), default=0.0)
            known = sorted(onward, key=lambda p: any(s.kind == "bus" for s in p.steps))
            paths += [way_back(p, config.RAIL_TRANSFER_MIN, arrival, hub, minutes)
                      for p in known[: config.RETURN_PATHS_FOR_LAST_TRAIN]]
        return paths, trains


def _with_first_wait(out: Outbound) -> TransitPath:
    """처음 타는 것의 대기(시각표로 구한 값)를 경로에 적어 둔다. 함께 쓰는 원래 경로는 바꾸지 않는다."""
    steps = list(out.path.steps)
    for i, s in enumerate(steps):
        if s.kind != "walk":
            steps[i] = replace(s, wait_min=out.first_wait)
            break
    return replace(out.path, steps=steps)
