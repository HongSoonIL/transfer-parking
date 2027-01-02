"""코레일 시각표·운임 파일 읽기 (batch.rail). 순수 함수: 표(시트 이름, 행 목록)를 받아 열차와 운임으로 바꾼다.

파일마다 모양이 다르다 (2026-11-01 기준).
- 일반열차 시간표: 열차가 열. '열차번호' 칸에서 오른쪽으로 열차, 아래로 역. 바로 윗줄이 열차종별, '비고' 줄이 운행 요일.
- KTX 시간표(수서발 포함): 열차가 행. '열차번호 · 편성 · 역들 … · 비고'. 하행·상행이 나란히 있다.
- ITX-청춘: 전동열차 시각표 파일의 'ITX청춘' 시트. 역마다 두 줄(도착, 출발)이고 도착이 비면 서지 않는다.
- 운임표: '출발역 · 도착역 · 운임' 세 칸이 이어진다 (KTX는 일반실이 첫 숫자).
일반열차·KTX의 00:00:00은 서지 않는다는 뜻이다.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from engine.rail import DAY_MIN

Sheet = tuple[str, list[list[object]]]  # (시트 이름, 행 목록)

ALL_DAYS = frozenset(range(7))
WEEKDAYS = frozenset(range(5))
WEEKEND = frozenset({5, 6})  # 코레일 전동열차의 '휴일' 시각표는 토요일·일요일·공휴일


@dataclass
class TrainRow:
    no: str
    kind: str
    days: frozenset[int]
    stops: list[tuple[str, int]] = field(default_factory=list)


# ---------- 칸 읽기 ----------
def text(cell: object) -> str:
    return "" if cell is None else re.sub(r"\s+", "", str(cell))


def minute_of(cell: object) -> int | None:
    """시각 칸 → 그날 0시 기준 분 (초는 버린다). 시각이 아니면 None."""
    if isinstance(cell, datetime):
        return cell.hour * 60 + cell.minute
    if isinstance(cell, time):
        return cell.hour * 60 + cell.minute
    if isinstance(cell, timedelta):
        return int(cell.total_seconds() // 60)
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", text(cell))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def train_no(cell: object) -> str | None:
    """열차번호 칸 ('1172', 1172.0, 'S2002'). 번호가 아니면 None."""
    m = re.fullmatch(r"([A-Z]?\d{1,5})(?:\.0)?", text(cell))
    return m.group(1) if m else None


def station(cell: object) -> str:
    """역 이름 칸. '홍성(출발)' → '홍성'. '판교(경기)'처럼 다른 역과 구분하는 괄호는 남긴다 (장항선 판교역은 충남 서천)."""
    name = re.sub(r"\((출발|도착|경유)\)", "", text(cell))
    return _STATION_ALIAS.get(name, name)


_STATION_ALIAS = {"평내호": "평내호평", "진부(오대산)": "진부", "판교(충남)": "판교"}


def days_of(cell: object) -> frozenset[int] | None:
    """운행 요일 칸: '' · '매일' → 매일, '월화수목금' · '토일' … → 그 요일. 요일이 아닌 말이면 None."""
    s = re.sub(r"[,·/]", "", text(cell))
    if s in ("", "매일"):
        return ALL_DAYS
    return frozenset("월화수목금토일".index(c) for c in s) if re.fullmatch("[월화수목금토일]+", s) else None


_KINDS = {"무궁화": "무궁화호", "새마을": "새마을호"}


def kind_of(cell: object) -> str:
    """열차 종류의 화면 이름. 'KTX_산천' → 'KTX-산천', '무궁화' → '무궁화호'."""
    s = text(cell).replace("_", "-")
    s = re.sub(r"^KTX(?=[가-힣])", "KTX-", s)
    return _KINDS.get(s, s)


# ---------- 시각표 ----------
def _cell(row: list[object], j: int) -> object:
    return row[j] if 0 <= j < len(row) else None


def parse_general(sheets: Iterable[Sheet]) -> list[TrainRow]:
    out: list[TrainRow] = []
    for title, rows in sheets:
        if "보는방법" in text(title):  # 읽는 법을 설명하는 예시 시트. 진짜 열차 번호가 적혀 있다
            continue
        for i, row in enumerate(rows):
            for j, c in enumerate(row):
                if text(c) != "열차번호" or i == 0:
                    continue
                columns = []
                for k in range(j + 1, len(row)):
                    no = train_no(row[k])
                    if no is None:
                        break
                    columns.append((k, TrainRow(no, kind_of(_cell(rows[i - 1], k)), ALL_DAYS)))
                _general_block(rows, i + 1, j, columns)
                out.extend(t for _, t in columns if len(t.stops) >= 2)
    return out


def _general_block(rows: list[list[object]], first: int, j: int, columns: list[tuple[int, TrainRow]]) -> None:
    for r in rows[first:]:
        label = text(_cell(r, j))
        if label.startswith("비고"):
            for k, t in columns:
                if (days := days_of(_cell(r, k))) is not None and days != ALL_DAYS:
                    t.days = days
            return
        if label in ("열차번호", "열차종별", "시발역"):  # 비고 없이 다음 묶음이 시작됨
            return
        if not label:
            continue
        for k, t in columns:
            m = minute_of(_cell(r, k))
            if m:  # 00:00:00은 서지 않음
                t.stops.append((station(label), m))


def parse_ktx(sheets: Iterable[Sheet]) -> list[TrainRow]:
    out: list[TrainRow] = []
    for _, rows in sheets:
        for i, row in enumerate(rows):
            for j, c in enumerate(row):
                if text(c) != "열차번호" or text(_cell(row, j + 1)) != "편성":
                    continue
                last = next((k for k in range(j + 2, len(row)) if text(row[k]).startswith("비고")), None)
                if last is None:
                    continue
                names = [(k, station(row[k])) for k in range(j + 2, last) if text(row[k])]
                for r in rows[i + 1:]:
                    no = train_no(_cell(r, j))
                    if no is None:
                        continue
                    stops = [(n, m) for k, n in names if (m := minute_of(_cell(r, k)))]
                    if len(stops) >= 2:
                        out.append(TrainRow(no, kind_of(_cell(r, j + 1)) or "KTX",
                                            days_of(_cell(r, last)) or ALL_DAYS, stops))
    return out


def parse_itx_cheongchun(sheets: Iterable[Sheet], default_days: frozenset[int]) -> list[TrainRow]:
    """'ITX청춘' 시트들. 평일·휴일은 시트 이름에 있으면 그것, 없으면 default_days(파일 제목)."""
    out: list[TrainRow] = []
    for title, rows in sheets:
        if not re.search(r"ITX-?청춘", text(title)):
            continue
        days = WEEKDAYS if "평일" in title else WEEKEND if "휴일" in title else default_days
        head = next((i for i, r in enumerate(rows) if any(text(c) == "열차번호" for c in r)), None)
        if head is None:
            continue
        j = next(k for k, c in enumerate(rows[head]) if text(c) == "열차번호")
        columns = [(k, TrainRow(no, "ITX-청춘", days)) for k in range(j + 1, len(rows[head]))
                   if (no := train_no(rows[head][k])) is not None]
        body = rows[head + 1:]
        for i, r in enumerate(body):
            name = text(_cell(r, j))
            if not name or name.startswith(("연계", "비고")):
                continue
            nxt = body[i + 1] if i + 1 < len(body) and not text(_cell(body[i + 1], j)) else []
            for k, t in columns:
                arr, dep = minute_of(_cell(r, k)), minute_of(_cell(nxt, k))
                if arr is not None or (dep is not None and not t.stops):  # 첫 역은 출발만 있다. 도착이 비면 통과
                    t.stops.append((station(name), dep if dep is not None else arr))
        out.extend(t for _, t in columns if len(t.stops) >= 2)
    return out


def _add_stops(t: TrainRow, stops: list[tuple[str, int]]) -> None:
    known = {n for n, _ in t.stops}
    for n, m in stops:
        if n not in known:
            known.add(n)
            t.stops.append((n, m))


def merge_trains(rows: Iterable[TrainRow]) -> list[TrainRow]:
    """같은 열차가 여러 노선 시트에 나뉘어 있으면 합치고, 시각 순으로 세운다. 자정을 넘긴 정차는 다음 날로 민다."""
    by_key: dict[tuple[str, frozenset[int]], TrainRow] = {}
    for t in rows:
        _add_stops(by_key.setdefault((t.no, t.days), TrainRow(t.no, t.kind, t.days)), t.stops)
    # 한 시트에는 요일이 있고 다른 시트에는 비어 있는(매일로 읽힌) 같은 열차: 요일이 있는 쪽에 합친다
    for key, t in list(by_key.items()):
        if t.days != ALL_DAYS:
            continue
        same = [o for o in by_key.values() if o.no == t.no and o is not t and set(o.stops) & set(t.stops)]
        if same:
            for o in same:
                _add_stops(o, t.stops)
            del by_key[key]
    for t in by_key.values():
        times = [m for _, m in t.stops]
        if max(times) - min(times) > 12 * 60:  # 23:50 출발 → 00:40 도착처럼 하루를 넘김
            t.stops = [(n, m + DAY_MIN if m < 12 * 60 else m) for n, m in t.stops]
        t.stops.sort(key=lambda s: s[1])
    return sorted(by_key.values(), key=lambda t: (t.no, sorted(t.days)))


# ---------- 운임 ----------
def parse_fares(sheets: Iterable[Sheet]) -> dict[tuple[str, str], int]:
    """{(역, 역): 일반실 운임}, 역 이름은 가나다순. 노선마다 값이 다르면 높은 쪽 (비용을 적게 보이지 않게)."""
    out: dict[tuple[str, str], int] = {}
    for _, rows in sheets:
        for row in rows:
            for j in range(len(row) - 2):
                a, b, fare = text(row[j]), text(row[j + 1]), row[j + 2]
                if not (_is_name(a) and _is_name(b)):
                    continue
                digits = re.fullmatch(r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.0)?", text(fare))
                if not digits:
                    continue
                won = int(digits.group(1).replace(",", ""))
                if 1_000 <= won <= 200_000:
                    key = tuple(sorted((station(a), station(b))))
                    out[key] = max(out.get(key, 0), won)
                break  # 한 줄에 한 구간 (뒤쪽 숫자는 특실·요금)
    return out


def _is_name(s: str) -> bool:
    return re.fullmatch(r"[가-힣]+(\([가-힣]+\))?", s) is not None


# ---------- 게시글 고르기 ----------
def title_date(title: str) -> date | None:
    """'KTX 시간표(2026. 11. 1. 기준)' → 2026-11-01."""
    m = re.search(r"(20\d{2})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})", title)
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
    except ValueError:
        return None


def latest(posts: list, pattern: str, today: date) -> list:
    """제목이 pattern에 맞는 글 중 지금 쓰는 것(기준일이 오늘 이전인 것 중 가장 최근). 같은 날짜가 여럿이면 모두."""
    hits = [(title_date(p.title), p) for p in posts if re.search(pattern, p.title) and p.files]
    dated = [(d, p) for d, p in hits if d is not None and d <= today]
    if not dated:
        return [p for _, p in hits[:1]]  # 날짜가 없는 글 (ITX-청춘 운임표)
    newest = max(d for d, _ in dated)
    return [p for d, p in dated if d == newest]


# ---------- 파일 ----------
def read_workbook(path: Path) -> list[Sheet]:
    if path.suffix.lower() == ".xls":
        import xlrd  # 옛 엑셀 형식 (KTX·무궁화호 운임표)

        book = xlrd.open_workbook(str(path))
        return [(s.name, [s.row_values(r) for r in range(s.nrows)]) for s in book.sheets()]
    import openpyxl

    book = openpyxl.load_workbook(path, data_only=True, read_only=True)
    return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in book.worksheets]
