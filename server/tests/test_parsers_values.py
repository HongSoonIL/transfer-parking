from datetime import date

import pytest

from batch.parsers import normalize_name, station_base_name, to_date, to_hhmm, to_int


@pytest.mark.parametrize(
    "raw, expected",
    [("0900", "09:00"), ("900", "09:00"), ("9:00", "09:00"), ("09:00:00", "09:00"),
     ("2400", "24:00"), ("0000", "00:00"), ("2430", None), ("abc", None), ("", None), (None, None)],
)
def test_to_hhmm(raw, expected):
    assert to_hhmm(raw) == expected


@pytest.mark.parametrize("raw, expected", [("1,000", 1000), ("50.0", 50), (430.0, 430), ("", None), ("-", None)])
def test_to_int(raw, expected):
    assert to_int(raw) == expected


def test_to_date():
    assert to_date("2026-11-02 17:11:12") == date(2026, 11, 2)
    assert to_date("20250918") == date(2025, 9, 18)
    assert to_date("없음") is None


def test_normalize_name_strips_suffix_and_brackets():
    assert normalize_name("운정역 환승주차장(공영)") == "운정역"
    assert normalize_name("세종로 공영주차장(구)") == "세종로"


def test_station_base_name():
    assert station_base_name("운정중앙역") == "운정중앙"
    assert station_base_name("운정중앙") == "운정중앙"
    assert station_base_name("서울역") == "서울"
