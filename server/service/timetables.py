"""DB 지하철 시각표 (batch.timetables가 적재한 TAGO 시각표).

엔진 키 (노선, 탑승역, 다음 정차역, 하차역) → 그 방향, 그 하차역까지 가는 열차의 시각표.
- 방향(상행·하행)은 탑승역과 다음 정차역의 평일 시각표로 정한다 (engine.timetable_match.pick_direction).
  판단이 애매하면 None을 돌려주고, 플래너는 배차 간격 초기값으로 계산한다.
- 하차역까지 가는지는 하차역 시각표로 확인한다 (engine.timetable_match.reaching_trains).
  TAGO 종착역은 운영사 경계에서 끊겨 적혀(3호선 '지축'행이 삼송까지 감) 이름으로는 판단할 수 없다.
"""

from collections import defaultdict

from engine.models import DayType, Timetable
from engine.timetable_match import Train, build_timetable, pick_direction, reaching_trains


class DbTimetables:
    def __init__(self, conn):
        self.conn = conn
        self._memo: dict[tuple, Timetable | None] = {}

    def _rows(self, line: str, base_name: str) -> dict[DayType, dict[str, list[Train]]]:
        """{요일: {U|D: 열차들}}. 같은 이름·노선의 TAGO 역이 여럿이면 합친다."""
        out: dict[DayType, dict[str, list[Train]]] = defaultdict(lambda: defaultdict(list))
        rows = self.conn.execute(
            """SELECT t.day_type, t.up_down, t.trains FROM subway_stations_tago s
               JOIN subway_timetables t USING (tago_id) WHERE s.line = %s AND s.base_name = %s""",
            (line, base_name)).fetchall()
        for day, ud, trains in rows:
            out[DayType(day)][ud].extend((d, a, term) for d, a, term in trains)
        return out

    def timetable(self, key: tuple, hint_min: float | None = None) -> Timetable | None:
        """hint_min: 경로 API의 구간(탑승역→하차역) 소요시간. 하차역 도착을 맞출 때 단서로 쓴다."""
        if key not in self._memo:
            self._memo[key] = self._load(key, hint_min)
        return self._memo[key]

    def _load(self, key: tuple, hint_min: float | None) -> Timetable | None:
        line, here, nxt = key[:3]
        end = key[3] if len(key) > 3 else nxt
        a, b = self._rows(line, here), self._rows(line, nxt)
        if not a or not b:
            return None
        ud = pick_direction(a.get(DayType.WEEKDAY, {}), b.get(DayType.WEEKDAY, {}))
        if ud is None:
            return None
        by_day = {dt: dirs.get(ud, []) for dt, dirs in a.items()}
        if end != nxt:
            e = self._rows(line, end)
            for dt, trains in by_day.items():
                e_day = e.get(dt) or (e.get(DayType.HOLIDAY) if dt == DayType.SATURDAY else None)
                if trains and e_day:
                    reach = reaching_trains(trains, e_day, end, hint_min)
                    if reach is not None:
                        by_day[dt] = reach
        return build_timetable(key, by_day)
