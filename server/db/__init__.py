from pathlib import Path

import psycopg

from config import DATABASE_URL
from engine.lines import RENAMED_STATIONS

SCHEMA = Path(__file__).with_name("schema.sql")


def connect() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL)


def init_schema(conn: psycopg.Connection) -> None:
    # 서버와 배치가 동시에 시작하면 CREATE INDEX와 ALTER TABLE의 잠금이 엇갈려 교착 상태가 된다. 한 번에 하나씩 한다
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('transfer_parking.schema'))")
    conn.execute(SCHEMA.read_text(encoding="utf-8"))
    for (old, line), new in RENAMED_STATIONS.items():  # 이미 적재한 역 목록도 다시 적재하지 않고 고친다
        conn.execute("UPDATE stations SET name = %s WHERE name = %s AND line = %s", (new, old, line))
    conn.commit()
