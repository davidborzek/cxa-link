"""Config flow for cxa-link (Cambridge Audio CXA)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_HIDDEN_SOURCES,
    CONF_SOURCE_NAMES,
    CONF_VOLUME_REPEAT,
    DEFAULT_PORT,
    DEFAULT_VOLUME_REPEAT,
    DOMAIN,
    TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

STEP_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
        vol.Optional("volume_repeat", default=DEFAULT_VOLUME_REPEAT): int,
    }
)


async def _probe(hass: HomeAssistant, host: str, port: int) -> dict[str, Any] | None:
    """Fetch /state to validate the connection; returns it or None."""
    session = async_get_clientsession(hass)
    try:
        async with asyncio.timeout(TIMEOUT):
            resp = await session.get(f"http://{host}:{port}/state")
            if resp.status != 200:
                return None
            return await resp.json(content_type=None)
    except Exception:  # noqa: BLE001 - any failure means unreachable
        return None


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the cxa-link config flow."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            host = user_input[CONF_HOST]
            port = user_input[CONF_PORT]
            state = await _probe(self.hass, host, port)
            if state is None:
                return self.async_show_form(
                    step_id="user",
                    data_schema=STEP_SCHEMA,
                    errors={"base": "cannot_connect"},
                )
            await self.async_set_unique_id(f"{host}:{port}")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=f"CXA {host}",
                data=user_input,
            )
        return self.async_show_form(step_id="user", data_schema=STEP_SCHEMA)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> OptionsFlow:
        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlow):
    """Volume steps, a display name per input, inputs to hide."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        sources: list[str] = self.config_entry.runtime_data.state.get("sources", [])
        if user_input is not None:
            names = {
                source: name.strip()
                for source in sources
                if (name := user_input.get(f"name_{source}", "")).strip()
            }
            return self.async_create_entry(
                data={
                    CONF_VOLUME_REPEAT: user_input[CONF_VOLUME_REPEAT],
                    CONF_SOURCE_NAMES: names,
                    CONF_HIDDEN_SOURCES: user_input.get(CONF_HIDDEN_SOURCES, []),
                }
            )

        options = self.config_entry.options
        names = options.get(CONF_SOURCE_NAMES, {})
        schema: dict[Any, Any] = {
            vol.Required(
                CONF_VOLUME_REPEAT,
                default=options.get(
                    CONF_VOLUME_REPEAT,
                    self.config_entry.data.get(
                        CONF_VOLUME_REPEAT, DEFAULT_VOLUME_REPEAT
                    ),
                ),
            ): vol.All(int, vol.Range(min=1, max=20)),
        }
        for source in sources:
            schema[
                vol.Optional(
                    f"name_{source}",
                    description={"suggested_value": names.get(source, "")},
                )
            ] = str
        schema[
            vol.Optional(
                CONF_HIDDEN_SOURCES,
                default=options.get(CONF_HIDDEN_SOURCES, []),
            )
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(options=sources, multiple=True)
        )
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema))
