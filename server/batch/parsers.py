"""원천 데이터 행(dict) → 배치 레코드 변환. 모두 순수 함수다.

파일 읽기(read_*_rows)만 로컬 파일 I/O를 한다. 외부 API 호출은 adapters에서만 한다.
"""

import csv
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

from engine.geo import is_valid_korea_coord
from engine.lines import RENAMED_STATIONS

from .models import FeeRule, LiveSnapshot, MatchOverride, OperatingHours, ParkingLot, Station, TransferLot

# ---------------------------------------------------------------- 값 정리


def clean_str(value) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def to_int(value) -> int | None:
    s = clean_str(value)
    if s is None:
        return None
    s = s.replace(",", "")
    try:
        return int(float(s))
    except ValueError:
        return None


def to_float(value) -> float | None:
    s = clean_str(value)
    if s is None:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def to_hhmm(value) -> str | None:
    """'0900', '9:00', '09:00:00', 900 → '09:00'. 해석 불가면 None."""
    s = clean_str(value)
    if s is None:
        return None
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", s)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
    else:
        digits = s.split(".")[0]
        if not digits.isdigit() or len(digits) > 4:
            return None
        digits = digits.zfill(4)
        h, mi = int(digits[:2]), int(digits[2:])
    if not (0 <= h <= 24 and 0 <= mi < 60) or (h == 24 and mi != 0):
        return None
    return f"{h:02d}:{mi:02d}"


def to_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = clean_str(value)
    if s is None:
        return None
    m = re.match(r"(\d{4})[-./]?(\d{1,2})[-./]?(\d{1,2})", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def pick(row: dict, *keys: str):
    """여러 후보 컬럼명 중 처음 값이 있는 것을 고른다 (API 영문명/파일 한글명 모두 지원)."""
    for k in keys:
        if k in row and clean_str(row[k]) is not None:
            return row[k]
    return None


def normalize_name(name: str | None) -> str:
    """주차장·역 이름 비교용 정규화: 괄호 내용, 공백, 흔한 접미어 제거."""
    if not name:
        return ""
    s = re.sub(r"\(.*?\)|\[.*?\]", "", name)
    s = re.sub(r"[\s·\-_.,]", "", s)
    for suffix in ("공영주차장", "환승주차장", "노외주차장", "주차장", "주차빌딩"):
        s = s.replace(suffix, "")
    return s


def station_base_name(name: str | None) -> str:
    """'운정중앙역' → '운정중앙'. 괄호 부기도 뺀다."""
    s = normalize_name(name)
    return s[:-1] if s.endswith("역") and len(s) > 1 else s


# ---------------------------------------------------------------- 역 (전국도시철도역사정보표준데이터)


def parse_stations(rows: Iterable[dict]) -> list[Station]:
    stations: list[Station] = []
    seen: set[str] = set()
    for row in rows:
        sid = clean_str(pick(row, "역번호", "stationId"))
        name = clean_str(pick(row, "역사명", "stationNm"))
        line = clean_str(pick(row, "노선명", "routeNm"))
        lat = to_float(pick(row, "역위도", "위도", "latitude"))
        lng = to_float(pick(row, "역경도", "경도", "longitude"))
        if not (sid and name and line) or not is_valid_korea_coord(lat, lng):
            continue
        if sid in seen:
            continue
        seen.add(sid)
        stations.append(
            Station(
                station_id=sid,
                name=RENAMED_STATIONS.get((name, line), name),
                line=line,
                lat=lat,
                lng=lng,
                operator=clean_str(pick(row, "운영기관명", "operatorNm")),
            )
        )
    return stations



def parse_seoul_stations(rows: Iterable[dict]) -> list[Station]:
    """서울 열린데이터광장 subwayStationMaster (역사마스터 정보). 수도권 역만 있다.

    BLDN_ID가 전국 표준데이터의 역번호와 겹칠 수 있어 'seoul:'을 붙인다.
    """
    return parse_stations(
        {
            "역번호": f"seoul:{bid}" if (bid := clean_str(r.get("BLDN_ID"))) else None,
            "역사명": r.get("BLDN_NM"),
            "노선명": r.get("ROUTE"),
            "위도": r.get("LAT"),
            "경도": r.get("LOT"),
        }
        for r in rows
    )

# ---------------------------------------------------------------- 전국주차장정보표준데이터

# API(영문 camelCase)와 파일(한글) 컬럼명을 함께 받는다.
_N = {
    "id": ("prkplceNo", "주차장관리번호"),
    "name": ("prkplceNm", "주차장명"),
    "road_addr": ("rdnmadr", "소재지도로명주소"),
    "lot_addr": ("lnmadr", "소재지지번주소"),
    "capacity": ("prkcmprt", "주차구획수"),
    "wd_open": ("weekdayOperOpenHhmm", "평일운영시작시각"),
    "wd_close": ("weekdayOperColseHhmm", "weekdayOperCloseHhmm", "평일운영종료시각"),
    "sat_open": ("satOperOperOpenHhmm", "satOperOpenHhmm", "토요일운영시작시각"),
    "sat_close": ("satOperCloseHhmm", "토요일운영종료시각"),
    "hol_open": ("holidayOperOpenHhmm", "공휴일운영시작시각"),
    "hol_close": ("holidayCloseOpenHhmm", "holidayOperCloseHhmm", "공휴일운영종료시각"),
    "charge_info": ("parkingchrgeInfo", "요금정보"),
    "basic_time": ("basicTime", "주차기본시간"),
    "basic_charge": ("basicCharge", "주차기본요금"),
    "add_time": ("addUnitTime", "추가단위시간"),
    "add_charge": ("addUnitCharge", "추가단위요금"),
    "day_ticket": ("dayCmmtkt", "1일주차권요금"),
    "month_ticket": ("monthCmmtkt", "월정기권요금"),
    "lot_type": ("prkplceType", "주차장유형"),
    "lat": ("latitude", "위도"),
    "lng": ("longitude", "경도"),
    "ref_date": ("referenceDate", "데이터기준일자"),
}


def _n(row: dict, key: str):
    return pick(row, *_N[key])


def parse_national_parking(rows: Iterable[dict]) -> list[ParkingLot]:
    lots: dict[str, ParkingLot] = {}
    for row in rows:
        sid = clean_str(_n(row, "id"))
        name = clean_str(_n(row, "name"))
        lat, lng = to_float(_n(row, "lat")), to_float(_n(row, "lng"))
        if not sid or not name:
            continue
        if not is_valid_korea_coord(lat, lng) and is_valid_korea_coord(lng, lat):
            lat, lng = lng, lat  # 위경도가 뒤바뀌어 등록된 경우
        if not is_valid_korea_coord(lat, lng):
            continue
        charge = clean_str(_n(row, "charge_info"))
        lots[sid] = ParkingLot(
            lot_id=f"national:{sid}",
            source="national",
            source_id=sid,
            name=name,
            lat=lat,
            lng=lng,
            capacity=to_int(_n(row, "capacity")),
            address=clean_str(_n(row, "road_addr")) or clean_str(_n(row, "lot_addr")),
            fee=FeeRule(
                is_free=None if charge is None else charge == "무료",
                basic_minutes=to_int(_n(row, "basic_time")),
                basic_fee=to_int(_n(row, "basic_charge")),
                extra_unit_minutes=to_int(_n(row, "add_time")),
                extra_unit_fee=to_int(_n(row, "add_charge")),
                daily_max_fee=to_int(_n(row, "day_ticket")) or None,
                monthly_pass_fee=to_int(_n(row, "month_ticket")) or None,
            ),
            hours=OperatingHours(
                weekday_open=to_hhmm(_n(row, "wd_open")),
                weekday_close=to_hhmm(_n(row, "wd_close")),
                saturday_open=to_hhmm(_n(row, "sat_open")),
                saturday_close=to_hhmm(_n(row, "sat_close")),
                holiday_open=to_hhmm(_n(row, "hol_open")),
                holiday_close=to_hhmm(_n(row, "hol_close")),
            ),
            reference_date=to_date(_n(row, "ref_date")),
            lot_type=clean_str(_n(row, "lot_type")),
        )
    return list(lots.values())


# ---------------------------------------------------------------- 서울 공영주차장 (GetParkInfo / GetParkingInfo)


SEOUL_EXCLUDED_OPER_SE = {"2", "4"}
SEOUL_LOT_KIND = {"NS": "노상", "NW": "노외"}


def parse_seoul_info(rows: Iterable[dict]) -> list[ParkingLot]:
    """서울 공영주차장 안내 정보. 노상주차장은 코드 하나에 구간 좌표가 여러 줄이라 평균을 낸다."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        code = clean_str(row.get("PKLT_CD"))
        # OPER_SE 2=거주자 우선, 4=버스전용: 일반 승용차가 쓸 수 없다.
        if clean_str(row.get("OPER_SE")) in SEOUL_EXCLUDED_OPER_SE:
            continue
        if code:
            groups[code].append(row)

    lots: list[ParkingLot] = []
    for code, grp in groups.items():
        coords = [
            (to_float(r.get("LAT")), to_float(r.get("LOT")))
            for r in grp
            if is_valid_korea_coord(to_float(r.get("LAT")), to_float(r.get("LOT")))
        ]
        if not coords:
            continue
        r = grp[0]
        lat = sum(c[0] for c in coords) / len(coords)
        lng = sum(c[1] for c in coords) / len(coords)
        sync = clean_str(r.get("LAST_DATA_SYNC_TM"))
        lots.append(
            ParkingLot(
                lot_id=f"seoul:{code}",
                source="seoul",
                source_id=code,
                name=clean_str(r.get("PKLT_NM")) or code,
                lat=lat,
                lng=lng,
                capacity=to_int(r.get("TPKCT")),
                address=clean_str(r.get("ADDR")),
                fee=FeeRule(
                    is_free=clean_str(r.get("CHGD_FREE_SE")) == "N",
                    basic_minutes=to_int(r.get("PRK_HM")),
                    basic_fee=to_int(r.get("PRK_CRG")),
                    extra_unit_minutes=to_int(r.get("ADD_UNIT_TM_MNT")) or None,
                    extra_unit_fee=to_int(r.get("ADD_CRG")) or None,
                    daily_max_fee=to_int(r.get("DLY_MAX_CRG")) or None,
                    monthly_pass_fee=to_int(r.get("MNTL_CMUT_CRG")) or None,
                ),
                hours=OperatingHours(
                    weekday_open=to_hhmm(r.get("WD_OPER_BGNG_TM")),
                    weekday_close=to_hhmm(r.get("WD_OPER_END_TM")),
                    saturday_open=to_hhmm(r.get("WE_OPER_BGNG_TM")),
                    saturday_close=to_hhmm(r.get("WE_OPER_END_TM")),
                    holiday_open=to_hhmm(r.get("LHLDY_BGNG")),
                    holiday_close=to_hhmm(r.get("LHLDY")),
                ),
                reference_date=to_date(sync),
                seoul_code=code,
                lot_type=SEOUL_LOT_KIND.get(clean_str(r.get("PKLT_KND")) or ""),
            )
        )
    return lots


def parse_seoul_live(rows: Iterable[dict]) -> list[LiveSnapshot]:
    """서울 시영주차장 실시간 주차대수. 실시간 제공(PRK_STTS_YN=1)인 곳만 남긴다."""
    snaps: list[LiveSnapshot] = []
    for r in rows:
        code = clean_str(r.get("PKLT_CD"))
        if not code or clean_str(r.get("PRK_STTS_YN")) != "1":
            continue
        observed = clean_str(r.get("NOW_PRK_VHCL_UPDT_TM"))
        try:
            observed_at = datetime.strptime(observed, "%Y-%m-%d %H:%M:%S") if observed else None
        except ValueError:
            observed_at = None
        if observed_at is None:
            continue
        capacity = to_int(r.get("TPKCT"))
        occupied = to_int(r.get("NOW_PRK_VHCL_CNT"))
        available = None
        if capacity is not None and occupied is not None:
            available = max(capacity - occupied, 0)
        snaps.append(
            LiveSnapshot(
                seoul_code=code,
                capacity=capacity,
                occupied=occupied,
                available=available,
                observed_at=observed_at,
            )
        )
    return snaps


# ---------------------------------------------------------------- 국가철도공단 환승주차장 (노선별 CSV)


def parse_transfer_lots(rows: Iterable[dict]) -> list[TransferLot]:
    out: list[TransferLot] = []
    for r in rows:
        station = clean_str(pick(r, "역명"))
        lot_name = clean_str(pick(r, "환승주차장명", "주차장명"))
        if not station:
            continue
        fees = [clean_str(pick(r, "주차요금")), clean_str(pick(r, "기타요금"))]
        out.append(
            TransferLot(
                line=clean_str(pick(r, "선명", "노선명")) or "",
                station_name=station,
                lot_name=lot_name or f"{station} 환승주차장",
                exit_no=clean_str(pick(r, "출구번호")),
                capacity=to_int(pick(r, "주차면수")),
                fee_text=" / ".join(f for f in fees if f) or None,
                operator=clean_str(pick(r, "환승주차장운영기관")),
                weekday_hours=clean_str(pick(r, "운영시간_평일")),
                holiday_hours=clean_str(pick(r, "운영시간_휴일")),
            )
        )
    return out


def parse_hours_range(text: str | None) -> tuple[str | None, str | None]:
    """'00:00~23:59(유료 07:00~22:00)' → ('00:00', '24:00'), '무인(24시간)' → ('00:00', '24:00').

    처음 나오는 범위를 쓴다. 23:59 종료는 자정까지로 본다.
    """
    s = clean_str(text)
    if s is None:
        return None, None
    m = re.search(r"(\d{1,2}:\d{2})\s*[~\-]\s*(\d{1,2}:\d{2})", s)
    if m:
        o, c = to_hhmm(m.group(1)), to_hhmm(m.group(2))
        return o, ("24:00" if c == "23:59" else c)
    if "24시간" in s:
        return "00:00", "24:00"
    return None, None


def parse_transfer_fee(text: str | None) -> FeeRule:
    """환승주차장 목록의 요금 원문 → FeeRule. 단위가 적힌 형식만 읽고, 나머지는 '정보 없음'.

    목록의 '800 / 300'처럼 숫자만 있는 칸은 기본·추가 시간 단위를 알 수 없어 짐작하지 않는다
    (비용을 적게 보이지 않게). 원문은 transfer_fee_note에 남는다.
    """
    s = clean_str(text)
    note = FeeRule(transfer_fee_note=s)
    if s is None:
        return note
    flat = re.sub(r"\s+", " ", s.replace(",", ""))
    nums = [int(n) for n in re.findall(r"\d+", flat)]
    if (not nums and "무료" in flat) or (nums and all(n == 0 for n in nums)):
        return FeeRule(is_free=True, transfer_fee_note=s)
    basic = _fee_unit(_BASIC_FEE, flat)
    extra = _fee_unit(_EXTRA_FEE, flat[basic[2]:]) if basic else None
    if not basic or not extra:
        return note
    return FeeRule(is_free=False, basic_minutes=basic[0], basic_fee=basic[1],
                   extra_unit_minutes=extra[0], extra_unit_fee=extra[1], transfer_fee_note=s)


# (정규식, 묶음 순서). min_fee: 'N분 M원', fee_min: 'M원(N분)', free_min: 'N분 무료'
_BASIC_FEE = [
    (r"(?:기본|최초)\s*(\d+)\s*분\s*(\d+)", "min_fee"),  # '기본 30분 600', '최초 30분 550'
    (r"^(\d+)\s*원?\s*\(\s*(\d+)\s*분\s*\)", "fee_min"),  # '500(30분)'
    (r"^(\d+)\s*분\s*무료", "free_min"),  # '60분 무료'
]
_EXTRA_FEE = [
    (r"(\d+)\s*분\s*(?:당|마다)\s*(\d+)", "min_fee"),  # '10분당 200', '10분마다 300'
    (r"(\d+)\s*원?\s*\(\s*(\d+)\s*분\s*\)", "fee_min"),  # '200(10분)'
]


def _fee_unit(patterns: list[tuple[str, str]], s: str) -> tuple[int, int, int] | None:
    """(분, 원, 끝 위치) 또는 None."""
    for pat, kind in patterns:
        if m := re.search(pat, s):
            a = int(m.group(1))
            b = int(m.group(2)) if kind != "free_min" else 0
            minutes, fee = (b, a) if kind == "fee_min" else (a, b)
            return minutes, fee, m.end()
    return None


# ---------------------------------------------------------------- 로컬 파일 읽기


def read_csv_rows(path: Path) -> list[dict]:
    """공공데이터 CSV는 CP949인 경우가 많다. UTF-8(BOM 포함)을 먼저 시도한다."""
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError(f"인코딩을 알 수 없는 CSV: {path}")
    reader = csv.DictReader(text.splitlines())
    return [{(k or "").strip(): v for k, v in row.items()} for row in reader]


def read_xlsx_rows(path: Path) -> list[dict]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = None
    out = []
    for values in rows:
        if header is None:
            # 제목 줄이 있는 파일을 대비해 '역' 또는 '주차장'이 들어간 첫 줄을 헤더로 본다.
            cells = [str(v).strip() if v is not None else "" for v in values]
            if any(("역" in c or "주차장" in c) for c in cells) and sum(bool(c) for c in cells) >= 3:
                header = cells
            continue
        out.append({h: v for h, v in zip(header, values) if h})
    wb.close()
    return out


def read_table(path: Path) -> list[dict]:
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return read_xlsx_rows(path)
    return read_csv_rows(path)


def parse_manual_lots(rows: Iterable[dict]) -> list[ParkingLot]:
    """data/manual/manual_lots.csv → ParkingLot (source "manual"). 전국 데이터에 없는 주차장을 직접 넣는다.

    운영시간은 open·close 하나를 모든 요일에 쓴다. 좌표가 없거나 국내 범위 밖인 줄은 건너뛴다.
    """
    out = []
    for r in rows:
        sid = clean_str(r.get("id"))
        if not sid or sid.startswith("#"):
            continue
        lat, lng = to_float(r.get("lat")), to_float(r.get("lng"))
        if lat is None or lng is None or not is_valid_korea_coord(lat, lng):
            continue
        o, c = to_hhmm(r.get("open")), to_hhmm(r.get("close"))
        basic_fee, extra_fee = to_int(r.get("basic_fee")), to_int(r.get("extra_unit_fee"))
        out.append(ParkingLot(
            lot_id=f"manual:{sid}", source="manual", source_id=sid,
            name=clean_str(r.get("name")) or sid, lat=lat, lng=lng,
            capacity=to_int(r.get("capacity")), address=clean_str(r.get("address")),
            fee=FeeRule(
                is_free=(basic_fee == 0 and not extra_fee) if basic_fee is not None else None,
                basic_minutes=to_int(r.get("basic_minutes")), basic_fee=basic_fee,
                extra_unit_minutes=to_int(r.get("extra_unit_minutes")), extra_unit_fee=extra_fee,
                daily_max_fee=to_int(r.get("daily_max_fee")),
                transfer_fee_note=clean_str(r.get("transfer_fee_note")),
            ),
            hours=OperatingHours(o, c, o, c, o, c),
            reference_date=to_date(r.get("reference_date")),
            lot_type=clean_str(r.get("lot_type")),
        ))
    return out


def parse_match_overrides(rows: Iterable[dict]) -> list[MatchOverride]:
    """data/manual/match_overrides.csv → MatchOverride. 빈 줄과 #로 시작하는 줄은 건너뛴다."""
    out = []
    for r in rows:
        action = (clean_str(r.get("action")) or "").lower()
        if not action or action.startswith("#"):
            continue
        out.append(
            MatchOverride(
                action=action,
                station_name=clean_str(r.get("station_name")) or "",
                line=clean_str(r.get("line")) or "",
                lot_id=clean_str(r.get("lot_id")) or "",
                note=clean_str(r.get("note")) or "",
            )
        )
    return out
