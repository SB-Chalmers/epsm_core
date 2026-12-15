"""A weather file is parsed once per content and year, however many cases check it."""

import shutil

import pytest

from epsm_core import weather as weather_module
from epsm_core.weather import validate_epw_calendar


def _epw(tmp_path, synthetic_weather):
    target = tmp_path / "local.epw"
    shutil.copyfile(synthetic_weather, target)
    return target


@pytest.fixture
def counted(monkeypatch):
    calls = []
    original = weather_module._check_epw_calendar

    def check(path, year):
        calls.append(path)
        return original(path, year)

    monkeypatch.setattr(weather_module, "_check_epw_calendar", check)
    monkeypatch.setattr(weather_module, "_CALENDAR_CHECKS", type(weather_module._CALENDAR_CHECKS)())
    return calls


def test_unchanged_file_is_parsed_once(tmp_path, synthetic_weather, counted):
    path = _epw(tmp_path, synthetic_weather)
    first = validate_epw_calendar(path, 2023)
    first["hour_count"] = -1  # callers get their own copy
    assert validate_epw_calendar(str(path), 2023)["hour_count"] == 8760
    assert len(counted) == 1


def test_changed_content_or_year_is_checked_again(tmp_path, synthetic_weather, counted):
    path = _epw(tmp_path, synthetic_weather)
    validate_epw_calendar(path, 2023)
    with pytest.raises(ValueError):
        validate_epw_calendar(path, 2024)
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[:-1]))  # drop the last hour
    with pytest.raises(ValueError):
        validate_epw_calendar(path, 2023)
    assert len(counted) == 3
