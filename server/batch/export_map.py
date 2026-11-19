"""매칭 검증 지도 생성 (1단계 완료 기준: "매칭이 지도에서 맞아 보임").

    python -m batch.export_map                 # 수도권
    python -m batch.export_map --bbox 37.3,126.6,37.9,127.3

data/out/match_map.html을 만든다. 브라우저로 열어서 확인한다.
  파란 점: 역 / 초록: 도보 기준 매칭 / 주황: 환승주차장 목록으로 매칭 / 보라: 역 이름으로 매칭 / 청록: 수동 추가
  회색: 역 1km 안인데 매칭 안 됨 / 속이 빈 점: 부설주차장 (건물 이용자 전용일 수 있음)
  선: 역-주차장 매칭
"""

import argparse
import json

import config
from db import connect

SQL_STATIONS = """
SELECT station_id, name, line, ST_Y(geom::geometry), ST_X(geom::geometry)
FROM stations
WHERE ST_Intersects(geom, ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326)::geography)
"""
SQL_LOTS = """
WITH st AS (
  SELECT station_id, geom FROM stations
  WHERE ST_Intersects(geom, ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326)::geography)
)
SELECT DISTINCT ON (l.lot_id) l.lot_id, l.name, ST_Y(l.geom::geometry), ST_X(l.geom::geometry),
       l.capacity, l.basic_minutes, l.basic_fee, l.extra_unit_minutes, l.extra_unit_fee,
       l.daily_max_fee, l.weekday_open, l.weekday_close, l.is_24h, l.is_transfer_lot,
       l.transfer_fee_note, l.seoul_code, l.reference_date::text, l.source, l.lot_type,
       EXISTS (SELECT 1 FROM station_parking sp WHERE sp.lot_id = l.lot_id) AS matched
FROM parking_lots l JOIN st ON ST_DWithin(l.geom, st.geom, 1000)
"""
SQL_PAIRS = """
SELECT sp.station_id, sp.lot_id, sp.walk_m, sp.walk_min, sp.match_reason
FROM station_parking sp JOIN stations s USING (station_id)
WHERE ST_Intersects(s.geom, ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326)::geography)
"""
SQL_UNLINKED = "SELECT line, station_name, lot_name, reason FROM transfer_lot_links WHERE lot_id IS NULL"
SQL_LIVE = """
SELECT DISTINCT ON (seoul_code) seoul_code, available, capacity, observed_at::text
FROM parking_live ORDER BY seoul_code, observed_at DESC
"""


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bbox", default="36.9,126.4,38.1,127.7", help="남,서,북,동 (기본: 수도권)")
    args = ap.parse_args(argv)
    s, w, n, e = (float(x) for x in args.bbox.split(","))
    q = {"s": s, "w": w, "n": n, "e": e}

    with connect() as conn:
        stations = conn.execute(SQL_STATIONS, q).fetchall()
        lots = conn.execute(SQL_LOTS, q).fetchall()
        pairs = conn.execute(SQL_PAIRS, q).fetchall()
        unlinked = conn.execute(SQL_UNLINKED).fetchall()
        live = {r[0]: r[1:] for r in conn.execute(SQL_LIVE).fetchall()}

    data = {
        "stations": [dict(zip(("id", "name", "line", "lat", "lng"), r)) for r in stations],
        "lots": [
            dict(
                zip(
                    ("id", "name", "lat", "lng", "cap", "bmin", "bfee", "xmin", "xfee", "day",
                     "open", "close", "h24", "transfer", "tfee", "seoul", "ref", "src", "type", "matched"),
                    r,
                ),
                live=live.get(r[15]) if r[15] else None,
            )
            for r in lots
        ],
        "pairs": [dict(zip(("s", "l", "walk", "min", "reason"), r)) for r in pairs],
        "unlinked": [dict(zip(("line", "station", "lot", "reason"), r)) for r in unlinked],
    }
    config.OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = config.OUT_DIR / "match_map.html"
    payload = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    out.write_text(TEMPLATE.replace("__DATA__", payload), encoding="utf-8")
    print(f"역 {len(stations):,} · 주차장 {len(lots):,} · 매칭 {len(pairs):,} → {out}")


TEMPLATE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>역-주차장 매칭 검증</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<style>
  :root { --bg:#fff; --fg:#1d1d1f; --muted:#6e6e73; --line:#d2d2d7; --panel:#fafafa; }
  @media (prefers-color-scheme: dark) { :root { --bg:#1c1c1e; --fg:#f5f5f7; --muted:#a1a1a6; --line:#3a3a3c; --panel:#2c2c2e; } }
  html,body { margin:0; height:100%; background:var(--bg); color:var(--fg);
    font:14px/1.45 -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif; }
  #wrap { display:flex; height:100%; }
  #side { width:320px; overflow:auto; border-right:1px solid var(--line); padding:12px 16px; background:var(--panel); box-sizing:border-box; }
  #map { flex:1; }
  h1 { font-size:16px; margin:0 0 8px; }
  input { width:100%; box-sizing:border-box; padding:8px; border:1px solid var(--line); border-radius:6px; background:var(--bg); color:var(--fg); }
  .muted { color:var(--muted); font-size:12px; }
  .legend span { display:inline-block; width:10px; height:10px; border-radius:50%; margin:0 4px 0 10px; vertical-align:middle; }
  .legend span:first-child { margin-left:0; }
  ul { padding-left:16px; } li { margin:4px 0; cursor:pointer; }
  .stat { margin:10px 0; }
  @media (max-width: 700px) { #wrap { flex-direction:column; } #side { width:100%; height:40%; border-right:0; border-bottom:1px solid var(--line); } }
</style></head><body>
<div id="wrap">
  <div id="side">
    <h1>역-주차장 매칭 검증</h1>
    <div class="legend muted"><span style="background:#2563eb"></span>역<span style="background:#16a34a"></span>도보 매칭
      <span style="background:#ea580c"></span>환승목록 매칭<span style="background:#7c3aed"></span>역 이름 매칭<span style="background:#0891b2"></span>수동 추가
      <span style="background:#9ca3af"></span>미매칭(1km 안)<span style="background:transparent;border:2px solid #6e6e73;width:6px;height:6px"></span>부설주차장</div>
    <p><input id="q" placeholder="역 이름 검색 (예: 운정중앙)"></p>
    <ul id="results"></ul>
    <div class="stat" id="stat"></div>
    <details><summary>좌표를 못 찾은 환승주차장 <span id="ucount"></span></summary><ul id="unlinked" class="muted"></ul></details>
  </div>
  <div id="map"></div>
</div>
<script>
const D = __DATA__;
const map = L.map('map', { preferCanvas: true }).setView([37.62, 126.85], 11);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
  { maxZoom: 19, attribution: '&copy; OpenStreetMap' }).addTo(map);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const st = Object.fromEntries(D.stations.map(s => [s.id, s]));
const lots = Object.fromEntries(D.lots.map(l => [l.id, l]));
const REASON_COLOR = { walk: '#16a34a', transfer_list: '#ea580c', station_name: '#7c3aed', manual: '#0891b2' };
const won = v => v == null ? '?' : v.toLocaleString() + '원';
function lotPopup(l) {
  const fee = l.bfee != null ? `기본 ${l.bmin ?? '?'}분 ${won(l.bfee)}` + (l.xfee ? ` · 추가 ${l.xmin}분 ${won(l.xfee)}` : '') : '요금 정보 없음';
  const live = l.live ? `<br>실시간: 남은 ${l.live[0]} / ${l.live[1]}면 (${esc(l.live[2])})` : (l.seoul ? '<br>실시간 코드 ' + esc(l.seoul) : '');
  return `<b>${esc(l.name)}</b><br>${l.cap ?? '?'}면 · ${esc(fee)}` +
    (l.day ? ` · 1일 ${won(l.day)}` : '') +
    `<br>운영 ${l.h24 ? '24시간' : esc((l.open ?? '?') + '~' + (l.close ?? '?'))}` +
    (l.transfer ? `<br>환승주차장` + (l.tfee ? ` · ${esc(l.tfee)}` : '') : '') +
    (l.type === '부설' ? '<br><b>부설주차장</b> · 건물 이용자 전용일 수 있음' : (l.type ? `<br>${esc(l.type)}주차장` : '')) + live +
    `<br><span style="color:#888">${esc(l.src)} · 기준일 ${esc(l.ref ?? '?')}</span>`;
}
const pairLayer = L.layerGroup().addTo(map);
for (const p of D.pairs) {
  const s = st[p.s], l = lots[p.l]; if (!s || !l) continue;
  L.polyline([[s.lat, s.lng], [l.lat, l.lng]], { color: REASON_COLOR[p.reason] || '#16a34a', weight: 1.5, opacity: .7, dashArray: lots[p.l].type === '부설' ? '4 4' : null })
    .bindTooltip(`도보 약 ${Math.round(p.walk)}m · ${p.min}분`).addTo(pairLayer);
}
// 한 주차장이 여러 역에 붙으면 환승목록 > 역 이름 > 도보 순으로 색을 고른다
const RANK = { manual: 4, transfer_list: 3, station_name: 2, walk: 1 };
const bestReason = {};
for (const p of D.pairs) if ((RANK[p.reason] || 0) > (RANK[bestReason[p.l]] || 0)) bestReason[p.l] = p.reason;
for (const l of D.lots) {
  const color = !l.matched ? '#9ca3af' : REASON_COLOR[bestReason[l.id]] || '#16a34a';
  const annex = l.type === '부설';
  L.circleMarker([l.lat, l.lng], { radius: l.matched ? 6 : 4, color, fillColor: color,
    fillOpacity: annex ? 0 : .8, weight: annex ? 2.5 : 1 })
    .bindPopup(lotPopup(l)).addTo(map);
}
const count = {}; for (const p of D.pairs) count[p.s] = (count[p.s] || 0) + 1;
const markers = {};
for (const s of D.stations) {
  markers[s.id] = L.circleMarker([s.lat, s.lng], { radius: 7, color: '#1e3a8a', fillColor: '#2563eb', fillOpacity: 1, weight: 2 })
    .bindPopup(`<b>${esc(s.name)}</b> · ${esc(s.line)}<br>매칭 주차장 ${count[s.id] || 0}곳`).addTo(map);
}
const withLots = D.stations.filter(s => count[s.id]).length;
document.getElementById('stat').innerHTML =
  `역 ${D.stations.length} · 주차장이 매칭된 역 ${withLots} · 매칭 ${D.pairs.length}쌍<br><span class="muted">범위 안 주차장 ${D.lots.length} (역 1km 안)</span>`;
const q = document.getElementById('q'), res = document.getElementById('results');
q.addEventListener('input', () => {
  const t = q.value.trim(); res.innerHTML = '';
  if (!t) return;
  for (const s of D.stations.filter(s => s.name.includes(t)).slice(0, 20)) {
    const li = document.createElement('li');
    li.textContent = `${s.name} · ${s.line} (${count[s.id] || 0})`;
    li.onclick = () => { map.setView([s.lat, s.lng], 16); markers[s.id].openPopup(); };
    res.appendChild(li);
  }
});
document.getElementById('ucount').textContent = `(${D.unlinked.length})`;
document.getElementById('unlinked').innerHTML = D.unlinked.map(u =>
  `<li>${esc(u.line)} ${esc(u.station)} · ${esc(u.lot)} — ${esc(u.reason)}</li>`).join('');
</script></body></html>
"""

if __name__ == "__main__":
    main()
