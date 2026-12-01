"""Config flow: the UI dialog that creates a config entry.

The flow asks for the usage point ID and API token, checks them against the
API, and stores them in a config entry. Reauth runs when the token stops
working (the coordinator raises ConfigEntryAuthFailed).
"""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_TOKEN
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    MojElektroAccessDeniedError,
    MojElektroAuthError,
    MojElektroClient,
    MojElektroConnectionError,
    MojElektroError,
)
from .const import CONF_USAGE_POINT, DOMAIN, LOGGER

# EIMM looks like "3-123456": distribution company digit, dash, number.
USAGE_POINT_PATTERN = re.compile(r"\d+-\d+")

TOKEN_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USAGE_POINT): str,
        vol.Required(CONF_API_TOKEN): TOKEN_SELECTOR,
    }
)
STEP_REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_API_TOKEN): TOKEN_SELECTOR})


class MojElektroConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Moj elektro."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the usage point and token."""
        errors: dict[str, str] = {}
        if user_input is not None:
            usage_point = user_input[CONF_USAGE_POINT].strip()
            token = user_input[CONF_API_TOKEN].strip()
            if not USAGE_POINT_PATTERN.fullmatch(usage_point):
                errors[CONF_USAGE_POINT] = "invalid_usage_point"
            else:
                # One entry per usage point: adding the same one twice aborts.
                await self.async_set_unique_id(usage_point)
                self._abort_if_unique_id_configured()
                errors = await self._async_validate(token, usage_point)
                if not errors:
                    return self.async_create_entry(
                        title=f"Moj elektro {usage_point}",
                        data={CONF_USAGE_POINT: usage_point, CONF_API_TOKEN: token},
                    )

        return self.async_show_form(
            step_id="user",
            # Keep what the user typed when the form is shown again with errors.
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_SCHEMA, user_input
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauth when the stored token is rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new token and update the existing entry."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_API_TOKEN].strip()
            errors = await self._async_validate(token, entry.data[CONF_USAGE_POINT])
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_TOKEN: token}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_SCHEMA,
            description_placeholders={CONF_USAGE_POINT: entry.data[CONF_USAGE_POINT]},
            errors=errors,
        )

    async def _async_validate(self, token: str, usage_point: str) -> dict[str, str]:
        """Check the token and access to the usage point; return form errors."""
        client = MojElektroClient(async_get_clientsession(self.hass), token)
        try:
            # Two calls so the user gets a precise error: a bad token gives
            # 401 on any endpoint, a good token for someone else's usage
            # point gives 403 only on the usage point.
            await client.validate_token()
            await client.get_usage_point(usage_point)
        except MojElektroAuthError:
            return {"base": "invalid_auth"}
        except MojElektroAccessDeniedError:
            return {"base": "access_denied"}
        except MojElektroConnectionError:
            return {"base": "cannot_connect"}
        except MojElektroError:
            LOGGER.exception("Unexpected response from Moj elektro")
            return {"base": "unknown"}
        return {}
