import json

import pytest

from config import FIXTURES_DIR
from engine.models import DayType, Timetable


@pytest.fixture
def load_fixture():
    def _load(rel: str):
        path = FIXTURES_DIR / rel
        if not path.exists():
            pytest.skip(f"fixture 없음: {rel}")
        return json.loads(path.read_text(encoding="utf-8"))

    return _load


class ByDirection(dict):
    """저장된 시각표는 (노선, 역, 다음 정차역)까지만 있다. 엔진 키의 하차역은 무시하고 찾는다
    (이 시각표들은 종착역 이름으로 하차역까지 가는지 판단한다)."""

    def get(self, key, default=None):
        return super().get(tuple(key[:3]), default) if key is not None else default


def load_timetables() -> dict[tuple, Timetable]:
    """data/fixtures/timetables의 저장된 시각표 → {(노선, 역, 다음 정차역): Timetable}."""
    out = ByDirection()
    for p in (FIXTURES_DIR / "timetables").glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        key = (d["line"], d["station"], d["next"])
        by_day = {DayType(k): [(int(m), t) for m, t in v] for k, v in d["days"].items() if v}
        out[key] = Timetable(key, by_day)
    return out


def load_tmap(name: str, *, subway_only: bool = False):
    from adapters import tmap

    raw = json.loads((FIXTURES_DIR / "tmap" / name).read_text(encoding="utf-8"))
    return tmap.parse_routes(raw, subway_only=subway_only)
