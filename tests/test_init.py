"""Tests for setup, sensors, statistics import and diagnostics."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.mojelektro_energy.api import MojElektroAuthError, ReadingType
from custom_components.mojelektro_energy.const import DOMAIN
from custom_components.mojelektro_energy.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant

from .conftest import TOKEN, USAGE_POINT_ID

IMPORT_STAT = f"{DOMAIN}:9_123456_energy_import"
EXPORT_STAT = f"{DOMAIN}:9_123456_energy_export"
SENSOR = "sensor.moj_elektro_9_123456"


@pytest.fixture(autouse=True)
def frozen_time(freezer: FrozenDateTimeFactory) -> None:
    """Pretend it is noon on 1 Dec 2026, the morning the fixture data arrived."""
    freezer.move_to("2026-12-01T11:00:00+00:00")


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)


async def _hourly(hass: HomeAssistant, stat_id: str) -> list[dict[str, Any]]:
    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        datetime(2026, 1, 1, tzinfo=UTC),
        None,
        {stat_id},
        "hour",
        None,
        {"state", "sum"},
    )
    return rows.get(stat_id, [])


async def test_setup_creates_sensors(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """Sensors show agreed power and the last complete day."""
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    # Valid agreed power for 2026 (a superseded record exists for the same year).
    assert hass.states.get(f"{SENSOR}_agreed_power_block_1").state == "2.8"
    assert hass.states.get(f"{SENSOR}_agreed_power_block_5").state == "4.5"

    energy = hass.states.get(f"{SENSOR}_last_day_energy_import")
    assert float(energy.state) == pytest.approx(25.4)
    assert energy.attributes["date"] == "2026-11-30"
    assert energy.attributes["estimated_intervals"] == 56
    # No state_class: the Energy dashboard must use the external statistics.
    assert "state_class" not in energy.attributes

    assert float(
        hass.states.get(f"{SENSOR}_last_day_energy_export").state
    ) == pytest.approx(0.8)
    assert float(
        hass.states.get(f"{SENSOR}_last_day_peak_power").state
    ) == pytest.approx(6.0)
    assert hass.states.get(f"{SENSOR}_data_available_until").state == (
        "2026-11-30T23:00:00+00:00"
    )


async def test_statistics_import(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """Hourly statistics land on the hour the energy was used, not when fetched."""
    await _setup(hass, config_entry)

    # First setup backfills a year of history.
    start = mock_client.get_readings.call_args.args[1]
    assert start == date(2025, 12, 1)

    rows = await _hourly(hass, IMPORT_STAT)
    assert len(rows) == 72
    assert rows[0]["start"] == datetime(2026, 11, 27, 23, tzinfo=UTC).timestamp()
    assert rows[0]["state"] == pytest.approx(1.0)
    assert rows[-1]["sum"] == pytest.approx(24 + 24 + 25.4)

    export_rows = await _hourly(hass, EXPORT_STAT)
    assert export_rows[-1]["sum"] == pytest.approx(3 * 0.8)


async def test_statistics_reimport_is_idempotent(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """Importing the same data twice must not double the totals."""
    await _setup(hass, config_entry)
    await config_entry.runtime_data.async_refresh()
    await async_wait_recording_done(hass)

    # The second update only re-reads the last week.
    assert mock_client.get_readings.call_args.args[1] == date(2026, 11, 24)
    rows = await _hourly(hass, IMPORT_STAT)
    assert len(rows) == 72
    assert rows[-1]["sum"] == pytest.approx(73.4)


async def test_statistics_corrected_values(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
    readings: dict,
) -> None:
    """When estimates are replaced, re-imported hours continue the running sum."""
    await _setup(hass, config_entry)

    # The API now returns only 30 Nov, with every value 0.1 kWh higher.
    corrected = [
        replace(r, value=r.value + Decimal("0.1"), quality_codes=())
        for r in readings[ReadingType.ENERGY_IMPORT]
        if r.start >= datetime(2026, 11, 29, 23, tzinfo=UTC)
    ]
    mock_client.get_readings.return_value = {
        ReadingType.ENERGY_IMPORT: corrected,
        ReadingType.ENERGY_EXPORT: [],
    }
    await config_entry.runtime_data.async_refresh()
    await async_wait_recording_done(hass)

    rows = await _hourly(hass, IMPORT_STAT)
    assert len(rows) == 72
    end_of_29th = next(
        r
        for r in rows
        if r["start"] == datetime(2026, 11, 29, 22, tzinfo=UTC).timestamp()
    )
    assert end_of_29th["sum"] == pytest.approx(48.0)  # untouched
    assert rows[-1]["sum"] == pytest.approx(48.0 + 25.4 + 96 * 0.1)


async def test_auth_failure_starts_reauth(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """A rejected token puts the entry in error and asks the user for a new one."""
    mock_client.get_usage_point.side_effect = MojElektroAuthError
    await _setup(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


async def test_unload(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """The entry unloads cleanly."""
    await _setup(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_diagnostics_are_redacted(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """Diagnostics never contain the token, IDs, name or address."""
    await _setup(hass, config_entry)
    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)

    text = str(diagnostics)
    for secret in (
        TOKEN,
        USAGE_POINT_ID,
        "383000000000000002",
        "JANE DOE",
        "EXAMPLE STREET",
    ):
        assert secret not in text
    assert diagnostics["data"]["agreed_power"]["blocks"] == [2.8, 4.4, 4.5, 4.5, 4.5]
