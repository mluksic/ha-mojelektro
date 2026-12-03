"""The Moj elektro Energy integration.

Home Assistant calls async_setup once when the integration loads, then
async_setup_entry once per config entry (one entry per usage point) when HA
starts or when the user finishes the config flow.
"""

from __future__ import annotations

from homeassistant.const import CONF_API_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import MojElektroClient
from .card import async_register_card
from .const import DOMAIN
from .coordinator import MojElektroConfigEntry, MojElektroCoordinator
from .services import async_setup_services
from .websocket import async_register_commands

PLATFORMS: list[Platform] = [Platform.SENSOR]

# Set up through the UI only; tells HA (and hassfest) there is no YAML config.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up things shared by all entries, once per HA start.

    async_setup_entry runs once per usage point, so the actions and the
    dashboard card are registered here instead.
    """
    async_setup_services(hass)
    async_register_commands(hass)
    await async_register_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MojElektroConfigEntry) -> bool:
    """Set up Moj elektro from a config entry."""
    # Reuse HA's shared aiohttp session instead of opening our own.
    client = MojElektroClient(async_get_clientsession(hass), entry.data[CONF_API_TOKEN])
    coordinator = MojElektroCoordinator(hass, entry, client)

    # Raises ConfigEntryNotReady (HA retries later) or ConfigEntryAuthFailed
    # (HA starts reauth) if the first fetch fails.
    await coordinator.async_config_entry_first_refresh()

    # runtime_data lives as long as the loaded entry; platforms read it from here.
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MojElektroConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
