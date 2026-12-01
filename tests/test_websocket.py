"""Tests for the websocket command the dashboard card uses."""

from __future__ import annotations

from unittest.mock import AsyncMock

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from homeassistant.components.recorder import Recorder
from homeassistant.core import HomeAssistant


async def test_schedule_week(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """A week across the schedule change on 1 Jan 2027."""
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "mojelektro_energy/schedule", "start_date": "2026-12-28", "days": 7}
    )
    msg = await client.receive_json()
    assert msg["success"]
    days = msg["result"]["days"]

    assert [d["date"] for d in days] == [
        "2026-12-28",
        "2026-12-29",
        "2026-12-30",
        "2026-12-31",
        "2027-01-01",
        "2027-01-02",
        "2027-01-03",
    ]
    # Monday 28 Dec 2026: old schedule, block 1 from 07:00.
    assert days[0]["season"] == "high"
    assert days[0]["day_type"] == "workday"
    assert {"start": "07:00", "end": "14:00", "block": 1} in days[0]["periods"]
    # New Year's Day 2027 is work-free: new schedule, no block 1 or 2.
    assert days[4]["day_type"] == "work_free"
    assert {p["block"] for p in days[4]["periods"]} == {3, 4}


async def test_schedule_rejects_too_many_days(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
) -> None:
    """The range is limited so the card can't ask for years at once."""
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "mojelektro_energy/schedule", "start_date": "2026-12-28", "days": 400}
    )
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "invalid_format"
