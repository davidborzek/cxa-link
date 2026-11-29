"""Media player platform for cxa-link."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import aiohttp
from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .const import (
    CONF_VOLUME_REPEAT,
    DEFAULT_VOLUME_REPEAT,
    DOMAIN,
    OPTIMISTIC_TIMEOUT,
    RECONNECT_DELAYS,
    STREAM_READ_TIMEOUT,
    TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([CxaAmp(hass, entry)])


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

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self._session = async_get_clientsession(hass)
        self._entry = entry
        self._host = entry.data[CONF_HOST]
        self._port = entry.data.get(CONF_PORT, 9696)
        self._attr_unique_id = f"{DOMAIN}_{self._host}_{self._port}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, self._attr_unique_id)},
            "name": f"CXA {self._host}",
            "manufacturer": "Cambridge Audio",
        }
        self._state: dict[str, Any] = {}
        self._optimistic: dict[str, str] = {}
        self._optimistic_reset: CALLBACK_TYPE | None = None

    @property
    def _base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    @property
    def _volume_repeat(self) -> int:
        return self._entry.options.get(
            CONF_VOLUME_REPEAT,
            self._entry.data.get(CONF_VOLUME_REPEAT, DEFAULT_VOLUME_REPEAT),
        )

    # --- push stream ---

    async def async_added_to_hass(self) -> None:
        self._entry.async_create_background_task(
            self.hass, self._listen(), f"{DOMAIN} events {self._host}"
        )

    async def async_will_remove_from_hass(self) -> None:
        if self._optimistic_reset is not None:
            self._optimistic_reset()
            self._optimistic_reset = None

    async def _listen(self) -> None:
        """Keep GET /events open; reconnect with backoff on any failure."""
        attempt = 0
        while True:
            try:
                await self._consume_stream()
                _LOGGER.debug("cxa-link event stream closed by daemon")
            except asyncio.CancelledError:
                raise
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.debug("cxa-link event stream failed: %s", err)
            if self._attr_available:
                attempt = 0  # was connected: restart the backoff
                _LOGGER.warning("cxa-link %s unreachable, reconnecting", self._host)
                self._attr_available = False
                self.async_write_ha_state()
            await asyncio.sleep(
                RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
            )
            attempt += 1

    async def _consume_stream(self) -> None:
        timeout = aiohttp.ClientTimeout(
            total=None, connect=TIMEOUT, sock_read=STREAM_READ_TIMEOUT
        )
        async with self._session.get(
            f"{self._base_url}/events", timeout=timeout
        ) as resp:
            resp.raise_for_status()
            async for raw in resp.content:
                line = raw.decode(errors="replace").strip()
                if not line.startswith("data:"):
                    continue  # blank separators and ": ping" keepalives
                try:
                    self._state = json.loads(line[5:])
                except ValueError:
                    _LOGGER.warning("cxa-link sent invalid event: %s", line)
                    continue
                self._drop_confirmed()
                if not self._attr_available:
                    _LOGGER.info("cxa-link %s connected", self._host)
                self._attr_available = True
                self.async_write_ha_state()

    # --- commands ---

    async def _cmd(
        self, cmd: str, expect: dict[str, str] | None = None, **params: str
    ) -> None:
        """Send an action; `expect` is shown optimistically until the amp
        confirms it via /events (power-on takes ~3 s) or OPTIMISTIC_TIMEOUT."""
        if expect:
            self._expect(expect)
        query = "&".join(f"{k}={v}" for k, v in (("cmd", cmd), *params.items()) if v)
        try:
            resp = await self._session.get(
                f"{self._base_url}/?{query}", timeout=TIMEOUT
            )
            body = await resp.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            body = str(err)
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

    @property
    def source(self) -> str | None:
        return self._value("source") or None

    @property
    def source_list(self) -> list[str] | None:
        return self._state.get("sources") or None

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
        await self._cmd(
            "sourceset", expect={"power": "on", "source": source}, data=source
        )
