"""Tests for the config flow and reauth."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mojelektro_energy.api import (
    MojElektroAccessDeniedError,
    MojElektroAuthError,
    MojElektroConnectionError,
    MojElektroRequestError,
    UsagePoint,
)
from custom_components.mojelektro_energy.const import CONF_USAGE_POINT, DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import TOKEN, USAGE_POINT_ID

CLIENT = "custom_components.mojelektro_energy.config_flow.MojElektroClient"


@pytest.fixture
def flow_client(usage_point: UsagePoint) -> Generator[AsyncMock]:
    """Patch the client the config flow uses."""
    with patch(CLIENT, autospec=True) as client_class:
        client = client_class.return_value
        client.get_usage_point.return_value = usage_point
        yield client


@pytest.fixture(autouse=True)
def mock_setup_entry() -> Generator[AsyncMock]:
    """Don't actually set up the integration when an entry is created."""
    with patch(
        "custom_components.mojelektro_energy.async_setup_entry", return_value=True
    ) as mock:
        yield mock


async def test_user_flow(hass: HomeAssistant, flow_client: AsyncMock) -> None:
    """Valid input creates an entry keyed by the usage point."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_USAGE_POINT: f" {USAGE_POINT_ID} ", CONF_API_TOKEN: TOKEN},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"Moj elektro {USAGE_POINT_ID}"
    assert result["data"] == {CONF_USAGE_POINT: USAGE_POINT_ID, CONF_API_TOKEN: TOKEN}
    assert result["result"].unique_id == USAGE_POINT_ID


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (MojElektroAuthError, "invalid_auth"),
        (MojElektroAccessDeniedError, "access_denied"),
        (MojElektroConnectionError, "cannot_connect"),
        (MojElektroRequestError, "unknown"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant,
    flow_client: AsyncMock,
    error: type[Exception],
    expected: str,
) -> None:
    """API errors show a form error, and the user can retry."""
    flow_client.get_usage_point.side_effect = error
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USAGE_POINT: USAGE_POINT_ID, CONF_API_TOKEN: TOKEN}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}

    flow_client.get_usage_point.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USAGE_POINT: USAGE_POINT_ID, CONF_API_TOKEN: TOKEN}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_invalid_usage_point(
    hass: HomeAssistant, flow_client: AsyncMock
) -> None:
    """A malformed usage point ID is rejected before calling the API."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USAGE_POINT: "123456", CONF_API_TOKEN: TOKEN}
    )
    assert result["errors"] == {CONF_USAGE_POINT: "invalid_usage_point"}
    flow_client.validate_token.assert_not_called()


async def test_user_flow_already_configured(
    hass: HomeAssistant, flow_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    """The same usage point cannot be added twice."""
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USAGE_POINT: USAGE_POINT_ID, CONF_API_TOKEN: TOKEN}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(
    hass: HomeAssistant, flow_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    """Reauth replaces the token and keeps the usage point."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    flow_client.validate_token.side_effect = MojElektroAuthError
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: "still-wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    flow_client.validate_token.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: "new-token"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data == {
        CONF_USAGE_POINT: USAGE_POINT_ID,
        CONF_API_TOKEN: "new-token",
    }
