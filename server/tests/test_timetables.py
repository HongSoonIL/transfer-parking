"""공공 지하철 시각표(TAGO): 파서, 방향 판단, DB 시각표. 저장된 응답(data/fixtures/tago)만 쓴다."""

import json

import pytest

from adapters import tago
from config import FIXTURES_DIR
from engine.lines import canonical_line
from engine.models import DayType, TransitStep, station_base
from engine.timetable_match import build_timetable, hhmmss_to_min, match_ratio, pick_direction, reaching_trains
from service.timetables import DbTimetables

IDS = {"월롱": "MTRKRK4K333", "금촌": "MTRKRK4K331", "금릉": "MTRKRK4K330", "운정": "MTRKRK4K329",
       "을지로입구": "MTRS12202", "시청": "MTRS12201", "충정로": "MTRS12243"}


def _trains(tago_id: str, ud: str):
    raw = json.loads((FIXTURES_DIR / f"tago/schedule_{tago_id}_01_{ud}.json").read_text(encoding="utf-8"))
    return [(hhmmss_to_min(t.dep), hhmmss_to_min(t.arr), t.terminal) for t in tago.parse_schedule(raw)]


def weekday(name: str) -> dict:
    return {ud: _trains(IDS[name], ud) for ud in tago.UP_DOWN}


def test_parse_stations_keeps_capital_only(load_fixture):
    stations = tago.parse_stations(load_fixture("tago/stations_sicheong.json"))
    capital = [s for s in stations if s.is_capital]
    assert {(s.line, s.name) for s in capital} >= {("1호선", "시청"), ("2호선", "시청")}
    assert not any(s.tago_id.startswith(("MTRBS", "MTRDJ")) for s in capital)  # 부산·대전 시청
    assert any(s.tago_id.startswith(("MTRBS", "MTRDJ")) for s in stations)


def test_parse_station_names_and_lines(load_fixture):
    s = next(s for s in tago.parse_stations(load_fixture("tago/stations_wollong.json")) if s.is_capital)
    assert s.name == "월롱(서영대학교)" and station_base(s.name) == "월롱"
    assert canonical_line(s.line) == "경의중앙선"


@pytest.mark.parametrize("raw, expected", [
    ("083200", 8 * 60 + 32), ("235730", 23 * 60 + 57.5), ("001500", 24 * 60 + 15), ("0", None), ("", None),
    ("      ", None), ("  ", None), ("08:32:00", 8 * 60 + 32), ("0832", 8 * 60 + 32),
])
def test_hhmmss_to_min(raw, expected):
    assert hhmmss_to_min(raw) == expected


@pytest.mark.parametrize("here, nxt, expected", [
    ("월롱", "금촌", "D"),  # 서울 방향
    ("금촌", "월롱", "U"),  # 문산 방향
    ("금촌", "금릉", "D"),
    ("을지로입구", "시청", "D"),  # 2호선처럼 배차가 촘촘해도 구분된다
    ("시청", "을지로입구", "U"),
    ("시청", "충정로", "D"),
    ("충정로", "시청", "U"),
])
def test_pick_direction_real_timetables(here, nxt, expected):
    assert pick_direction(weekday(here), weekday(nxt)) == expected


def test_match_ratio_gives_travel_time():
    ratio, tau = match_ratio([d for d, _, _ in _trains(IDS["월롱"], "D") if d],
                             [a or d for d, a, _ in _trains(IDS["금촌"], "D")])
    assert ratio == pytest.approx(1.0) and tau == pytest.approx(3.0, abs=0.5)


def test_match_ratio_ignores_express_skipping_next_stop():
    # A역 열차 절반(급행)이 B역을 건너뛰어도, B역에 서는 열차가 모두 맞물리면 1.0
    a = [6 * 60 + 5 * i for i in range(100)]
    b = [d + 2 for d in a[::2]]
    assert match_ratio(a, b)[0] == pytest.approx(1.0)


def test_match_ratio_counts_each_arrival_once():
    # 갈라지는 역: 출발 여러 편이 한 도착에 겹쳐도 비율이 1을 넘지 않는다
    a = [6 * 60 + 2 * i for i in range(100)]
    b = [6 * 60 + 2 + 10 * i for i in range(20)]
    assert match_ratio(a, b)[0] <= 1.0


def _later(trains, minutes):
    return [(d + minutes, d + minutes, term) for d, _, term in trains]


def test_pick_direction_trusts_many_trains_over_a_lucky_few():
    """문산역: 임진강으로 가는 하루 2편은 반대쪽 시각표와 우연히 다 맞는다. 100편이 맞는 쪽을 고른다."""
    many = [(6 * 60 + 10 * i, None, "끝") for i in range(100)]
    few = [(9 * 60, None, "끝"), (17 * 60, None, "끝")]
    assert pick_direction({"U": few, "D": many}, {"U": _later(few, 5), "D": _later(many, 5)}) == "D"


def test_pick_direction_allows_uneven_travel_times():
    """공항철도는 열차마다 역 사이 시간이 달라 12%쯤 어긋난다."""
    many = [(6 * 60 + 10 * i, None, "끝") for i in range(100)]
    arrivals = [d + (7 if i % 8 == 0 else 5) for i, (d, _, _) in enumerate(many)]
    assert pick_direction({"D": many}, {"D": [(at, at, "끝") for at in arrivals]}) == "D"


def _uneven(step: int, mod: int, n: int = 120) -> list[float]:
    """배차 간격이 4~15분으로 들쭉날쭉한 출발 시각."""
    return [6 * 60 + sum(4 + k * step % mod for k in range(i)) for i in range(n)]


def test_pick_direction_over_a_stop_that_express_trains_skip():
    """평택 → 서정리(급행의 다음 역): 사이에 서는 보통 열차는 3분 더 걸려 급행과 함께 맞물리지 않는다 (맞는 쪽도 0.7대)."""
    up, down = _uneven(7, 11, 90), _uneven(5, 12, 90)
    here = {"U": [(t, None, "끝") for t in up], "D": [(t, None, "끝") for t in down]}
    there = {"U": [(t + (8 if i % 4 == 0 else 11),) * 2 + ("끝",) for i, t in enumerate(up)],
             "D": [(t - 9, t - 9, "끝") for t in down]}  # 반대쪽은 서정리를 먼저 지난다
    ratio = match_ratio(up, [t for t, _, _ in there["U"]])[0]
    assert 0.6 < ratio < 0.85
    assert pick_direction(here, there) == "U"


def test_pick_direction_ambiguous_returns_none():
    # 하루 종일 배차 간격이 같은 가상의 노선: 양방향이 똑같이 맞아 보이면 판단하지 않는다
    reg = [(6 * 60 + 4 * i, None, "끝") for i in range(200)]
    shifted = [(d + 2, d + 2, "끝") for d, _, _ in reg]
    assert pick_direction({"U": reg, "D": reg}, {"U": shifted, "D": shifted}) is None
    assert pick_direction({}, {}) is None


def test_build_timetable_saturday_falls_back_to_holiday():
    tt = build_timetable(("경의중앙선", "월롱", "금촌"), {
        DayType.WEEKDAY: [(400.0, None, "서울역"), (None, 450.0, "월롱")],  # 이 역 종착 열차는 출발 시각이 없다
        DayType.SATURDAY: [],
        DayType.HOLIDAY: [(420.0, None, "용산")],
    })
    assert tt.by_day[DayType.WEEKDAY] == [(400.0, "서울역")]
    assert tt.by_day[DayType.SATURDAY] == tt.by_day[DayType.HOLIDAY] == [(420.0, "용산")]
    assert build_timetable(("x",), {DayType.WEEKDAY: []}) is None


class FakeConn:
    """DbTimetables가 보내는 SELECT 하나를 저장된 시각표로 흉내 낸다 (평일만)."""

    def __init__(self, line_of: dict[str, str]):
        self.line_of = line_of
        self.queries = 0

    def execute(self, sql, params):
        self.queries += 1
        line, base = params
        rows = []
        if base in IDS and self.line_of.get(base) == line:
            rows = [("weekday", ud, [list(t) for t in _trains(IDS[base], ud)]) for ud in tago.UP_DOWN]
        return type("R", (), {"fetchall": lambda _self: rows})()


def test_db_timetables_resolves_engine_key():
    conn = FakeConn({n: "경의중앙선" for n in ("월롱", "금촌", "금릉", "운정")})
    src = DbTimetables(conn)
    step = TransitStep("subway", 27, start="월롱", end="대곡", line="경의중앙선",
                       stops=["월롱", "금촌", "금릉", "운정", "야당", "탄현", "대곡"])
    tt = src.timetable(step.timetable_key)
    assert tt is not None and tt.key == ("경의중앙선", "월롱", "금촌", "대곡")
    terminals = {t for _, t in tt.by_day[DayType.WEEKDAY]}
    assert "문산" not in terminals and "서울역" in terminals  # 하행(서울 방향)을 골랐다
    assert DayType.SATURDAY not in tt.by_day  # 평일만 넣은 가짜 DB
    # 같은 키는 다시 조회하지 않는다
    n = conn.queries
    assert src.timetable(step.timetable_key) is tt and conn.queries == n
    # 노선이 다르면 없음
    assert src.timetable(("4호선", "월롱", "금촌", "대곡")) is None


def test_reaching_trains_uses_end_station_not_terminal_name():
    # 탑승역 출발 10편. 종착역 표기는 운영사 경계 '지축'이지만 짝수 편은 하차역(삼송)까지 25분 뒤 도착한다.
    # 홀수 편은 정말 지축에서 끝나 삼송 도착 기록이 없다.
    a = [(22 * 60 + 6 * i, None, "지축") for i in range(10)]
    e_arr = [(None, d + 25, "대화") for d, _, _ in a[::2]]
    reach = reaching_trains(a, {"D": e_arr, "U": []}, "삼송", hint_min=25)
    assert [d for d, _, _ in reach] == [d for d, _, _ in a[::2]]
    assert all(t == "삼송" for _, _, t in reach)


def test_reaching_trains_keeps_express():
    # 보통 열차는 30분, 급행은 22분 걸린다. 둘 다 하차역에 도착하므로 남긴다
    local = [(6 * 60 + 10 * i, None, "용문") for i in range(20)]
    express = [(6 * 60 + 5 + 30 * i, None, "용문") for i in range(5)]
    e = [(None, d + 30, "용문") for d, _, _ in local] + [(None, d + 22, "용문") for d, _, _ in express]
    reach = reaching_trains(local + express, {"U": e}, "청량리", hint_min=30)
    assert len(reach) == 25


def test_reaching_trains_without_end_data_returns_none():
    a = [(6 * 60 + 5 * i, None, "문산") for i in range(10)]
    assert reaching_trains(a, {}, "월롱") is None
    assert reaching_trains(a, {"U": [(None, 100.0, "x")]}, "월롱") is None  # 거의 안 맞물림


def test_reaching_trains_real_gyeongui():
    # 월롱 → 운정(서울 방향): 월롱에서 서울 방향으로 떠나는 열차는 모두 운정을 지난다
    reach = reaching_trains(_trains(IDS["월롱"], "D"), weekday("운정"), "운정")
    deps = [d for d, _, _ in _trains(IDS["월롱"], "D") if d is not None]
    assert reach is not None and len(reach) >= 0.95 * len(deps)
