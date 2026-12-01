"""Websocket commands for the dashboard card.

The frontend talks to Home Assistant over one websocket. Integrations can add
their own commands to it; the card calls them with hass.callWS(). This way
the card never needs its own copy of the tariff rules.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import API_TIME_ZONE, DOMAIN
from .tariff import day_periods, day_type, periods_as_dicts, season

MAX_DAYS = 31


def async_register_commands(hass: HomeAssistant) -> None:
    """Register this integration's websocket commands."""
    websocket_api.async_register_command(hass, ws_schedule)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/schedule",
        vol.Required("start_date"): cv.date,
        vol.Optional("days", default=1): vol.All(int, vol.Range(min=1, max=MAX_DAYS)),
    }
)
@websocket_api.async_response
async def ws_schedule(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the time blocks for a range of days.

    Request:  {"type": "mojelektro_energy/schedule", "start_date": "2027-01-04", "days": 7}
    Response: {"days": [{"date": "2027-01-04", "season": "high",
                         "day_type": "workday", "periods": [...]}, ...]}
    """
    tz = await dt_util.async_get_time_zone(API_TIME_ZONE)
    assert tz is not None
    days = [msg["start_date"] + timedelta(days=i) for i in range(msg["days"])]
    connection.send_result(
        msg["id"],
        {
            "days": [
                {
                    "date": day.isoformat(),
                    "season": season(day),
                    "day_type": day_type(day),
                    "periods": periods_as_dicts(day_periods(day, tz)),
                }
                for day in days
            ]
        },
    )
