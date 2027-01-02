"""기차 시각표·운임·역 적재 (코레일 홈페이지 공개 파일 → rail_stations, rail_trains, rail_fares). 시각표가 바뀔 때 한 번.

    python -m batch.rail              # 받아 둔 파일이 있으면 다시 쓴다
    python -m batch.rail --refresh    # 게시판에서 새로 받기 (시각표가 바뀌었을 때, 1년에 몇 번)

1. 열차시각표 게시판(adapters/korail.py)에서 지금 쓰는 파일을 골라 data/raw/rail/에 받는다.
   기준일이 오늘 이전인 것 중 최신이고, 임시열차·관광열차는 뺀다.
2. 파일을 읽어 열차마다 서는 역과 시각, 다니는 요일을 만든다 (batch/rail_files.py).
3. 역 좌표는 카카오 로컬(기차역 분류)과 DB 지하철역에서 찾고, 앞뒤 역까지의 거리로 맞는 곳을 고른다.
   이름이 같은 다른 역(밀양 상동 / 부천 상동)이 있어 이름만으로 정하지 않는다.
4. 주차장 데이터에 쓸 만한 주차장이 없는 기차역(감곡장호원, 안중 …)은 카카오 로컬 '주차장' 분류에서 그 역 주차장만
   찾아 parking_lots에 넣는다 (source 'rail_station', 면수·요금은 모름).
카카오 결과는 data/raw/cache/rail_*.json에 저장해 다시 쓴다 (커밋하지 않음).
"""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from psycopg.types.json import Jsonb

import config
from adapters import kakao, korail
from adapters.http import ExternalApiError
from db import connect, init_schema
from engine.hubs import distance_m, has_station_name
from engine.models import Point, station_base
from engine.rail import ITX, ITXC, KTX, MUGUNGHWA

from . import rail_files as rf
from .rail_files import TrainRow

CACHE = config.RAW_DIR / "cache"
FILES = config.RAW_DIR / "rail"

# 지금 쓰는 글을 고르는 제목 규칙
TIMETABLES = {"general": r"^일반열차.*시간표", "ktx": r"^KTX.*시간표", "itx_cheongchun": r"청춘.*(시각표|시간표)"}
FARES = {KTX: r"^KTX\s*운임표", ITX: r"^일반열차.*ITX.*운임표", MUGUNGHWA: r"^일반열차.*무궁화.*운임표",
         ITXC: r"청춘.*운임표"}
SKIP_TITLE = ("임시", "관광")

SAME_PLACE_M = 1_500  # 카카오 기차역과 DB 지하철역이 이 안이면 같은 곳
MAX_KMH = {"ktx": 310, "other": 165}  # 두 역 사이 직선거리 ÷ 걸린 시간이 이보다 빠르면 좌표가 틀린 것
LOT_RADIUS_M = 700  # 기차역에서 이 직선거리 안의 주차장만 찾는다
SAME_LOT_M = 50  # 이 안에 이미 아는 주차장이 있으면 같은 주차장으로 본다
KAKAO_WORKERS = 4  # 카카오 로컬을 동시에 부르는 수
# 역 이름 뒤에 이 말만 붙은 곳을 역 주차장으로 본다. '서울역센트럴자이아파트 주차장'·'상봉역지점 주차장' 같은 건물은 뺀다
_LOT_WORDS = (r"KTX|SRT|공항철도|공영|환승|임시|고객|광장|제?\d+|[A-Z]|구역|[동서남북](?:부|측|편|쪽)?|출구|앞|"
              r"노외|노상|지상|지하|하방|선상|유료|무료|타워|주차장")


# ---------- 게시판 → 파일 ----------
def current_files(refresh: bool, today: date) -> dict[str, list[tuple[str, Path]]]:
    """{'ktx': [(제목, 경로)], 'fare_ktx': …}. 받은 적 없거나 refresh면 게시판에서 받는다."""
    index = FILES / "index.json"
    if index.exists() and not refresh:
        saved = json.loads(index.read_text(encoding="utf-8"))
        return {k: [(title, FILES / name) for title, name in v] for k, v in saved.items()}
    posts = [p for p in korail.parse_board(korail.fetch_board()) if not any(w in p.title for w in SKIP_TITLE)]
    out: dict[str, list[tuple[str, Path]]] = {}
    FILES.mkdir(parents=True, exist_ok=True)
    for prefix, kind, wanted in (("", "시간표", TIMETABLES), ("fare_", "운임", FARES)):
        for name, pattern in wanted.items():
            found = rf.latest([p for p in posts if p.kind == kind], pattern, today)
            if not found:
                raise SystemExit(f"게시판에서 '{name}' {kind} 글을 찾지 못했어요. 제목이 바뀌었는지 확인하세요: {korail.PAGE_URL}")
            for i, post in enumerate(found):
                path = FILES / f"{prefix}{name}_{i}{Path(post.files[0]).suffix.lower()}"
                path.write_bytes(korail.fetch_file(post.files[0]))
                out.setdefault(prefix + name, []).append((post.title, path))
                print(f"  받음: {post.title}", flush=True)
    for p in posts:
        d = rf.title_date(p.title)
        if d and d > today and any(k in p.title for k in ("KTX", "일반열차", "청춘")):
            print(f"  곧 바뀌는 자료: {p.title} → 그날 뒤에 --refresh로 다시 실행하세요", flush=True)
    index.write_text(json.dumps({k: [(t, p.name) for t, p in v] for k, v in out.items()}, ensure_ascii=False),
                     encoding="utf-8")
    return out


def read_trains(files: dict[str, list[tuple[str, Path]]]) -> list[tuple[TrainRow, date | None]]:
    """(열차, 시각표 기준일) 목록."""
    rows: list[TrainRow] = []
    basis: dict[str, date | None] = {}
    for key in TIMETABLES:
        for title, path in files[key]:
            sheets = rf.read_workbook(path)
            if key == "general":
                got = rf.parse_general(sheets)
            elif key == "ktx":
                got = rf.parse_ktx(sheets)
            else:
                days = rf.WEEKEND if "휴일" in title and "평일" not in title else rf.WEEKDAYS if "평일" in title else rf.ALL_DAYS
                got = rf.parse_itx_cheongchun(sheets, days)
            for t in got:
                basis.setdefault(t.no, rf.title_date(title))
            rows += got
            print(f"  {title}: {len(got)}줄", flush=True)
    return [(t, basis.get(t.no)) for t in rf.merge_trains(rows)]


# ---------- 역 좌표 ----------
Gap = dict[tuple[str, str], tuple[int, str]]  # 이웃한 두 역(가나다순) → (가장 짧게 걸린 분, 빠르기 구분)


def gaps(trains: Iterable[TrainRow]) -> Gap:
    """이어서 서는 두 역 사이의 가장 짧은 시간."""
    out: Gap = {}
    for t in trains:
        speed = "ktx" if t.kind.startswith(("KTX", "SRT")) else "other"
        for (a, am), (b, bm) in zip(t.stops, t.stops[1:]):
            key, m = tuple(sorted((a, b))), bm - am
            have = out.get(key)
            # 같은 구간을 KTX와 일반열차가 모두 가면 KTX 기준으로 본다
            if have is None or (speed == "ktx", -m) > (have[1] == "ktx", -have[0]):
                out[key] = (m, speed)
    return out


def too_fast(a: Point, b: Point, minutes: int, speed: str) -> bool:
    """시각표는 분 단위로 잘려 있어 1분을 더해 준다."""
    return distance_m(a, b) / 1000 / ((minutes + 1) / 60) > MAX_KMH[speed]


def choose_places(candidates: dict[str, list[Point]], trains: list[TrainRow]) -> tuple[dict[str, Point], list[str]]:
    """역마다 좌표 하나를 고른다: 후보가 여럿이면 앞뒤 역에서 가까운 쪽. (고른 좌표, 시각표와 맞지 않아 버린 역)."""
    near: dict[str, set[str]] = defaultdict(set)
    gap = gaps(trains)
    for a, b in gap:
        near[a].add(b)
        near[b].add(a)
    placed = {n: c[0] for n, c in candidates.items() if len(c) == 1}
    todo = {n for n, c in candidates.items() if len(c) > 1}
    while todo:
        name = max(sorted(todo), key=lambda n: sum(x in placed for x in near[n]))
        around = [placed[x] for x in sorted(near[name]) if x in placed]
        placed[name] = min(candidates[name], key=lambda p: sum(distance_m(p, q) for q in around))
        todo.discard(name)
    dropped: list[str] = []
    while True:
        bad: Counter = Counter()
        for (a, b), (m, speed) in gap.items():
            if a in placed and b in placed and too_fast(placed[a], placed[b], m, speed):
                bad[a] += 1
                bad[b] += 1
        if not bad:
            return placed, dropped
        worst = max(sorted(bad), key=lambda n: bad[n] / len(near[n]))
        dropped.append(worst)
        del placed[worst]


def _merge_points(points: Iterable[Point]) -> list[Point]:
    out: list[Point] = []
    for p in points:
        if all(distance_m(p, q) > SAME_PLACE_M for q in out):
            out.append(p)
    return out


Places = list[tuple[str, Point, str]]  # (장소명, 좌표, 주소)


def search_places(name: str, keys: Iterable[str], fetch: Callable[[str], Places], refresh: bool) -> dict[str, Places]:
    """카카오 로컬 검색을 몇 건씩 함께 부르고 data/raw/cache/{name}.json에 남긴다. 이미 있는 것은 다시 부르지 않는다."""
    path = CACHE / f"{name}.json"
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() and not refresh else {}
    keys = list(dict.fromkeys(keys))
    todo = [k for k in keys if k not in cache]
    try:
        with ThreadPoolExecutor(KAKAO_WORKERS) as pool:
            for key, found in zip(todo, pool.map(fetch, todo)):
                cache[key] = [[n, p.lat, p.lng, a] for n, p, a in found]
    except (ExternalApiError, RuntimeError) as e:  # RuntimeError: .env에 키 없음
        raise SystemExit(f"카카오 로컬 검색에 실패했어요 (다시 실행하면 이어서 찾아요): {e}") from e
    finally:
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    print(f"  카카오 로컬 {len(todo)}건 호출 (저장해 둔 것 {len(keys) - len(todo)}건)", flush=True)
    return {k: [(n, Point(lat, lng), a) for n, lat, lng, a in cache[k]] for k in keys}


def subway_points(conn) -> dict[str, list[Point]]:
    out: dict[str, list[Point]] = defaultdict(list)
    for name, lat, lng in conn.execute(
            "SELECT name, ST_Y(geom::geometry), ST_X(geom::geometry) FROM stations ORDER BY station_id"):
        out[station_base(name)].append(Point(lat, lng))
    return out


def find_places(conn, trains: list[TrainRow], refresh: bool) -> tuple[dict[str, Point], list[str], list[str]]:
    names = sorted({n for t in trains for n, _ in t.stops})
    places = search_places("rail_places", (station_base(n) for n in names),
                           lambda base: kakao.parse_rail_stations(kakao.fetch_keyword(f"{base}역", size=15), base),
                           refresh)
    subway = subway_points(conn)
    found: dict[str, list[Point]] = {}
    for n in names:
        base = station_base(n)
        if points := _merge_points([*(p for _, p, _ in places[base]), *subway.get(base, [])]):
            found[n] = points
    placed, dropped = choose_places(found, trains)
    return placed, dropped, [n for n in names if n not in found]


# ---------- 주차장 데이터가 없는 기차역 ----------
def stations_without_lots(conn, places: dict[str, Point]) -> list[str]:
    """걸어갈 거리에 부설이 아닌 30면 이상 주차장도, 이름에 그 역이 들어간 주차장도 없는 기차역."""
    out = []
    for name, p in sorted(places.items()):
        rows = conn.execute(
            """SELECT name, lot_type, capacity, ST_Distance(geom, ST_SetSRID(ST_MakePoint(%(x)s, %(y)s), 4326)::geography)
               FROM parking_lots WHERE source <> 'rail_station'
               AND ST_DWithin(geom, ST_SetSRID(ST_MakePoint(%(x)s, %(y)s), 4326)::geography, %(r)s)""",
            {"x": p.lng, "y": p.lat, "r": config.TRANSFER_LINK_LIMIT_M}).fetchall()
        walk_m = config.MATCH_WALK_LIMIT_M / config.WALK_DETOUR_FACTOR
        if not any(has_station_name(n, station_base(name))
                   or (d <= walk_m and kind != "부설" and (cap or 0) >= config.LOT_MIN_CAPACITY)
                   for n, kind, cap, d in rows):
            out.append(name)
    return out


def is_station_lot(name: str, station: str) -> bool:
    """역 주차장 이름인지: '감곡장호원역 제1주차장', 'KTX오송역 B주차장', '오송역(KTX) 8구역 주차장'."""
    base = re.escape(station_base(station))
    return re.fullmatch(rf"(?:KTX\s*)?{base}역(?:{_LOT_WORDS}|[()\s·-])*주차장", name.strip()) is not None


def station_lots(station: str, at: Point, places: Places, known: Iterable[Point] = ()) -> Places:
    """검색된 주차장 중 그 역 주차장만 (가까운 아무 주차장을 고르지 않는다)."""
    out: Places = []
    taken = list(known)
    for name, p, address in places:
        if (is_station_lot(name, station) and distance_m(at, p) <= LOT_RADIUS_M
                and all(distance_m(p, q) > SAME_LOT_M for q in taken)):
            taken.append(p)
            out.append((name, p, address))
    return out


def find_lots(conn, places: dict[str, Point], refresh: bool) -> Places:
    todo = stations_without_lots(conn, places)
    found = search_places("rail_lots", todo, lambda n: kakao.parse_keyword(kakao.fetch_keyword(
        f"{station_base(n)}역 주차장", near=places[n], radius_m=LOT_RADIUS_M, category=kakao.PARKING_CATEGORY, size=15)),
        refresh)
    lots: Places = []
    for n in todo:
        lots += station_lots(n, places[n], found[n], [p for _, p, _ in lots])
    print(f"  주차장이 없던 기차역 {len(todo)}곳 중 {sum(1 for n in todo if station_lots(n, places[n], found[n]))}곳에서 "
          f"주차장 {len(lots)}곳을 찾음", flush=True)
    return lots


# ---------- 저장 ----------
def days_text(days: frozenset[int]) -> str:
    return "".join("1" if i in days else "0" for i in range(7))


def lot_key(name: str, p: Point) -> str:
    return hashlib.sha1(f"{name}|{p.lat:.5f},{p.lng:.5f}".encode()).hexdigest()[:12]


def save(conn, places: dict[str, Point], trains: list[tuple[TrainRow, date | None]],
         fares: dict[tuple[str, str, str], int], lots: Places) -> None:
    with conn.transaction():
        conn.execute("TRUNCATE rail_stations, rail_trains, rail_fares")
        conn.execute("DELETE FROM parking_lots WHERE source = 'rail_station'")
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO parking_lots (lot_id, source, source_id, name, address, geom) VALUES "
                            "(%s, 'rail_station', %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography)",
                            [(f"rail_station:{lot_key(n, p)}", lot_key(n, p), n, a or None, p.lng, p.lat)
                             for n, p, a in lots])
            cur.executemany("INSERT INTO rail_stations (name, geom) VALUES "
                            "(%s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography)",
                            [(n, p.lng, p.lat) for n, p in sorted(places.items())])
            cur.executemany("INSERT INTO rail_trains (train_no, days, kind, stops, basis_date) VALUES (%s, %s, %s, %s, %s)",
                            [(t.no, days_text(t.days), t.kind, Jsonb(t.stops), d) for t, d in trains])
            cur.executemany("INSERT INTO rail_fares (fare_group, station_a, station_b, fare) VALUES (%s, %s, %s, %s)",
                            [(*k, won) for k, won in sorted(fares.items())])


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="게시판에서 파일을 새로 받고 역 좌표도 다시 찾기")
    args = ap.parse_args(argv)
    print("1) 코레일 시각표·운임 파일")
    try:
        files = current_files(args.refresh, date.today())
    except ExternalApiError as e:
        raise SystemExit(f"코레일 게시판에서 받지 못했어요: {e}") from e
    print("2) 읽기")
    trains = read_trains(files)
    rows = [t for t, _ in trains]
    print(f"  열차 {len(trains)}편: {', '.join(f'{k} {c}' for k, c in Counter(t.kind for t in rows).most_common())}")
    itxc_days = {d for t in rows if t.kind == "ITX-청춘" for d in t.days}
    if itxc_days != rf.ALL_DAYS:
        print("  확인 필요: ITX-청춘의 평일이나 휴일 시각표가 빠졌어요")
    fares = {(g, a, b): won for g in FARES for _, path in files[f"fare_{g}"]
             for (a, b), won in rf.parse_fares(rf.read_workbook(path)).items()}
    print(f"  운임 {len(fares):,}구간")
    with connect() as conn:
        init_schema(conn)
        print("3) 역 좌표")
        places, dropped, missing = find_places(conn, rows, args.refresh)
        print(f"  {len(places)}곳 찾음")
        if missing:
            print(f"  못 찾음 (이 역은 쓰지 않음): {', '.join(missing)}")
        if dropped:
            print(f"  시각표와 거리가 맞지 않아 버림: {', '.join(dropped)}")
        print("4) 주차장 데이터가 없는 기차역")
        lots = find_lots(conn, places, args.refresh)
        print("5) DB 저장")
        save(conn, places, trains, fares, lots)
    print(f"완료 ({date.today().isoformat()})")


if __name__ == "__main__":
    main()
