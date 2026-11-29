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
    """Volume steps, input names as rows (input → name), inputs to hide."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        sources: list[str] = self.config_entry.runtime_data.state.get("sources", [])
        options = self.config_entry.options
        errors: dict[str, str] = {}

        if user_input is not None:
            rows = user_input.get(CONF_SOURCE_NAMES) or []
            names, error = _names_from_rows(rows, sources)
            if error:
                errors[CONF_SOURCE_NAMES] = error
            else:
                return self.async_create_entry(
                    data={
                        CONF_VOLUME_REPEAT: user_input[CONF_VOLUME_REPEAT],
                        CONF_SOURCE_NAMES: names,
                        CONF_HIDDEN_SOURCES: user_input.get(CONF_HIDDEN_SOURCES, []),
                    }
                )
            current_rows = rows
            repeat = user_input[CONF_VOLUME_REPEAT]
            hidden = user_input.get(CONF_HIDDEN_SOURCES, [])
        else:
            current_rows = [
                {"source": source, "name": name}
                for source, name in options.get(CONF_SOURCE_NAMES, {}).items()
            ]
            repeat = options.get(
                CONF_VOLUME_REPEAT,
                self.config_entry.data.get(CONF_VOLUME_REPEAT, DEFAULT_VOLUME_REPEAT),
            )
            hidden = options.get(CONF_HIDDEN_SOURCES, [])

        schema = vol.Schema(
            {
                vol.Required(CONF_VOLUME_REPEAT, default=repeat): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=20)
                ),
                vol.Optional(
                    CONF_SOURCE_NAMES, default=current_rows
                ): selector.ObjectSelector(
                    selector.ObjectSelectorConfig(
                        multiple=True,
                        label_field="name",
                        description_field="source",
                        translation_key=CONF_SOURCE_NAMES,
                        fields={
                            "source": selector.ObjectSelectorField(
                                required=True,
                                selector=selector.SelectSelector(
                                    selector.SelectSelectorConfig(
                                        options=sources,
                                        mode=selector.SelectSelectorMode.DROPDOWN,
                                    )
                                ),
                            ),
                            "name": selector.ObjectSelectorField(
                                required=True, selector=selector.TextSelector()
                            ),
                        },
                    )
                ),
                vol.Optional(
                    CONF_HIDDEN_SOURCES, default=hidden
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=sources, multiple=True)
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)


def _names_from_rows(
    rows: list[dict[str, Any]], sources: list[str]
) -> tuple[dict[str, str], str | None]:
    """Rows from the form → {input id: name}, or the error to show."""
    names: dict[str, str] = {}
    for row in rows:
        source = row.get("source", "")
        name = str(row.get("name", "")).strip()
        if not name:
            return {}, "empty_name"
        if source in names:
            return {}, "duplicate_source"
        if name in names.values():
            return {}, "duplicate_name"
        # a name equal to another input's id would make selection ambiguous
        if name in sources and name != source:
            return {}, "name_is_input_id"
        names[source] = name
    return names, None
