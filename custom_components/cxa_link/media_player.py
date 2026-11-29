"""Media player platform for cxa-link."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .client import CxaLinkClient
from .const import (
    ATTR_SOURCE_ID,
    CONF_HIDDEN_SOURCES,
    CONF_SOURCE_NAMES,
    CONF_VOLUME_REPEAT,
    DEFAULT_VOLUME_REPEAT,
    OPTIMISTIC_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([CxaAmp(entry.runtime_data)])


class CxaAmp(MediaPlayerEntity):
    """One CXA amplifier, pushed live by a cxa-link daemon (SSE)."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _attr_available = False
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.SELECT_SOURCE
    )

    def __init__(self, client: CxaLinkClient) -> None:
        self._client = client
        self._attr_unique_id = client.unique_id
        self._attr_device_info = client.device_info
        self._optimistic: dict[str, str] = {}
        self._optimistic_reset: CALLBACK_TYPE | None = None

    @property
    def _state(self) -> dict[str, Any]:
        return self._client.state

    @property
    def available(self) -> bool:
        return self._client.available

    @property
    def _volume_repeat(self) -> int:
        entry = self._client.entry
        return entry.options.get(
            CONF_VOLUME_REPEAT,
            entry.data.get(CONF_VOLUME_REPEAT, DEFAULT_VOLUME_REPEAT),
        )

    # --- push stream (shared client) ---

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._client.add_listener(self._on_update))

    async def async_will_remove_from_hass(self) -> None:
        if self._optimistic_reset is not None:
            self._optimistic_reset()
            self._optimistic_reset = None

    @callback
    def _on_update(self) -> None:
        self._drop_confirmed()
        self.async_write_ha_state()

    # --- commands ---

    async def _cmd(
        self, cmd: str, expect: dict[str, str] | None = None, **params: str
    ) -> None:
        """Send an action; `expect` is shown optimistically until the amp
        confirms it via /events (power-on takes ~3 s) or OPTIMISTIC_TIMEOUT."""
        if expect:
            self._expect(expect)
        body = await self._client.command(cmd, **params)
        if not body.startswith("OK"):
            _LOGGER.warning("cxa-link %s failed: %s", cmd, body)
            self._drop_expected(expect or {})

    # --- optimistic state ---

    def _expect(self, values: dict[str, str]) -> None:
        self._optimistic.update(values)
        if self._optimistic_reset is not None:
            self._optimistic_reset()
        self._optimistic_reset = async_call_later(
            self.hass, OPTIMISTIC_TIMEOUT, self._optimistic_expired
        )
        self.async_write_ha_state()

    def _drop_expected(self, values: dict[str, str]) -> None:
        for field in values:
            self._optimistic.pop(field, None)
        self.async_write_ha_state()

    def _drop_confirmed(self) -> None:
        for field, value in list(self._optimistic.items()):
            if self._state.get(field) == value:
                del self._optimistic[field]

    @callback
    def _optimistic_expired(self, _now: Any) -> None:
        self._optimistic_reset = None
        if self._optimistic:
            _LOGGER.debug("cxa-link unconfirmed: %s", self._optimistic)
            self._optimistic.clear()
            self.async_write_ha_state()

    def _value(self, field: str) -> Any:
        return self._optimistic.get(field, self._state.get(field))

    # --- MediaPlayerEntity ---

    @property
    def state(self) -> MediaPlayerState | None:
        if self._value("power") == "on":
            return MediaPlayerState.ON
        if self._value("power") == "off":
            return MediaPlayerState.OFF
        return None

    @property
    def is_volume_muted(self) -> bool | None:
        return {"on": True, "off": False}.get(self._value("mute"))

    # --- input names (options) ---

    @property
    def _names(self) -> dict[str, str]:
        return self._client.entry.options.get(CONF_SOURCE_NAMES, {})

    def _display(self, source: str) -> str:
        return self._names.get(source, source)

    def _source_id(self, display: str) -> str:
        """A name from the list or a raw id (automations written before)."""
        for source, name in self._names.items():
            if name == display:
                return source
        return display

    @property
    def source(self) -> str | None:
        source = self._value("source")
        return self._display(source) if source else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        source = self._value("source")
        return {ATTR_SOURCE_ID: source} if source else None

    @property
    def source_list(self) -> list[str] | None:
        hidden = set(self._client.entry.options.get(CONF_HIDDEN_SOURCES, []))
        sources = [s for s in self._state.get("sources", []) if s not in hidden]
        return [self._display(s) for s in sources] or None

    async def async_turn_on(self) -> None:
        await self._cmd("on", expect={"power": "on"})

    async def async_turn_off(self) -> None:
        await self._cmd("off", expect={"power": "off"})

    async def async_mute_volume(self, mute: bool) -> None:
        value = "on" if mute else "off"
        await self._cmd(f"mute{value}", expect={"mute": value})

    async def async_volume_up(self) -> None:
        await self._cmd("volup", repeat=str(self._volume_repeat))

    async def async_volume_down(self) -> None:
        await self._cmd("voldown", repeat=str(self._volume_repeat))

    async def async_select_source(self, source: str) -> None:
        # selecting an input wakes the amp from standby by itself
        source_id = self._source_id(source)
        await self._cmd(
            "sourceset", expect={"power": "on", "source": source_id}, data=source_id
        )
