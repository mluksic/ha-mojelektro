"""Serve the dashboard card that ships with this integration.

A custom card is a JavaScript web component. Usually it lives in its own
repository and users install it separately. Here the integration serves the
file itself and asks the frontend to load it on every page, so installing the
integration is enough: the card appears in the dashboard's "Add card" list.
"""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from ..const import DOMAIN

CARD_FILE = "mojelektro-time-block-card.js"
URL_BASE = f"/{DOMAIN}"


async def async_register_card(hass: HomeAssistant) -> None:
    """Serve the card's JavaScript and load it in the frontend."""
    # Without the web server or frontend (e.g. in tests or a headless setup)
    # there is nothing to serve the card to.
    if hass.http is None or "frontend" not in hass.config.components:
        return

    path = Path(__file__).parent / CARD_FILE
    await hass.http.async_register_static_paths(
        [StaticPathConfig(f"{URL_BASE}/{CARD_FILE}", str(path), cache_headers=True)]
    )
    # Browsers cache the file, so make the URL change whenever the file does:
    # the version for releases, plus the file's modification time so edits
    # during development show up after a restart too. stat() touches the
    # disk, so it runs in the executor, not in the event loop.
    version = (await async_get_integration(hass, DOMAIN)).version
    mtime = int((await hass.async_add_executor_job(path.stat)).st_mtime)
    add_extra_js_url(hass, f"{URL_BASE}/{CARD_FILE}?v={version}-{mtime}")
