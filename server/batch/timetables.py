"""지하철 시각표 적재 (TAGO 지하철정보 → subway_stations_tago, subway_timetables). PRD: 월 1회.

    python -m batch.timetables                 # 수도권 전체 (이미 받은 역은 건너뜀)
    python -m batch.timetables --refresh       # 전부 다시 받기 (월 1회 갱신)
    python -m batch.timetables --names 월롱,금촌  # 일부 역만 (확인용)

1. DB stations(1단계 역사마스터)의 역 이름으로 TAGO 역을 검색해 수도권 역(ID 접두어)만 남긴다.
2. 역마다 평일·토·일 × 상행·하행 시각표를 받는다 (역당 6건).
수도권 전체는 검색 약 650건 + 시각표 약 5,000건으로, 공공데이터포털 개발계정 하루 한도(10,000건) 안이다.
"""

import argparse
import time
from collections import Counter

from psycopg.types.json import Jsonb

from adapters import tago
from adapters.http import ExternalApiError
from db import connect, init_schema
from engine.lines import canonical_line
from engine.models import station_base
from engine.timetable_match import hhmmss_to_min

DAY_TYPES = tuple(tago.DAY_CODES)  # weekday, saturday, holiday
OTHER_REGION_PREFIXES = ("MTRBS", "MTRBG", "MTRDJ", "MTRDG", "MTRGJ",  # 부산, 부산김해, 대전, 대구, 광주
                         "MTRIA")  # 인천공항 자기부상 (운행 중단)


def station_names(conn, names: list[str] | None) -> list[str]:
    if names:
        return sorted({station_base(n) for n in names})
    rows = conn.execute("SELECT DISTINCT name FROM stations").fetchall()
    return sorted({station_base(r[0]) for r in rows})


def find_stations(names: list[str]) -> tuple[dict[str, tago.TagoStation], Counter, int]:
    found: dict[str, tago.TagoStation] = {}
    unknown: Counter = Counter()  # 수도권 목록에도, 다른 지역 목록에도 없는 접두어 (확인용)
    calls = 0
    for i, name in enumerate(names, 1):
        try:
            calls += 1
            for s in tago.parse_stations(tago.fetch_stations(name)):
                if s.is_capital:
                    found[s.tago_id] = s
                elif not s.tago_id.startswith(OTHER_REGION_PREFIXES):
                    unknown[f"{s.tago_id[:5]} {s.line} ({s.name})"] += 1
        except ExternalApiError as e:
            print(f"  역 검색 실패: {name} ({e})", flush=True)
        if i % 100 == 0:
            print(f"  역 검색 {i}/{len(names)} · 수도권 역 {len(found)}곳", flush=True)
    return found, unknown, calls


def save_stations(conn, stations: dict[str, tago.TagoStation]) -> None:
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO subway_stations_tago (tago_id, name, base_name, line_raw, line)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (tago_id) DO UPDATE SET name = EXCLUDED.name, base_name = EXCLUDED.base_name,
                   line_raw = EXCLUDED.line_raw, line = EXCLUDED.line, loaded_at = now()""",
            [(s.tago_id, s.name, station_base(s.name), s.line, canonical_line(s.line)) for s in stations.values()],
        )


def to_trains(raw: dict) -> list[list]:
    return [[hhmmss_to_min(t.dep), hhmmss_to_min(t.arr), t.terminal] for t in tago.parse_schedule(raw)]


def load_timetables(conn, ids: list[str], *, refresh: bool) -> tuple[int, int]:
    done = {r[0] for r in conn.execute(
        "SELECT tago_id FROM subway_timetables GROUP BY tago_id HAVING count(*) = %s",
        (len(DAY_TYPES) * len(tago.UP_DOWN),)).fetchall()}
    todo = ids if refresh else [i for i in ids if i not in done]
    print(f"시각표: {len(todo)}곳 받기 (이미 있는 {len(ids) - len(todo)}곳 건너뜀)", flush=True)
    calls = failed = 0
    for n, tago_id in enumerate(todo, 1):
        rows = []
        try:
            for dt in DAY_TYPES:
                for ud in tago.UP_DOWN:
                    calls += 1
                    rows.append((tago_id, dt, ud, Jsonb(to_trains(tago.fetch_schedule(tago_id, tago.DAY_CODES[dt], ud)))))
        except (ExternalApiError, ValueError, KeyError, TypeError) as e:  # 역 하나의 이상한 응답으로 전체를 멈추지 않는다
            failed += 1
            print(f"  시각표 실패: {tago_id} ({type(e).__name__}: {e})", flush=True)
            if "LIMITED_NUMBER_OF_SERVICE_REQUESTS" in str(e):
                print("  공공데이터포털 하루 호출 한도를 넘었어요. 내일 다시 실행하면 이어서 받아요.", flush=True)
                break
            continue
        with conn.transaction(), conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO subway_timetables (tago_id, day_type, up_down, trains) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (tago_id, day_type, up_down) DO UPDATE SET trains = EXCLUDED.trains, loaded_at = now()""",
                rows)
        if n % 50 == 0:
            print(f"  시각표 {n}/{len(todo)}", flush=True)
    return calls, failed


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--names", help="쉼표로 구분한 역 이름만 받기 (확인용)")
    ap.add_argument("--refresh", action="store_true", help="이미 받은 역도 다시 받기")
    args = ap.parse_args(argv)
    started = time.time()
    with connect() as conn:
        init_schema(conn)
        names = station_names(conn, args.names.split(",") if args.names else None)
        print(f"역 이름 {len(names)}개로 TAGO 역 검색", flush=True)
        stations, unknown, search_calls = find_stations(names)
        save_stations(conn, stations)
        print(f"수도권 역 {len(stations)}곳 (노선 {len({s.line for s in stations.values()})}개)", flush=True)
        if unknown:
            print("확인 필요: 수도권 여부를 모르는 역 ID 접두어 (adapters/tago.py CAPITAL_PREFIXES)", flush=True)
            for k, c in unknown.most_common(20):
                print(f"  {k} × {c}", flush=True)
        calls, failed = load_timetables(conn, sorted(stations), refresh=args.refresh)
    print(f"완료: API 호출 {search_calls + calls}건 · 실패 {failed}곳 · {time.time() - started:.0f}초", flush=True)


if __name__ == "__main__":
    main()
