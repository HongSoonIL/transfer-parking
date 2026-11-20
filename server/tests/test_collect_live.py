"""실시간 수집기: 서버에서 며칠씩 켜 두므로 DB·네트워크 오류에도 죽지 않는지 확인한다 (실제 API·DB는 쓰지 않는다)."""

import psycopg

from adapters.http import ExternalApiError
from batch import collect_live


class FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_cycle_survives_api_and_db_errors(monkeypatch):
    monkeypatch.setattr(collect_live, "connect", lambda: FakeConn())
    monkeypatch.setattr(collect_live, "collect_once", lambda conn: (122, 5))
    assert "실시간 122곳 · 새 기록 5건" in collect_live.run_cycle()

    def api_down(conn):
        raise ExternalApiError("HTTP 503")

    monkeypatch.setattr(collect_live, "collect_once", api_down)
    assert "수집 실패" in collect_live.run_cycle()

    def db_down():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(collect_live, "connect", db_down)
    assert "수집 실패: OperationalError" in collect_live.run_cycle()
