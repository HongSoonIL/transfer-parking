"""주차 상태 문구 3단계 (PRD 계산 로직 5). 순수 함수.

도착 예상 시각의 주차 상태를 여유·주의·혼잡으로 나눠 문구로만 보여준다. 확률·퍼센트는 쓰지 않는다.
예측 모듈은 하나고 들어가는 데이터만 다르다.

- 실시간 있는 곳(서울): 지금 남은 면 수, 주차면수, 도착까지 남은 시간, 이 시간대에 차는 속도(쌓인 실시간 기록).
- 실시간 없는 곳: 주차면수와 그 역의 시간대별 승차 인원으로 '이 시간대에 얼마나 붐비는 역인지'.
  첫차부터 도착 시각까지 누적 승차 ÷ 주차면수로 본다 (환승주차장은 아침에 차서 잘 비지 않으므로).
  승차 인원 자료가 없으면 단정하지 않고 '주의'로 둔다 (항상 플랜 B를 붙이므로).

실시간 기준값(5%·20%)은 서울 실시간 4주 백테스트로 2026-12-21 확정했다. 승차 인원 기준값은 아직 초기값이다.
값이 멈춘 센서는 실시간으로 믿지 않는다 (sensor_stuck). config.PARKING_* 참고.
"""

from dataclasses import dataclass
from datetime import datetime

RELAXED, CAUTION, CROWDED = "relaxed", "caution", "crowded"
LEVEL_LABEL = {RELAXED: "여유", CAUTION: "주의", CROWDED: "혼잡"}

# PRD 표 그대로. 실시간 없는 곳은 단정하지 않도록 '평소엔'이라고 쓴다.
TEXT = {
    (RELAXED, True): "도착할 때쯤 자리가 있을 거예요",
    (CAUTION, True): "자리가 없을 수 있어요",
    (CROWDED, True): "지금 거의 찼어요",
    (RELAXED, False): "평소엔 자리가 있는 시간이에요",
    (CAUTION, False): "자리가 없을 수 있어요",
    (CROWDED, False): "자리 찾기 어려운 시간이에요",
}


@dataclass
class LiveSnapshot:
    """서울 실시간 한 건과 그 시간대에 차는 속도."""

    available: int
    capacity: int
    observed_at: datetime
    fill_per_min: float | None = None  # 같은 요일 유형·시간대에 1분에 줄어드는 빈 면 (기록이 부족하면 None)


@dataclass
class Thresholds:
    relaxed_ratio: float  # 도착 때 빈 면 / 주차면수가 이 값 이상이면 여유
    crowded_ratio: float  # 지금 빈 면 / 주차면수가 이 값 미만이면 혼잡
    live_fresh_min: float  # 실시간 기록이 이보다 오래됐으면 쓰지 않는다
    live_lookahead_min: float  # 차는 속도를 모를 때 지금 값을 믿을 수 있는 도착까지 시간
    riders_per_space_relaxed: float  # 첫차부터 누적 승차 인원 / 주차면수가 이 값 이하면 여유
    riders_per_space_crowded: float  # 이 값 이상이면 혼잡


@dataclass
class ParkingStatus:
    level: str  # relaxed | caution | crowded
    live: bool  # 실시간 데이터로 판단했는지
    text: str
    basis: str  # 화면 보조 문구 (근거). 숫자는 면 수·시각만 쓴다

    @property
    def label(self) -> str:
        return LEVEL_LABEL[self.level]


def _status(level: str, live: bool, basis: str) -> ParkingStatus:
    return ParkingStatus(level, live, TEXT[(level, live)], basis)


def from_live(snap: LiveSnapshot, *, now: datetime, arrive_at: datetime, th: Thresholds) -> ParkingStatus | None:
    """실시간으로 판단. 기록이 오래됐거나 도착이 너무 멀어 지금 값으로 말하기 어려우면 None."""
    if snap.capacity <= 0:
        return None
    age = (now - snap.observed_at).total_seconds() / 60
    if age > th.live_fresh_min or age < -5:
        return None
    ahead = max((arrive_at - now).total_seconds() / 60, 0)
    if snap.fill_per_min is None and ahead > th.live_lookahead_min:
        return None
    avail_now = max(min(snap.available, snap.capacity), 0)
    projected = avail_now - (snap.fill_per_min or 0) * ahead
    basis = f"{snap.observed_at:%H:%M} 기준 남은 {avail_now}면 / {snap.capacity}면"
    if snap.fill_per_min:
        basis += " · 이 시간대에 차는 속도 반영"
    if avail_now < snap.capacity * th.crowded_ratio:
        return _status(CROWDED, True, basis)
    if projected >= snap.capacity * th.relaxed_ratio:
        return _status(RELAXED, True, basis)
    return _status(CAUTION, True, basis)


def from_pattern(riders: float | None, capacity: int | None, *, th: Thresholds) -> ParkingStatus:
    """실시간 없는 곳: 첫차부터 도착 시각까지 그 역 누적 승차 인원(하루 평균)을 주차면수로 나눠 본다."""
    if riders is None or not capacity:
        return _status(CAUTION, False, "실시간 정보가 없는 주차장이에요")
    per_space = riders / capacity
    if per_space <= th.riders_per_space_relaxed:
        return _status(RELAXED, False, "평소 이 시간까지 역 이용객이 적은 편이에요")
    if per_space >= th.riders_per_space_crowded:
        return _status(CROWDED, False, "평소 이 시간까지 역 이용객이 많아요")
    return _status(CAUTION, False, "평소 이 시간까지 역 이용객이 꽤 있어요")


def predict(*, live: LiveSnapshot | None, riders: float | None, capacity: int | None, now: datetime,
            arrive_at: datetime, th: Thresholds) -> ParkingStatus:
    """실시간이 쓸 만하면 실시간, 아니면 시간대 패턴."""
    if live is not None and (s := from_live(live, now=now, arrive_at=arrive_at, th=th)) is not None:
        return s
    return from_pattern(riders, capacity, th=th)


def sensor_stuck(distinct_values: int, records: int, *, max_distinct: int, min_records: int) -> bool:
    """최근 기록의 서로 다른 빈 면 값이 max_distinct 이하면 멈춘 센서로 본다.

    서울 실시간에는 몇 주 동안 한 값에 머물거나 두 값 사이만 오가는 곳이 있다. 그런 값으로 '여유'나
    '거의 찼어요'를 말하지 않도록 실시간을 버리고 승차 패턴으로 넘긴다. 기록이 min_records보다 적으면
    (수집을 막 시작한 경우) 판단하지 않는다.
    """
    return records >= min_records and distinct_values <= max_distinct


def fill_rate(points: list[tuple[datetime, int]], *, min_pairs: int) -> float | None:
    """같은 요일 유형·시간대의 (관측 시각, 빈 면) 기록 → 1분에 줄어드는 빈 면 평균.

    연속한 두 기록(30분 안)의 변화만 쓴다. 쌍이 min_pairs보다 적으면 None. 빈 면이 늘어나는 시간대면 0.
    """
    pts = sorted(points)
    rates = []
    for (t0, a0), (t1, a1) in zip(pts, pts[1:]):
        dt = (t1 - t0).total_seconds() / 60
        if 0 < dt <= 30:
            rates.append((a0 - a1) / dt)
    if len(rates) < min_pairs:
        return None
    return max(sum(rates) / len(rates), 0.0)
