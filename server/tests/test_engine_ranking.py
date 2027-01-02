from datetime import datetime

from engine.candidates import ordered_lots, select_candidates
from engine.models import (
    Baseline, Cost, DriveLeg, FeeEstimate, FeeRule, Lot, Option, Point, StationGroup, TransitPath,
)
from engine.ranking import (
    CHEAP, FAST, dominated_by_drive, pick_other_station, plan_b_drive_through, plan_b_next_station,
    plan_b_same_station, rank,
)

M = 1 / 111_195  # 위도 1m
ORIGIN = Point(37.90, 126.80)
DEST = Point(37.56, 126.98)
RULES = dict(radius_m=30_000, min_from_origin_m=1_000, behind_ok_m=5_000)


def lot(i, *, fee=None, walk=3.0, cap=100, lot_type="노외", point=None):
    return Lot(f"national:{i}", f"주차장{i}", point or Point(37.70, 126.76), walk_m=walk * 70, walk_min=walk,
               capacity=cap, lot_type=lot_type, fee=fee or FeeRule(daily_max_fee=9000))


def group(key, name, p, lots, line="경의중앙선"):
    return StationGroup(key, name, [line], p, lots)


def test_select_candidates_filters_radius_and_direction():
    near = group("a", "가까운역", Point(37.80, 126.82), [lot(1)])
    behind = group("b", "반대편", Point(37.98, 126.78), [lot(2)])  # 도착지에서 출발지보다 멂
    far = group("c", "먼역", Point(37.57, 126.97), [lot(3)])  # 반경 밖
    no_lots = group("d", "주차장없음", Point(37.80, 126.83), [])
    got = select_candidates(ORIGIN, DEST, [near, behind, far, no_lots], limit=8, **RULES)
    assert [g.name for g in got] == ["가까운역"]


def test_select_candidates_gives_one_place_to_the_closest_station():
    # 평택 → 서울역: 가는 길 위의 먼 역들이 직선거리 합으로는 앞서서, 운전이 가장 짧은 역이 빠졌다
    ahead = [group(f"a{i}", f"앞역{i}", Point(37.78 - i * 0.01, 126.86 + i * 0.005), [lot(i)]) for i in range(4)]
    close = group("c", "가장가까운역", Point(37.91, 126.83), [lot(8)])  # 출발지에서 3km, 조금 뒤쪽
    walkable = group("w", "걸어갈역", Point(37.895, 126.80), [lot(9)])  # 600m: 걸어가면 되니 자리를 주지 않는다
    names = [g.name for g in select_candidates(ORIGIN, DEST, ahead + [close, walkable], limit=3, **RULES)]
    assert "가장가까운역" in names and len(names) == 3
    without = [g.name for g in select_candidates(ORIGIN, DEST, ahead + [walkable], limit=3, **RULES)]
    assert "앞역0" in without  # 걸어갈 역 말고 가장 가까운 역


def test_select_candidates_gives_one_place_to_the_closest_gtx_station():
    # 운정 → 판교: 가는 길에 노선이 많으면 GTX 역이 직선거리 점수에서 밀려, 20분 빠른 길이 통째로 빠졌다
    others = [group(f"o{i}", f"기타{i}", Point(37.80 - i * 0.01, 126.86 + i * 0.01), [lot(i)], line=f"{i}호선")
              for i in range(1, 7)]
    others.append(group("c", "가장가까운역", Point(37.885, 126.81), [lot(9)]))
    gtx = "수도권 광역급행철도"  # 역사마스터의 GTX-A 이름
    near = group("g1", "가까운GTX", Point(37.91, 126.76), [lot(20)], line=gtx)  # 조금 뒤쪽, 3.7km
    far = group("g2", "먼GTX", Point(37.70, 126.75), [lot(21)], line=gtx)
    got = [g.name for g in select_candidates(ORIGIN, DEST, [*others, far, near], limit=4, **RULES)]
    assert "가까운GTX" in got and "먼GTX" not in got and len(got) == 4
    no_lots = group("g3", "주차장없는GTX", Point(37.90, 126.82), [], line=gtx)
    assert "주차장없는GTX" not in [g.name for g in select_candidates(ORIGIN, DEST, [*others, no_lots], limit=4, **RULES)]


def test_select_candidates_keeps_one_per_line_before_filling():
    line_a = [group(f"a{i}", f"A{i}", Point(37.85 - i * 0.01, 126.83 + i * 0.01), [lot(i)]) for i in range(5)]
    other = group("b", "GTX", Point(37.72, 126.73), [lot(9)], line="GTX-A")  # 점수는 나쁘지만 다른 노선
    got = select_candidates(ORIGIN, DEST, line_a + [other], limit=3, **RULES)
    assert "GTX" in [g.name for g in got] and len(got) == 3


def test_select_candidates_counts_every_line_of_a_transfer_station():
    # 화정(3호선)이 점수가 가장 좋고, 대곡은 3호선·GTX-A 환승역. 첫 노선만 보면 대곡이 3호선 자리를 잃고 빠진다
    line3 = [group(f"h{i}", f"3호선{i}", Point(37.85 - i * 0.01, 126.83 + i * 0.01), [lot(i)], line="3호선")
             for i in range(3)]
    others = [group(f"o{i}", f"기타{i}", Point(37.80 - i * 0.01, 126.86 + i * 0.01), [lot(10 + i)], line=f"{i}호선x")
              for i in range(2)]
    daegok = StationGroup("d", "대곡", ["3호선", "GTX-A"], Point(37.72, 126.73), [lot(20)])
    got = select_candidates(ORIGIN, DEST, line3 + others + [daegok], limit=4, **RULES)
    assert "대곡" in [g.name for g in got] and len(got) == 4


def test_bus_class_seoul_and_gyeonggi():
    from engine.buses import bus_class

    assert bus_class("간선", "501") == "seoul_trunk"
    assert bus_class("지선", "5511") == "seoul_branch"
    assert bus_class("마을", "동작01") == "seoul_village"
    assert bus_class("마을", "영등포10") == "seoul_village"
    assert bus_class("마을", "075") == "gyeonggi_village"
    assert bus_class("일반", "92-1") == "city"
    assert bus_class("좌석", "830") == "seat"
    assert bus_class("직행", "1200") == "express"
    assert bus_class("광역", "M7111") == "express"
    assert bus_class("공항", "6001") == ""
    assert bus_class(None, "501") == ""


def test_ordered_lots_prefers_public_large_cheap_close():
    attached = lot(1, fee=FeeRule(is_free=True), lot_type="부설")
    small = lot(2, fee=FeeRule(is_free=True), cap=10)
    unknown = lot(3, fee=FeeRule())
    cheap_far = lot(4, fee=FeeRule(daily_max_fee=6000), walk=6)
    cheap_near = lot(5, fee=FeeRule(daily_max_fee=6000), walk=2)
    pricey = lot(6, fee=FeeRule(daily_max_fee=9000), walk=1)
    g = group("s", "역", Point(37.7, 126.76), [attached, small, unknown, cheap_far, cheap_near, pricey])
    order = ordered_lots(g, lambda l: l.fee.daily_max_fee if not l.fee.is_free else 0, min_capacity=30)
    assert [l.lot_id[-1] for l in order] == ["5", "4", "6", "3", "2", "1"]


def option(key, *, total_drive=20, transit=60, cost=10000, complete=True, walk=3, p=None):
    g = group(key, key, p or Point(37.7, 126.76), [])
    return Option(
        station=g, lot=lot(key, walk=walk, point=p), drive=DriveLeg(20_000, total_drive, 0),
        transit=TransitPath(transit, 1750, []), park_min=3, transit_min=transit,
        cost=Cost(fuel=cost, toll=0, parking=FeeEstimate(0 if complete else None, "free"), transit=0),
        depart_at=datetime(2026, 11, 20, 8), arrive_at=datetime(2026, 11, 20, 9),
    )


def test_rank_fast_and_cheap_orders():
    a = option("A", total_drive=20, cost=15000)
    b = option("B", total_drive=30, cost=8000)
    c = option("C", total_drive=20, cost=12000)
    assert [o.station.key for o in rank([a, b, c], FAST, None, 5)] == ["C", "A", "B"]
    assert [o.station.key for o in rank([a, b, c], CHEAP, None, 5)] == ["B", "C", "A"]


def test_cheap_order_puts_unknown_fee_last():
    known = option("K", cost=20000)
    unknown = option("U", cost=5000, complete=False)
    assert [o.station.key for o in rank([unknown, known], CHEAP, None, 5)] == ["K", "U"]


def test_dominated_by_drive_is_removed():
    drive = Baseline("drive_through", 80, 30000, True)
    slow_pricey = option("X", total_drive=40, transit=60, cost=35000)  # 106분, 35,000원
    slow_cheap = option("Y", total_drive=40, transit=60, cost=9000)
    assert dominated_by_drive(slow_pricey, drive)
    assert not dominated_by_drive(slow_cheap, drive)
    assert [o.station.key for o in rank([slow_pricey, slow_cheap], FAST, drive, 5)] == ["Y"]
    # 자가용 비용을 모르면 빼지 않는다
    assert not dominated_by_drive(slow_pricey, Baseline("drive_through", 80, 20000, False))


def test_pricier_option_must_be_five_minutes_faster_than_driving():
    # 2026-12-27 노들역: 자가용 64분 25,995원, 노들 62분 44,737원 → 뺀다
    drive = Baseline("drive_through", 64, 25995, True)
    barely = option("N", total_drive=36, transit=20, cost=44737)  # 62분 (주차·도보 6분 포함)
    enough = option("F", total_drive=30, transit=23, cost=44737)  # 59분, 정확히 5분 빠름
    cheaper = option("C", total_drive=36, transit=20, cost=20000)
    assert barely.total_min == 62 and enough.total_min == 59
    assert dominated_by_drive(barely, drive)
    assert not dominated_by_drive(enough, drive)
    assert not dominated_by_drive(cheaper, drive)
    # 같은 값이면 비싼 게 아니다
    assert not dominated_by_drive(option("S", total_drive=36, transit=20, cost=25995), drive)
    assert [o.station.key for o in rank([barely, enough, cheaper], FAST, drive, 5)] == ["F", "C"]


def test_pricier_option_that_is_mostly_driving_is_removed():
    # 2026-12-31 노들역(중산마을 → 중앙대): 6분 빠르지만 자가용 운전 72분 중 56분을 운전하고 1.9만 원 비쌈
    drive = Baseline("drive_through", 82, 32144, True, drive=DriveLeg(37_000, 72, 2200))
    nodeul = option("N", total_drive=56, transit=14, cost=50877)  # 76분
    daegok = option("D", total_drive=21, transit=49, cost=40000)  # 76분, 비싸도 운전이 짧으면 남긴다
    cheaper = option("C", total_drive=56, transit=14, cost=32144)  # 많이 운전해도 자가용보다 비싸지 않으면 남긴다
    assert nodeul.total_min == 76 and daegok.total_min == 76
    assert dominated_by_drive(nodeul, drive)
    assert not dominated_by_drive(daegok, drive)
    assert not dominated_by_drive(cheaper, drive)
    # 경계: 정확히 70%면 뺀다
    exact = Baseline("drive_through", 120, 30000, True, drive=DriveLeg(50_000, 100, 0))
    assert dominated_by_drive(option("E", total_drive=70, transit=20, cost=40000), exact)
    assert not dominated_by_drive(option("L", total_drive=69, transit=20, cost=40000), exact)


def test_plan_b_same_station_extra_minutes():
    o = option("A", walk=3)
    alt = lot("alt", walk=6, point=Point(o.lot.point.lat + 600 * M, o.lot.point.lng))
    b = plan_b_same_station(o, alt, None, detour_factor=1.4, m_per_min=300)
    assert b.kind == "same_station" and b.extra_min == 3 + 3  # 운전 840m≈3분 + 도보 3분 더


def test_pick_other_station_prefers_closest_switch_not_next_rank():
    here = option("원당", p=Point(37.65, 126.84))
    north = option("파주", p=Point(37.82, 126.79), transit=80)  # 순위상 다음이지만 반대 방향
    near = option("삼송", p=Point(37.65, 126.90), transit=70)
    assert pick_other_station(here, [here, north, near], detour_factor=1.4, m_per_min=500) is near
    b = plan_b_next_station(here, near, move_min=8)
    assert b.kind == "next_station" and b.extra_min == 8 + 3 + 3 + 70 - (3 + 60)
    assert pick_other_station(here, [here], detour_factor=1.4, m_per_min=500) is None


def test_plan_b_names_the_station_once():
    here, there = option("원당"), option("평택지제")
    there.lot.name = "평택지제역 주차장"
    assert plan_b_next_station(here, there, move_min=8).label == "다른 환승 지점 · 평택지제역 주차장"
    there.lot.name = "지제공영주차장"
    assert plan_b_next_station(here, there, move_min=8).label == "다른 환승 지점 · 평택지제역 지제공영주차장"


def test_plan_b_drive_through_never_negative():
    o = option("A", transit=90)
    b = plan_b_drive_through(o, move_min=50, dest_walk_min=4, park_min=3)
    assert b.kind == "drive_through" and b.extra_min == 0
