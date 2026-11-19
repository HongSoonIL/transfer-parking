"""거리 계산 (순수 함수)."""

from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_M = 6_371_008.8


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """두 WGS84 좌표 사이의 대원거리(m)."""
    p1, p2 = radians(lat1), radians(lat2)
    dp, dl = p2 - p1, radians(lng2 - lng1)
    h = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(h))


def is_valid_korea_coord(lat: float | None, lng: float | None) -> bool:
    """제주 포함 대한민국 대략 범위 안의 좌표인지. 0,0이나 위경도 뒤바뀜을 거른다."""
    if lat is None or lng is None:
        return False
    return 33.0 <= lat <= 38.9 and 124.5 <= lng <= 132.0
