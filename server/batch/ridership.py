"""역별 시간대별 승차 인원 적재 (서울 열린데이터 CardSubwayTime → ridership_hourly). PRD: 월 1회.

    python -m batch.ridership                  # 가장 최근에 공개된 달
    python -m batch.ridership --month 202610   # 특정 달

- 원천은 '지하철 호선별 역별 시간대별 승하차 인원'(교통카드). 한 달 합계라 요일 구분이 없어 하루 평균(÷ 그달 일수)으로 넣는다.
- 노선이 여럿인 역(연신내 3·6호선 등)은 역 이름(station_base) 기준으로 합친다. 주차장은 역 단위로 경쟁하기 때문이다.
- 들어 있는 노선: 1~9호선, 경의선·경원선·경춘선·중앙선·일산선·분당선·수인선·공항철도 등 수도권 대부분.
  GTX-A와 신분당선은 없다 (그 역들은 주차 문구가 '주의'로 나온다).
- 한 달 API 호출은 1건(약 620줄)이다.
"""

import argparse
import calendar
from datetime import date

from adapters import seoul_parking
from adapters.http import ExternalApiError
from db import connect, init_schema
from engine.models import station_base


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


def write(conn, month: str, daily: dict[tuple[str, int], float]) -> None:
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM ridership_hourly")
        cur.executemany(
            "INSERT INTO ridership_hourly (station_name, hour, riders_per_day, use_month) VALUES (%s, %s, %s, %s)",
            [(name, hour, v, month) for (name, hour), v in daily.items()],
        )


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
    with connect() as conn:
        init_schema(conn)
        write(conn, month, daily)
    print(f"{month}: 역 {len({n for n, _ in daily})}곳 × 24시간 적재 (원천 {len(rows)}줄)")


if __name__ == "__main__":
    main()
