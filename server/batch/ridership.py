"""역별 시간대별 승차 인원 적재 (서울 열린데이터 CardSubwayTime → ridership_hourly). PRD: 월 1회.

    python -m batch.ridership                  # 가장 최근에 공개된 달
    python -m batch.ridership --month 202610   # 특정 달

- 원천은 '지하철 호선별 역별 시간대별 승하차 인원'(교통카드). 한 달 합계라 요일 구분이 없어 하루 평균(÷ 그달 일수)으로 넣는다.
- 요일 유형 보정: 같은 달 '역별 일별 승하차'(CardSubwayStatsNew, 하루 1건씩 31건)로
  역마다 (요일 유형별 일 승차 중앙값) ÷ (그달 일 평균)을 계수로 넣는다 (ridership_day_factor).
  외곽 환승역은 주말에 절반 가까이 줄고(월롱 토 0.52), 홍대입구처럼 주말이 더 붐비는 역도 있다(1.33).
  공휴일 목록이 없어도 평일 사이 공휴일 몇 날에 흔들리지 않도록 평균 대신 중앙값을 쓴다.
  한계: 시간대 모양은 요일과 상관없이 같다고 본다 (주말은 실제로 승차가 늦게 시작한다).
- 노선이 여럿인 역(연신내 3·6호선 등)은 역 이름(station_base) 기준으로 합친다. 주차장은 역 단위로 경쟁하기 때문이다.
- 들어 있는 노선: 1~9호선, 경의선·경원선·경춘선·중앙선·일산선·분당선·수인선·공항철도 등 수도권 대부분.
  GTX-A와 신분당선은 없다 (그 역들은 주차 문구가 '주의'로 나온다).
- 한 달 API 호출은 시간대별 1건 + 일별 31건이다.
"""

import argparse
import calendar
from datetime import date
from statistics import median

from adapters import seoul_parking
from adapters.http import ExternalApiError
from db import connect, init_schema
from engine.models import DayType, station_base
from engine.timeutil import day_type


def parse_rows(rows: list[dict]) -> dict[tuple[str, int], float]:
    """CardSubwayTime 행 → {(역 이름, 시): 그달 승차 합계}. 노선별 행은 역 이름으로 합친다."""
    out: dict[tuple[str, int], float] = {}
    for r in rows:
        name = station_base(r.get("STTN") or "")
        if not name:
            continue
        for hour in range(24):
            v = r.get(f"HR_{hour}_GET_ON_NOPE")
            if v is None:
                continue
            out[(name, hour)] = out.get((name, hour), 0.0) + float(v)
    return out


def parse_daily(rows: list[dict]) -> dict[tuple[str, date], float]:
    """CardSubwayStatsNew 행 → {(역 이름, 날짜): 승차 합계}. 노선별 행은 역 이름으로 합친다."""
    out: dict[tuple[str, date], float] = {}
    for r in rows:
        name, ymd = station_base(r.get("SBWY_STNS_NM") or ""), r.get("USE_YMD") or ""
        if not name or len(ymd) != 8 or r.get("GTON_TNOPE") in (None, ""):
            continue
        key = (name, date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:])))
        out[key] = out.get(key, 0.0) + float(r["GTON_TNOPE"])
    return out


def day_factors(daily: dict[tuple[str, date], float], *, min_days: int = 3) -> dict[tuple[str, DayType], float]:
    """역마다 (요일 유형별 일 승차 중앙값) ÷ (그달 일 평균). 날이 min_days보다 적은 유형은 뺀다 (기본값 1로 쓴다)."""
    by_station: dict[str, dict[DayType, list[float]]] = {}
    for (name, d), v in daily.items():
        by_station.setdefault(name, {}).setdefault(day_type(d), []).append(v)
    out = {}
    for name, by_dt in by_station.items():
        values = [v for vs in by_dt.values() for v in vs]
        mean = sum(values) / len(values)
        if mean <= 0:
            continue
        for dt, vs in by_dt.items():
            if len(vs) >= min_days:
                out[(name, dt)] = median(vs) / mean
    return out


def per_day(totals: dict[tuple[str, int], float], month: str) -> dict[tuple[str, int], float]:
    days = calendar.monthrange(int(month[:4]), int(month[4:]))[1]
    return {k: v / days for k, v in totals.items()}


def recent_months(today: date, n: int = 3) -> list[str]:
    """지난달부터 거꾸로 n개월 (이번 달 자료는 아직 없다)."""
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y}{m:02d}")
    return out


def write(conn, month: str, daily: dict[tuple[str, int], float],
          factors: dict[tuple[str, DayType], float]) -> None:
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM ridership_hourly")
        cur.executemany(
            "INSERT INTO ridership_hourly (station_name, hour, riders_per_day, use_month) VALUES (%s, %s, %s, %s)",
            [(name, hour, v, month) for (name, hour), v in daily.items()],
        )
        cur.execute("DELETE FROM ridership_day_factor")
        cur.executemany(
            "INSERT INTO ridership_day_factor (station_name, day_type, factor, use_month) VALUES (%s, %s, %s, %s)",
            [(name, dt.value, f, month) for (name, dt), f in factors.items()],
        )


def fetch_month_daily(month: str) -> list[dict]:
    rows: list[dict] = []
    days = calendar.monthrange(int(month[:4]), int(month[4:]))[1]
    for d in range(1, days + 1):
        try:
            rows += seoul_parking.fetch_card_subway_daily(f"{month}{d:02d}")
        except ExternalApiError as e:
            print(f"{month}{d:02d}: 일별 자료 없음 ({e})")
    return rows


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--month", help="YYYYMM (없으면 가장 최근에 공개된 달)")
    args = ap.parse_args(argv)
    months = [args.month] if args.month else recent_months(date.today())
    rows, month = [], None
    for m in months:
        try:
            rows = seoul_parking.fetch_card_subway_time(m)
        except ExternalApiError as e:
            print(f"{m}: 자료 없음 ({e})")
            continue
        if rows:
            month = m
            break
    if not month:
        raise SystemExit("승차 인원 자료를 받지 못했어요")
    daily = per_day(parse_rows(rows), month)
    factors = day_factors(parse_daily(fetch_month_daily(month)))
    with connect() as conn:
        init_schema(conn)
        write(conn, month, daily, factors)
    print(f"{month}: 역 {len({n for n, _ in daily})}곳 × 24시간 적재 (원천 {len(rows)}줄), "
          f"요일 보정 계수 {len(factors)}개")


if __name__ == "__main__":
    main()
