"""PlanResult → 앱이 쓰는 JSON.

숫자(분·원·m)는 그대로 주고 화면 문구 중 서버 지식이 필요한 것(요금 규칙, 운영시간, 귀가 마감 근거,
비용 근거)만 문장으로 만들어 준다. 시각은 한국 시간 ISO 8601 (시간대 표기 없음).
"""

from datetime import datetime, timedelta

from engine import ranking
from engine.models import Baseline, Cost, DayType, Deadline, Lot, Option, PlanB, StationGroup, TransitPath
from engine.parking_status import ParkingStatus
from service.planner import PlanRequest, PlanResult, Replan
from service.present import (
    DAY_LABEL, FUEL_LABEL, PLAN_B_KIND, deadline_basis, deadline_text, fee_text, hours_text, parking_basis,
)

BASELINE_LABEL = {"drive_through": "자가용으로 끝까지", "transit_only": "대중교통만"}
STEP_LABEL = {"walk": "도보", "subway": "지하철", "bus": "버스"}


def iso(t: datetime | None) -> str | None:
    return t.isoformat(timespec="minutes") if t else None


def lot_out(lot: Lot, dt: DayType) -> dict:
    return {
        "lot_id": lot.lot_id,
        "name": lot.name,
        "lat": lot.point.lat,
        "lng": lot.point.lng,
        "capacity": lot.capacity,
        "lot_type": lot.lot_type,
        "is_transfer_lot": lot.is_transfer_lot,
        "walk_m": round(lot.walk_m),
        "walk_min": lot.walk_min,
        "fee_text": fee_text(lot.fee),
        "hours_text": hours_text(lot.hours, dt),
        "is_24h": lot.hours.is_24h,
        "reference_date": lot.reference_date,
    }


def status_out(s: ParkingStatus | None) -> dict | None:
    """주차 상태 문구 3단계. 확률·퍼센트 없이 문구와 근거(면 수·시각)만."""
    if s is None:
        return None
    return {"level": s.level, "label": s.label, "text": s.text, "basis": s.basis, "live": s.live}


def station_out(g: StationGroup) -> dict:
    return {"key": g.key, "name": g.name, "lines": g.lines, "lat": g.point.lat, "lng": g.point.lng}


def deadline_out(d: Deadline | None) -> dict | None:
    if d is None:
        return None
    return {
        "leave_by": iso(d.leave_by),
        "last_train": iso(d.last_train),
        "lot_close": iso(d.lot_close),
        "limited_by": d.limited_by,
        "basis": deadline_basis(d) if d.leave_by else None,
        "text": deadline_text(d),
        "notes": d.notes,
    }


def plan_b_out(b: PlanB | None, dt: DayType) -> dict | None:
    if b is None:
        return None
    return {
        "kind": b.kind,
        "kind_label": PLAN_B_KIND[b.kind],
        "label": b.label,
        "extra_min": round(b.extra_min),
        "lot": lot_out(b.lot, dt) if b.lot else None,
        "station": station_out(b.station) if b.station else None,
        "deadline": deadline_out(b.deadline),
        "parking_status": status_out(b.parking_status),
    }


def transit_label(p: TransitPath) -> str:
    rides = [s.name for s in p.steps if s.kind != "walk"]
    return " → ".join(rides) or "도보"


def _transit_title(p: TransitPath) -> str:
    kinds = {s.kind for s in p.steps if s.kind != "walk"}
    if kinds == {"subway"}:
        return "지하철"
    if kinds == {"bus"}:
        return "버스"
    return "대중교통" if kinds else "도보"


def steps_out(p: TransitPath) -> list[dict]:
    """대중교통 구간들. 버스는 bus_type으로 색을 고른다 (engine.buses: seoul_trunk, gyeonggi_village …)."""
    return [{"kind": s.kind, "kind_label": STEP_LABEL.get(s.kind, s.kind), "minutes": round(s.minutes),
             "name": s.name, "start": s.start, "end": s.end, "bus_type": s.bus_type} for s in p.steps]


def cost_out(c: Cost) -> dict:
    return {
        "total": c.total,
        "complete": c.complete,
        "fuel": c.fuel,
        "toll": c.toll,
        "parking": c.parking.amount,
        "parking_basis": c.parking.basis,
        "parking_basis_label": parking_basis(c.parking),
        "parking_note": c.parking.note,
        "transit": c.transit,
    }


def timeline(o: Option, dest_label: str) -> list[dict]:
    """경로 상세(F6) 구간: 운전 → 주차·도보 → 대중교통."""
    wait = round(o.first_wait_min)
    return [
        {"kind": "drive", "title": "운전", "minutes": round(o.drive.duration_min),
         "detail": f"출발지 → {o.lot.name} · {o.drive.distance_m / 1000:.1f}km"
                   + (f" · 통행료 {o.drive.toll:,}원" if o.drive.toll else "")},
        {"kind": "park_walk", "title": "주차·도보", "minutes": round(o.park_min + o.lot.walk_min),
         "detail": f"{o.lot.name} → {o.station.name}역 · 도보 {round(o.lot.walk_m)}m"},
        {"kind": "transit", "title": _transit_title(o.transit), "minutes": round(o.transit_min),
         "detail": f"{o.station.name}역 → {dest_label} · {transit_label(o.transit)}"
                   + (f" · 첫 열차 대기 {wait}분 포함" if wait > 0 else "")},
    ]


def option_out(rank: int, o: Option, dt: DayType, dest_label: str) -> dict:
    c = o.cost
    return {
        "rank": rank,
        "station": station_out(o.station),
        "total_min": round(o.total_min),
        "depart_at": iso(o.depart_at),
        "arrive_at": iso(o.arrive_at),
        "cost": cost_out(c),
        "route_label": f"운전 → 주차·도보 → {_transit_title(o.transit)}",
        "timeline": timeline(o, dest_label),
        "drive": {"distance_m": round(o.drive.distance_m), "minutes": round(o.drive.duration_min),
                  "toll": o.drive.toll},
        "transit": {
            "minutes": round(o.transit_min),
            "first_wait_min": round(o.first_wait_min),
            "fare": o.transit.fare,
            "label": transit_label(o.transit),
            "steps": steps_out(o.transit),
        },
        "lot": lot_out(o.lot, dt),
        "plan_b": plan_b_out(o.plan_b, dt),
        "parking_status": status_out(o.parking_status),
        "deadline": deadline_out(o.deadline),
        "warnings": o.warnings,
    }


def baseline_route(b: Baseline, depart: datetime, dt: DayType) -> dict | None:
    """비교 기준을 눌렀을 때 보여줄 경로 상세 (후보 카드의 timeline·drive·transit·lot·cost와 같은 꼴)."""
    if b.total_min is None or b.cost_detail is None:
        return None
    out: dict = {
        "depart_at": iso(depart),
        "arrive_at": iso(depart + timedelta(minutes=round(b.total_min))),
        "cost": cost_out(b.cost_detail),
        "drive": None, "transit": None, "lot": None, "timeline": [],
        "deadline": deadline_out(b.deadline), "plan_b": plan_b_out(b.plan_b, dt), "warnings": b.warnings,
    }
    if b.drive is not None:
        walk = b.lot.walk_min if b.lot else 0
        out["drive"] = {"distance_m": round(b.drive.distance_m), "minutes": round(b.drive.duration_min),
                        "toll": b.drive.toll}
        out["lot"] = lot_out(b.lot, dt) if b.lot else None
        out["timeline"] = [
            {"kind": "drive", "title": "운전", "minutes": round(b.drive.duration_min),
             "detail": f"출발지 → {b.lot.name if b.lot else '도착지'} · {b.drive.distance_m / 1000:.1f}km"},
            {"kind": "park_walk", "title": "주차·도보", "minutes": round(b.park_min + walk),
             "detail": f"{b.lot.name} → 도착지 · 도보 {round(b.lot.walk_m)}m" if b.lot else "도착지 주차"},
        ]
    if b.transit is not None:
        out["transit"] = {"minutes": round(b.total_min), "first_wait_min": round(b.first_wait_min),
                          "fare": b.transit.fare, "label": transit_label(b.transit), "steps": steps_out(b.transit)}
        out["timeline"] = [{"kind": "transit", "title": _transit_title(b.transit), "minutes": round(b.total_min),
                            "detail": transit_label(b.transit)}]
    return out


def baseline_out(b: Baseline | None, kind: str, depart: datetime | None = None,
                 dt: DayType = DayType.WEEKDAY) -> dict:
    if b is None:
        return {"kind": kind, "label": BASELINE_LABEL[kind], "ok": False, "total_min": None, "cost": None,
                "cost_complete": False, "detail": "계산하지 못했어요", "route": None}
    return {
        "kind": b.kind,
        "label": BASELINE_LABEL[b.kind],
        "ok": b.total_min is not None,
        "total_min": round(b.total_min) if b.total_min is not None else None,
        "cost": b.cost,
        "cost_complete": b.cost_complete,
        "detail": b.detail,
        "route": baseline_route(b, depart, dt) if depart else None,
    }


def plan_out(r: PlanResult, plan_id: str | None = None) -> dict:
    req = r.request
    return {
        "plan_id": plan_id,
        "origin": {"label": req.origin_label, "lat": req.origin.lat, "lng": req.origin.lng},
        "dest": {"label": req.dest_label, "lat": req.dest.lat, "lng": req.dest.lng},
        "depart_at": iso(r.depart_at),
        "depart_now": req.depart_at is None,
        "return_at": iso(req.return_at),
        "stay_min": round(req.stay_min) if req.stay_min is not None else None,
        "day_type": r.day_type.value,
        "day_label": DAY_LABEL[r.day_type],
        "order": req.order,
        "order_label": "빠른 순" if req.order == ranking.FAST else "저렴한 순",
        "fuel": {"kind": req.fuel, "label": FUEL_LABEL[req.fuel], "km_per_l": req.km_per_l,
                 "price": round(r.fuel_price), "region": r.fuel_region},
        "baselines": [baseline_out(r.drive_baseline, "drive_through", r.depart_at, r.day_type),
                      baseline_out(r.transit_baseline, "transit_only", r.depart_at, r.day_type)],
        "options": [option_out(i, o, r.day_type, req.dest_label) for i, o in enumerate(r.options, 1)],
        "dominated": r.dominated,
        "skipped": [{"station": name, "reason": why} for name, why in r.skipped],
        "quota_exceeded": r.quota_exceeded,
        "notices": r.notices,
    }


def replan_out(rp: Replan, plan_id: str, rank: int, req: PlanRequest, dt: DayType) -> dict:
    """'자리 없어요'(F8) 결과: 바꾼 곳(current)으로 내비를 다시 부르고, 그곳도 차 있으면 plan_b."""
    b, o = rp.switch, rp.option
    out = {"plan_id": plan_id, "rank": rank, "full_lot_ids": rp.full_lot_ids, "found": b is not None,
           "switched": plan_b_out(b, dt), "current": None, "plan_b": plan_b_out(rp.plan_b, dt)}
    if b is None:
        out["message"] = "더 안내할 주차장이 없어요. 도착지 근처 다른 주차장을 찾거나 대중교통으로 이어 가세요."
        return out
    lot = o.lot if o else b.lot
    nav = ({"name": lot.name, "lat": lot.point.lat, "lng": lot.point.lng} if lot
           else {"name": req.dest_label, "lat": req.dest.lat, "lng": req.dest.lng})
    out["current"] = {
        "kind": b.kind,
        "kind_label": PLAN_B_KIND[b.kind],
        "label": b.label,
        "extra_min": round(b.extra_min),
        "lot": lot_out(lot, dt) if lot else None,
        "station": station_out(o.station) if o else None,
        "transit_label": transit_label(o.transit) if o else None,
        "deadline": deadline_out(o.deadline if o else b.deadline),
        "parking_status": status_out(b.parking_status),
        "nav": nav,
    }
    extra = f"+{round(b.extra_min)}분" if round(b.extra_min) > 0 else "추가 시간 거의 없음"
    out["message"] = f"플랜 B로 바꿨어요: {b.label} ({extra})"
    if rp.plan_b is None:
        out["message"] += ". 여기도 차 있으면 더 안내할 주차장이 없어요"
    return out
