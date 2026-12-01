"""Diagnostics: the JSON users download and attach to bug reports.

Everything that identifies a person or a home is redacted, because users
post this file publicly in GitHub issues.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import HomeAssistant

from .const import CONF_USAGE_POINT
from .coordinator import MojElektroConfigEntry

TO_REDACT = {
    CONF_API_TOKEN,
    CONF_USAGE_POINT,
    "identifier",
    "gsrn",
    "name",
    "address",
    "metering_points",
}


def _jsonable(value: Any) -> Any:
    """Convert dataclass output to types the diagnostics JSON encoder accepts."""
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MojElektroConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry_data": async_redact_data(dict(entry.data), TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "data": async_redact_data(_jsonable(asdict(data)), TO_REDACT) if data else None,
    }
