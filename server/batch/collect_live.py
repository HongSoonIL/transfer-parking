"""서울 시영주차장 실시간 주차대수 수집기 (5분 간격).

    python -m batch.collect_live          # 한 번 수집
    python -m batch.collect_live --loop   # 계속 수집 (Ctrl+C로 종료)

같은 갱신 시각의 기록은 한 번만 저장한다. 쌓인 기록은 4단계에서 주차 상태 3단계 기준값을
정하는 데 쓴다 (PRD 계산 로직 5).
"""

import argparse
import time
from datetime import datetime

import psycopg

import config
from adapters import seoul_parking
from adapters.http import ExternalApiError
from db import connect, init_schema

from .parsers import parse_seoul_live


def collect_once(conn) -> tuple[int, int]:
    snaps = parse_seoul_live(seoul_parking.fetch_live())
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO parking_live (seoul_code, observed_at, capacity, occupied, available) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            [(s.seoul_code, s.observed_at, s.capacity, s.occupied, s.available) for s in snaps],
        )
        new = max(cur.rowcount, 0)  # executemany의 rowcount는 전체 합계 (충돌로 건너뛴 행 제외)
    return len(snaps), new


def run_cycle() -> str:
    """한 번 수집하고 로그 한 줄을 돌려준다. 외부 API·DB 오류는 잡는다 (서버에서 며칠씩 켜 두므로
    DB 재시작이나 네트워크 끊김에도 죽지 않는다). 연결은 매번 새로 연다."""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with connect() as conn:
            seen, new = collect_once(conn)
        return f"[{stamp}] 실시간 {seen}곳 · 새 기록 {new}건"
    except (ExternalApiError, psycopg.Error) as e:
        return f"[{stamp}] 수집 실패: {type(e).__name__}: {e}"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=config.SEOUL_LIVE_INTERVAL_SEC)
    args = ap.parse_args(argv)
    with connect() as conn:
        init_schema(conn)  # DB가 아직 안 떠 있으면 여기서 실패한다 (시작 오류는 그대로 드러낸다)
    while True:
        print(run_cycle(), flush=True)
        if not args.loop:
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
