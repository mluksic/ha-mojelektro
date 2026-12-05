"""Tests for the get_peaks and get_readings actions."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import yaml

from custom_components.mojelektro_energy.api import (
    MojElektroConnectionError,
    ReadingType,
)
from custom_components.mojelektro_energy.const import DOMAIN
from homeassistant.components.recorder import Recorder
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component

from .conftest import USAGE_POINT_ID


@pytest.fixture(autouse=True)
async def setup_entry(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """Noon on 1 Dec 2026; the fixture has readings for 28-30 Nov."""
    freezer.move_to("2026-12-01T11:00:00+00:00")
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    mock_client.get_readings.reset_mock()


async def _call(hass: HomeAssistant, action: str, **data: Any) -> dict[str, Any]:
    return await hass.services.async_call(
        DOMAIN, action, data, blocking=True, return_response=True
    )


async def test_get_peaks_defaults_to_latest_month(
    hass: HomeAssistant, mock_client: AsyncMock
) -> None:
    """Without dates: from the 1st of the month of the latest data to that day."""
    result = await _call(hass, "get_peaks")

    mock_client.get_readings.assert_awaited_once_with(
        USAGE_POINT_ID,
        date(2026, 11, 1),
        date(2026, 12, 1),
        [ReadingType.ENERGY_IMPORT],
    )
    assert result["usage_point"] == USAGE_POINT_ID
    assert (result["start_date"], result["end_date"]) == ("2026-11-01", "2026-11-30")
    assert result["data_until"] == "2026-12-01T00:00:00+01:00"
    # High season: blocks 1-4 occur, block 5 does not.
    assert [b["block"] for b in result["blocks"]] == [1, 2, 3, 4]

    block_1 = result["blocks"][0]
    # Block 1 is only on Monday 30 Nov (7-14 and 16-20): 11 hours.
    assert block_1["intervals"] == 44
    assert block_1["overshoot_intervals"] == 1
    assert block_1["peaks"][0] == {
        "start": "2026-11-30T18:00:00+01:00",
        "block": 1,
        "power_kw": 6.0,
        "agreed_power_kw": 2.8,
        "over_kw": 3.2,
        "estimated": True,
    }
    # The rest are equal 1.6 kW values, earliest first.
    assert [p["start"][11:16] for p in block_1["peaks"][1:]] == [
        "07:45",
        "08:45",
        "09:45",
        "10:45",
    ]
    assert all(p["over_kw"] == 0 for p in block_1["peaks"][1:])


async def test_get_peaks_one_block(hass: HomeAssistant) -> None:
    """Filter by block and limit the number of peaks."""
    result = await _call(
        hass,
        "get_peaks",
        start_date="2026-11-28",
        end_date="2026-11-29",
        block=2,
        limit=2,
    )

    assert [b["block"] for b in result["blocks"]] == [2]
    peaks = result["blocks"][0]["peaks"]
    assert len(peaks) == 2
    # The weekend before: only 28-29 Nov are counted.
    assert all(p["start"].startswith(("2026-11-28", "2026-11-29")) for p in peaks)
    assert peaks[0]["agreed_power_kw"] == 4.4


async def test_get_readings_one_day(
    hass: HomeAssistant, mock_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    """Every interval of the day, without the neighbouring days."""
    result = await _call(
        hass,
        "get_readings",
        config_entry_id=config_entry.entry_id,
        start_date="2026-11-30",
    )

    mock_client.get_readings.assert_awaited_once_with(
        USAGE_POINT_ID,
        date(2026, 11, 30),
        date(2026, 12, 1),
        [ReadingType.ENERGY_IMPORT, ReadingType.ENERGY_EXPORT],
    )
    assert result["end_date"] == "2026-11-30"
    readings = result["readings"]
    assert len(readings) == 96
    assert readings[0] == {
        "start": "2026-11-30T00:00:00+01:00",
        "block": 3,
        "power_kw": 0.4,
        "agreed_power_kw": 4.5,
        "over_kw": 0.0,
        "estimated": False,
        "export_power_kw": 0.0,
    }
    peak = readings[18 * 4]
    assert peak["start"] == "2026-11-30T18:00:00+01:00"
    assert (peak["block"], peak["power_kw"], peak["over_kw"]) == (1, 6.0, 3.2)


@pytest.mark.parametrize(
    ("action", "data", "key"),
    [
        (
            "get_peaks",
            {"start_date": "2026-11-30", "end_date": "2026-11-01"},
            "end_before_start",
        ),
        (
            "get_readings",
            {"start_date": "2026-11-01", "end_date": "2026-11-08"},
            "range_too_long",
        ),
        (
            "get_peaks",
            {"start_date": "2025-11-01", "end_date": "2026-11-30"},
            "range_too_long",
        ),
        (
            "get_peaks",
            {"start_date": "2024-12-01", "end_date": "2024-12-31"},
            "too_old",
        ),
    ],
)
async def test_invalid_ranges(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    action: str,
    data: dict[str, str],
    key: str,
) -> None:
    """Bad ranges fail with a readable message before calling the API."""
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, action, **data)
    assert err.value.translation_key == key
    mock_client.get_readings.assert_not_called()


async def test_api_error(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    """API failures surface as an action error, not a crash."""
    mock_client.get_readings.side_effect = MojElektroConnectionError("timeout")
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "get_readings")
    assert err.value.translation_key == "api_error"


async def test_script_from_docs(hass: HomeAssistant) -> None:
    """The documented script example passes the peaks back to its caller."""
    docs = Path(__file__).parents[1] / "docs" / "actions.md"
    text = docs.read_text(encoding="utf-8")
    example = text.split("```yaml\nmoj_elektro_peaks:", 1)[1].split("```", 1)[0]
    config = yaml.safe_load("moj_elektro_peaks:" + example)

    assert await async_setup_component(hass, "script", {"script": config})
    result = await hass.services.async_call(
        "script",
        "moj_elektro_peaks",
        {"start_date": "2026-11-28", "end_date": "2026-11-30"},
        blocking=True,
        return_response=True,
    )
    assert result["blocks"][0]["peaks"][0]["power_kw"] == 6.0
