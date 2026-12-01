"""Tests for the sensors that follow the current tariff time block."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.mojelektro_energy.api import MojElektroConnectionError
from homeassistant.components.recorder import Recorder
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

SENSOR = "sensor.moj_elektro_9_123456"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_current_block_and_change(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """Tuesday 1 Dec 2026 at 12:00 is block 1; at 14:00 it switches to 2."""
    freezer.move_to("2026-12-01T11:00:00+00:00")  # 12:00 in Ljubljana
    await _setup(hass, config_entry)

    block = hass.states.get(f"{SENSOR}_current_time_block")
    assert block.state == "1"
    assert block.attributes["season"] == "high"
    assert block.attributes["day_type"] == "workday"
    assert block.attributes["schedule_today"][2] == {
        "start": "07:00",
        "end": "14:00",
        "block": 1,
    }

    change = hass.states.get(f"{SENSOR}_next_time_block_change")
    assert change.state == "2026-12-01T13:00:00+00:00"
    assert change.attributes["next_block"] == 2

    # Agreed power for 2026 in the fixture: block 1 = 2.8 kW, block 2 = 4.4 kW.
    assert hass.states.get(f"{SENSOR}_current_agreed_power").state == "2.8"

    freezer.move_to("2026-12-01T13:00:00+00:00")
    async_fire_time_changed(hass, datetime(2026, 12, 1, 13, tzinfo=UTC))
    await hass.async_block_till_done()

    assert hass.states.get(f"{SENSOR}_current_time_block").state == "2"
    assert hass.states.get(f"{SENSOR}_current_agreed_power").state == "4.4"
    assert (
        hass.states.get(f"{SENSOR}_next_time_block_change").state
        == "2026-12-01T15:00:00+00:00"
    )


async def test_block_sensors_survive_api_outage(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """The clock-based sensors stay available when the API fails."""
    freezer.move_to("2026-12-01T11:00:00+00:00")
    await _setup(hass, config_entry)

    mock_client.get_readings.side_effect = MojElektroConnectionError("down")
    await config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get(f"{SENSOR}_current_time_block").state == "1"
    assert hass.states.get(f"{SENSOR}_current_agreed_power").state == STATE_UNAVAILABLE


async def test_agreed_power_by_block_attribute(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """The current agreed power sensor lists all blocks for the card."""
    freezer.move_to("2026-12-01T11:00:00+00:00")
    await _setup(hass, config_entry)

    state = hass.states.get(f"{SENSOR}_current_agreed_power")
    assert state.attributes["agreed_power_by_block"] == {
        "1": 2.8,
        "2": 4.4,
        "3": 4.5,
        "4": 4.5,
        "5": 4.5,
    }
