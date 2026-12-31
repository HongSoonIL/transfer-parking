"""HTTP API 테스트: DB·외부 API 대신 가짜 Repo와 저장된 응답(fixtures)을 쓴다."""

import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from adapters.http import ExternalApiError
from api.guard import LIMITER
from api.main import Backend, app, get_backend
from engine.models import Point, StationGroup
from service.plan_store import PlanStore

from .test_planner import DEST, FAKE, ORIGIN, WOLLONG, FakeRepo, FixtureGateway, lot

NOW = datetime(2026, 11, 19, 12, 0)


class ApiRepo(FakeRepo):
    def search_stations(self, text, limit=5):
        return [("명동", "4호선", DEST)] if "명동" in text else []

    def lot_detail(self, lot_id):
        for g in self.groups:
            for l in g.lots:
                if l.lot_id == lot_id:
                    return l, "경기도 파주시 월롱면 1"
        return None


def _groups():
    return [
        StationGroup("seoul:1269", "월롱", ["경의중앙선"], WOLLONG, [
            lot(1, Point(WOLLONG.lat + 0.002, WOLLONG.lng), walk=4, name="월롱역 환승"),
            lot(2, Point(WOLLONG.lat - 0.003, WOLLONG.lng), walk=7, name="월롱 제2"),
        ]),
        StationGroup("seoul:9999", "가짜", ["버스만"], FAKE, [lot(3, FAKE, walk=2, name="가짜역 공영")]),
    ]


@pytest.fixture(autouse=True)
def no_guard(monkeypatch):
    """.env의 APP_TOKEN과 앞 테스트의 호출 수에 영향받지 않게 한다 (보호 기능은 test_guard.py)."""
    monkeypatch.setattr("config.APP_TOKEN", "")
    LIMITER.clear()


@pytest.fixture
def client():
    def places(q):
        raise ExternalApiError("카카오 로컬 API가 꺼져 있어요")

    backend = Backend(repo=ApiRepo(_groups()), gateway=FixtureGateway(), search_places=places, clock=lambda: NOW,
                      plans=PlanStore())
    app.dependency_overrides[get_backend] = lambda: backend
    yield TestClient(app)
    app.dependency_overrides.clear()


BODY = {
    "origin": {"label": "파평면", "lat": ORIGIN.lat, "lng": ORIGIN.lng},
    "dest": {"label": "명동역", "lat": DEST.lat, "lng": DEST.lng},
    "depart_at": "2026-11-20T08:00",
    "return_at": "2026-11-20T18:00",
    "km_per_l": 12,
    "fuel": "gasoline",
}


def test_health(client):
    assert client.get("/health").json() == {"ok": True}


def test_plans_cards(client):
    res = client.post("/plans", json=BODY)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["depart_at"] == "2026-11-20T08:00" and not data["depart_now"]
    assert [b["kind"] for b in data["baselines"]] == ["drive_through", "transit_only"]
    assert all(b["ok"] for b in data["baselines"])
    assert data["options"]
    for o in data["options"]:
        assert o["plan_b"] is not None  # 모든 결과에 플랜 B
        assert o["deadline"] is not None and o["deadline"]["text"]
        assert [s["kind"] for s in o["timeline"]] == ["drive", "park_walk", "transit"]
        assert sum(s["minutes"] for s in o["timeline"]) == pytest.approx(o["total_min"], abs=2)
        assert o["cost"]["total"] >= o["cost"]["fuel"]
    wollong = next(o for o in data["options"] if o["station"]["name"] == "월롱")
    assert wollong["lot"]["name"] == "월롱역 환승"
    assert wollong["deadline"]["limited_by"] == "lot_close" and wollong["deadline"]["leave_by"] < "2026-11-20T22:00"
    assert wollong["plan_b"]["kind"] == "same_station" and wollong["plan_b"]["lot"]["name"] == "월롱 제2"
    assert wollong["plan_b"]["extra_min"] >= 0
    for o in data["options"]:  # 주차 상태 문구 3단계
        assert o["parking_status"]["text"] and o["parking_status"]["level"] in ("relaxed", "caution", "crowded")
    assert wollong["plan_b"]["parking_status"]["text"]


def test_baselines_have_route_detail(client):
    """비교 기준을 눌렀을 때 보여줄 경로: 자가용은 운전 → 도착지 주차장, 대중교통만은 구간과 버스 색 구분."""
    data = client.post("/plans", json=BODY).json()
    drive, transit = data["baselines"]
    d = drive["route"]
    assert [l["kind"] for l in d["timeline"]] == ["drive", "park_walk"]
    assert d["lot"]["name"] == "남산동 공영주차장" and d["drive"]["minutes"] > 0
    assert d["cost"]["total"] == drive["cost"] and d["cost"]["transit"] == 0
    assert d["deadline"] is not None and d["transit"] is None
    t = transit["route"]
    assert t["drive"] is None and t["lot"] is None
    assert t["cost"]["total"] == transit["cost"] and t["cost"]["fuel"] == 0
    assert t["transit"]["steps"] and all("bus_type" in s for s in t["transit"]["steps"])
    assert t["arrive_at"] > t["depart_at"] == data["depart_at"]


def test_plans_no_probability_wording(client):
    text = json.dumps(client.post("/plans", json=BODY).json(), ensure_ascii=False)
    assert not re.search(r"확률|퍼센트|\d+\s*%", text)


def test_timezone_aware_times_become_kst(client):
    body = {**BODY, "depart_at": "2026-11-19T23:00:00Z", "return_at": "2026-11-20T09:00:00Z"}
    data = client.post("/plans", json=body).json()
    assert data["depart_at"] == "2026-11-20T08:00" and data["return_at"] == "2026-11-20T18:00"


def test_stay_min_sets_parking_time(client):
    body = {k: v for k, v in BODY.items() if k != "return_at"}
    data = client.post("/plans", json={**body, "stay_min": 180}).json()
    assert data["stay_min"] == 180 and data["return_at"] is None
    drive = data["baselines"][0]["route"]
    assert drive["cost"]["parking_basis_label"] == "3시간 11분 주차 기준"  # 180 + 주차 3 + 도보 왕복 8
    # 둘 다 넣거나 범위를 벗어나면 거절한다
    both = client.post("/plans", json={**BODY, "stay_min": 180})
    assert both.status_code == 400 and "하나만" in both.json()["detail"]
    assert client.post("/plans", json={**body, "stay_min": 5}).status_code == 422


def test_cheap_order(client):
    data = client.post("/plans", json={**BODY, "order": "cheap"}).json()
    costs = [o["cost"]["total"] for o in data["options"] if o["cost"]["complete"]]
    assert costs == sorted(costs) and data["order_label"] == "저렴한 순"


@pytest.mark.parametrize("patch, msg", [
    ({"return_at": "2026-11-20T07:00"}, "귀가 예정"),
    ({"depart_at": "2026-11-19T08:00", "return_at": None}, "지났어요"),
])
def test_plans_bad_times(client, patch, msg):
    res = client.post("/plans", json={**BODY, **patch})
    assert res.status_code == 400 and msg in res.json()["detail"]


def test_plans_validation(client):
    assert client.post("/plans", json={**BODY, "fuel": "electric"}).status_code == 422
    assert client.post("/plans", json={**BODY, "origin": {"lat": 0, "lng": 0}}).status_code == 422


def test_places_falls_back_to_stations(client):
    data = client.get("/places", params={"q": "명동"}).json()
    assert data["items"][0] == {"name": "명동역", "address": "4호선", "lat": DEST.lat, "lng": DEST.lng,
                                "kind": "station"}
    assert data["notice"]


def test_parking_detail(client):
    data = client.get("/parking/national:1").json()
    assert data["name"] == "월롱역 환승" and data["address"].startswith("경기도")
    assert data["fee_text"].startswith("기본 30분 500원") and data["reference_date"] == "2026-10-15"
    assert client.get("/parking/none:0").status_code == 404


def test_replan_flow(client):
    data = client.post("/plans", json=BODY).json()
    pid = data["plan_id"]
    assert pid
    wollong = next(o for o in data["options"] if o["station"]["name"] == "월롱")
    full = [wollong["lot"]["lot_id"]]
    res = client.post(f"/plans/{pid}/replan", json={"rank": wollong["rank"], "full_lot_ids": full})
    assert res.status_code == 200, res.text
    rp = res.json()
    assert rp["found"] and rp["current"]["kind"] == "same_station"
    assert rp["current"]["lot"]["name"] == "월롱 제2" == wollong["plan_b"]["lot"]["name"]
    assert rp["current"]["nav"]["lat"] == rp["current"]["lot"]["lat"]
    assert rp["current"]["deadline"]["leave_by"] and rp["plan_b"]  # 다음 플랜 B도 붙인다
    assert "플랜 B" in rp["message"]
    assert rp["current"]["parking_status"]["text"]
    assert not re.search(r"확률|퍼센트|\d+\s*%", json.dumps(rp, ensure_ascii=False))

    full.append(rp["current"]["lot"]["lot_id"])
    rp2 = client.post(f"/plans/{pid}/replan", json={"rank": wollong["rank"], "full_lot_ids": full}).json()
    assert rp2["current"]["kind"] == "next_station" and rp2["current"]["station"]["name"] == "가짜"


def test_replan_errors(client):
    assert client.post("/plans/none/replan", json={"rank": 1, "full_lot_ids": ["x"]}).status_code == 404
    pid = client.post("/plans", json=BODY).json()["plan_id"]
    assert client.post(f"/plans/{pid}/replan", json={"rank": 1, "full_lot_ids": ["none:0"]}).status_code == 400
    assert client.post(f"/plans/{pid}/replan", json={"rank": 1, "full_lot_ids": []}).status_code == 422


def test_plans_report_quota(client):
    data = client.post("/plans", json=BODY).json()
    assert data["quota_exceeded"] is False and data["notices"] == []


def test_plan_store_expires_before_tmap_limit():
    from datetime import timedelta

    now = [datetime(2026, 11, 20, 8, 0)]
    store = PlanStore(clock=lambda: now[0], max_items=2)
    assert store.ttl < timedelta(hours=24)  # TMAP 약관: 24시간 넘게 저장 금지
    a = store.put("a")
    assert store.get(a) == "a"
    now[0] += store.ttl
    assert store.get(a) is None
    ids = [store.put(x) for x in "xyz"]
    assert store.get(ids[0]) is None and store.get(ids[2]) == "z"  # 오래된 것부터 버린다
