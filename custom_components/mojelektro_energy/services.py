"""Actions that return Moj elektro data for any period.

Sensors show a fixed snapshot (yesterday, this month). These actions answer
questions about other periods, e.g. "when were my highest peaks in October?".
They only return data (SupportsResponse.ONLY) and change nothing, so they can
be called from scripts, from Developer tools → Actions, or by an AI assistant
through Home Assistant's MCP server. Each call reads from the Moj elektro API.

Actions are registered once in async_setup, not per config entry, so they
exist even while an entry is still loading; the handler then picks the entry.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import voluptuous as vol

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, service
from homeassistant.util import dt as dt_util

from .api import (
    MAX_HISTORY_DAYS,
    NUM_TIME_BLOCKS,
    AgreedPower,
    IntervalReading,
    MojElektroError,
    ReadingType,
)
from .const import DOMAIN
from .coordinator import MojElektroCoordinator
from .energy import (
    BlockInterval,
    assign_blocks,
    interval_as_dict,
    kw,
    top_peaks,
)

SERVICE_GET_PEAKS = "get_peaks"
SERVICE_GET_READINGS = "get_readings"

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_START_DATE = "start_date"
ATTR_END_DATE = "end_date"
ATTR_BLOCK = "block"
ATTR_LIMIT = "limit"

# Peaks are small (a few per block), so a whole year fits in one answer.
MAX_PEAKS_DAYS = 366
# Readings are 96 rows per day; a week stays readable for a person or an LLM.
MAX_READINGS_DAYS = 7
DEFAULT_LIMIT = 5
MAX_LIMIT = 50

_BASE_SCHEMA = {
    vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    vol.Optional(ATTR_START_DATE): cv.date,
    vol.Optional(ATTR_END_DATE): cv.date,
}
GET_PEAKS_SCHEMA = vol.Schema(
    {
        **_BASE_SCHEMA,
        vol.Optional(ATTR_BLOCK): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=NUM_TIME_BLOCKS)
        ),
        vol.Optional(ATTR_LIMIT, default=DEFAULT_LIMIT): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=MAX_LIMIT)
        ),
    }
)
GET_READINGS_SCHEMA = vol.Schema(_BASE_SCHEMA)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_PEAKS,
        _async_get_peaks,
        schema=GET_PEAKS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_READINGS,
        _async_get_readings,
        schema=GET_READINGS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )


async def _async_get_peaks(call: ServiceCall) -> ServiceResponse:
    """Return the highest 15-minute import powers per time block."""
    coordinator = _coordinator(call)
    end = call.data.get(ATTR_END_DATE) or _latest_day(coordinator)
    start = call.data.get(ATTR_START_DATE) or end.replace(day=1)
    _validate_range(coordinator, start, end, MAX_PEAKS_DAYS)

    readings = await _async_fetch(coordinator, start, end, [ReadingType.ENERGY_IMPORT])
    imports = readings[ReadingType.ENERGY_IMPORT]
    intervals = _assign(coordinator, imports)
    if (block := call.data.get(ATTR_BLOCK)) is not None:
        intervals = [i for i in intervals if i.block == block]

    peaks = top_peaks(intervals, call.data[ATTR_LIMIT])
    blocks: list[dict[str, Any]] = []
    for number, highest in peaks.items():
        in_block = [i for i in intervals if i.block == number]
        blocks.append(
            {
                "block": number,
                "intervals": len(in_block),
                "overshoot_intervals": sum(1 for i in in_block if i.overshoot_kw > 0),
                "peaks": [interval_as_dict(i, coordinator.time_zone) for i in highest],
            }
        )
    return {**_header(coordinator, start, end, imports), "blocks": blocks}


async def _async_get_readings(call: ServiceCall) -> ServiceResponse:
    """Return every 15-minute interval with its block and agreed power."""
    coordinator = _coordinator(call)
    start = call.data.get(ATTR_START_DATE) or _latest_day(coordinator)
    end = call.data.get(ATTR_END_DATE) or start
    _validate_range(coordinator, start, end, MAX_READINGS_DAYS)

    readings = await _async_fetch(
        coordinator, start, end, [ReadingType.ENERGY_IMPORT, ReadingType.ENERGY_EXPORT]
    )
    imports = readings[ReadingType.ENERGY_IMPORT]
    exports = {r.end: r.average_power_kw for r in readings[ReadingType.ENERGY_EXPORT]}
    return {
        **_header(coordinator, start, end, imports),
        "readings": [
            {
                **interval_as_dict(interval, coordinator.time_zone),
                "export_power_kw": kw(exports.get(interval.reading.end)),
            }
            for interval in _assign(coordinator, imports)
        ],
    }


def _coordinator(call: ServiceCall) -> MojElektroCoordinator:
    """Return the coordinator of the chosen (or the only) usage point.

    HA's helper raises a translated error if the entry does not exist, is
    not loaded, or is missing while several usage points are set up.
    """
    entry = service.async_get_config_entry(
        call.hass, DOMAIN, call.data.get(ATTR_CONFIG_ENTRY_ID)
    )
    coordinator: MojElektroCoordinator = entry.runtime_data
    return coordinator


def _latest_day(coordinator: MojElektroCoordinator) -> date:
    """Return the latest local day with complete data, or yesterday."""
    data = coordinator.data
    if data and data.last_day:
        return data.last_day.day
    return dt_util.now(coordinator.time_zone).date() - timedelta(days=1)


def _validate_range(
    coordinator: MojElektroCoordinator, start: date, end: date, max_days: int
) -> None:
    """Reject ranges the API cannot serve or that would be too large."""
    placeholders = {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "max_days": str(max_days),
    }
    if end < start:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="end_before_start",
            translation_placeholders=placeholders,
        )
    if (end - start).days + 1 > max_days:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="range_too_long",
            translation_placeholders=placeholders,
        )
    today = dt_util.now(coordinator.time_zone).date()
    oldest = today - timedelta(days=MAX_HISTORY_DAYS - 1)
    if start < oldest:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="too_old",
            translation_placeholders={**placeholders, "oldest": oldest.isoformat()},
        )


async def _async_fetch(
    coordinator: MojElektroCoordinator,
    start: date,
    end: date,
    reading_types: list[ReadingType],
) -> dict[ReadingType, list[IntervalReading]]:
    """Read the local days start..end (inclusive) from the API.

    The API selects readings by their timestamp, which is the END of the
    interval, so the 23:45 interval of the day before can come along. Keep
    only intervals that start on one of the requested days.
    """
    try:
        readings = await coordinator.client.get_readings(
            coordinator.usage_point_id, start, end + timedelta(days=1), reading_types
        )
    except MojElektroError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="api_error",
            translation_placeholders={"error": str(err)},
        ) from err
    tz = coordinator.time_zone
    return {
        reading_type: [
            r
            for r in readings.get(reading_type, [])
            if start <= r.start.astimezone(tz).date() <= end
        ]
        for reading_type in reading_types
    }


def _assign(
    coordinator: MojElektroCoordinator, readings: list[IntervalReading]
) -> list[BlockInterval]:
    """Tag readings with their time block and the agreed power of their day."""
    metering_point = coordinator.data.metering_point if coordinator.data else None
    agreed_power_for: Callable[[date], AgreedPower | None] = (
        metering_point.agreed_power_for if metering_point else lambda _day: None
    )
    return assign_blocks(readings, agreed_power_for, coordinator.time_zone)


def _header(
    coordinator: MojElektroCoordinator,
    start: date,
    end: date,
    imports: list[IntervalReading],
) -> dict[str, Any]:
    """Fields every response starts with, so the reader knows what it covers."""
    return {
        "usage_point": coordinator.usage_point_id,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        # The API may not have the last days yet; this says where data stops.
        "data_until": (
            imports[-1].end.astimezone(coordinator.time_zone).isoformat()
            if imports
            else None
        ),
    }
