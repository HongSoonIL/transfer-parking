"""ODsay LAB 대중교통 API.

- searchPubTransPathT: 대중교통 경로. 출발 시각을 받지 않는다 (시각과 무관한 대표 경로).
- subwayTimeTable: 역·방향별 지하철 시각표. 막차 계산에 쓴다.
"""

import re

from config import env
from engine.models import DayType, Point, Timetable, TransitPath, TransitStep

from .http import ExternalApiError, get_json

BASE = "https://api.odsay.com/v1/api"

WALK, SUBWAY, BUS = 3, 1, 2
SEARCH_ALL, SEARCH_SUBWAY = 0, 1


class NoRouteError(ExternalApiError):
    """경로 없음 (출발·도착이 너무 가깝거나 대중교통이 닿지 않음)."""


def fetch_paths(start: Point, end: Point, *, subway_only: bool = False) -> dict:
    key = env("ODSAY_API_KEY")
    raw = get_json(f"{BASE}/searchPubTransPathT", secret=key, params={
        "SX": start.lng, "SY": start.lat, "EX": end.lng, "EY": end.lat,
        "SearchPathType": SEARCH_SUBWAY if subway_only else SEARCH_ALL,
        "apiKey": key,
    })
    _raise_error(raw)
    return raw


def fetch_timetable(station_id: int, way_code: int) -> dict:
    key = env("ODSAY_API_KEY")
    raw = get_json(f"{BASE}/subwayTimeTable", secret=key,
                   params={"stationID": station_id, "wayCode": way_code, "apiKey": key})
    _raise_error(raw)
    return raw


def _raise_error(raw: dict) -> None:
    err = raw.get("error")
    if not err:
        return
    if isinstance(err, list):
        err = err[0] if err else {}
    code = str(err.get("code", ""))
    msg = err.get("message") or err.get("msg") or ""
    if code == "429":
        raise ExternalApiError(f"ODsay 일일 호출 한도를 넘었어요 ({msg}). 캐시된 경로만 계산돼요")
    if code in ("-98", "-99", "3", "4", "5", "6"):  # 근거리, 검색 결과 없음, 출·도착 정류장 없음 등
        raise NoRouteError(f"ODsay {code}: {msg}")
    raise ExternalApiError(f"ODsay {code}: {msg}")


def _step(sp: dict) -> TransitStep:
    kind = {WALK: "walk", SUBWAY: "subway", BUS: "bus"}.get(sp.get("trafficType"), "walk")
    minutes = float(sp.get("sectionTime") or 0)
    if kind == "walk":
        return TransitStep("walk", minutes)
    lane = (sp.get("lane") or [{}])[0]
    name = lane.get("name") if kind == "subway" else f"버스 {lane.get('busNo', '')}".strip()
    stops = [s.get("stationName", "") for s in (sp.get("passStopList") or {}).get("stations", [])]
    return TransitStep(
        kind, minutes, name=name or "", start=sp.get("startName", ""), end=sp.get("endName", ""),
        station_id=sp.get("startID") if kind == "subway" else None,
        way_code=sp.get("wayCode") if kind == "subway" else None,
        stops=stops,
        interval_min=float(sp["intervalTime"]) if sp.get("intervalTime") else None,
    )


def parse_paths(raw: dict) -> list[TransitPath]:
    result = raw.get("result") or {}
    paths = []
    for p in result.get("path", []):
        info = p.get("info", {})
        paths.append(TransitPath(
            total_min=float(info.get("totalTime", 0)),
            fare=int(info.get("payment") or 0),
            steps=[_step(sp) for sp in p.get("subPath", [])],
        ))
    if not paths:
        raise NoRouteError("ODsay: 경로 없음")
    return paths


_ENTRY = re.compile(r"(\d{1,2})\(([^)]*)\)")
_DAY_KEYS = {DayType.WEEKDAY: "OrdList", DayType.SATURDAY: "SatList", DayType.HOLIDAY: "SunList"}
SERVICE_DAY_START_HOUR = 4  # 0~3시 열차는 전날 운행의 연장으로 본다


def parse_timetable(raw: dict, way_code: int) -> Timetable:
    r = raw.get("result") or {}
    direction = "up" if way_code == 1 else "down"
    by_day: dict[DayType, list[tuple[int, str]]] = {}
    for dt, k in _DAY_KEYS.items():
        rows = ((r.get(k) or {}).get(direction) or {}).get("time") or []
        trains = []
        for row in rows:
            hour = int(row.get("Idx"))
            if hour < SERVICE_DAY_START_HOUR:
                hour += 24
            for minute, terminal in _ENTRY.findall(row.get("list") or ""):
                trains.append((hour * 60 + int(minute), terminal.strip()))
        if trains:
            by_day[dt] = sorted(trains)
    return Timetable(station_id=int(r.get("stationID", 0)), way_code=way_code, by_day=by_day)
