"""Shared test fixtures."""

from __future__ import annotations

from collections.abc import Generator
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mojelektro_energy.api import (
    MeteringPoint,
    UsagePoint,
    _parse_metering_point,
    _parse_readings,
    _parse_usage_point,
)
from custom_components.mojelektro_energy.const import CONF_USAGE_POINT, DOMAIN
from homeassistant.components.recorder import Recorder
from homeassistant.const import CONF_API_TOKEN

FIXTURES = Path(__file__).parent / "fixtures"
USAGE_POINT_ID = "9-123456"
TOKEN = "test-token"


def load_json(name: str) -> Any:
    """Load a JSON fixture (anonymized copies of real API responses)."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: Recorder, enable_custom_integrations: None
) -> None:
    """Let HA load integrations from custom_components/, with a test recorder.

    The integration depends on the recorder (it writes statistics), and the
    test recorder must be created before the hass fixture, hence the order
    of the arguments.
    """


@pytest.fixture
def usage_point() -> UsagePoint:
    """Parsed usage point fixture."""
    return _parse_usage_point(load_json("usage_point.json"))


@pytest.fixture
def metering_point() -> MeteringPoint:
    """Parsed metering point fixture."""
    return _parse_metering_point(load_json("metering_point.json"))


@pytest.fixture
def readings() -> dict:
    """Parsed readings for 28-30 Nov 2026 (synthetic values, real timestamps)."""
    return _parse_readings(load_json("meter_readings.json"))


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A config entry as the config flow would create it."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Moj elektro {USAGE_POINT_ID}",
        unique_id=USAGE_POINT_ID,
        data={CONF_USAGE_POINT: USAGE_POINT_ID, CONF_API_TOKEN: TOKEN},
    )


@pytest.fixture
def mock_client(
    usage_point: UsagePoint, metering_point: MeteringPoint, readings: dict
) -> Generator[AsyncMock]:
    """Patch the API client so integration tests never hit the network."""
    with patch(
        "custom_components.mojelektro_energy.MojElektroClient", autospec=True
    ) as client_class:
        client = client_class.return_value
        client.get_usage_point.return_value = usage_point
        client.get_metering_point.return_value = metering_point
        client.get_readings.return_value = readings
        yield client
