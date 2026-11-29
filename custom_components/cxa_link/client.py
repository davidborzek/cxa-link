"""Connection to one cxa-link daemon, shared by the entry's entities."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_TOKEN, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo

from .const import (
    DEFAULT_PORT,
    DOMAIN,
    MODEL_NAMES,
    RECONNECT_DELAYS,
    STREAM_READ_TIMEOUT,
    TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


def auth_headers(token: str | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} if token else {}


class CxaLinkClient:
    """Keeps GET /events open and fans each state out to the listeners.

    The daemon sends the whole state with every event (power, mute,
    source, sources, model, version, protocol, firmware), so listeners
    only ever read `state`.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.host: str = entry.data[CONF_HOST]
        self.port: int = entry.data.get(CONF_PORT, DEFAULT_PORT)
        self.session = async_get_clientsession(hass)
        self.unique_id = f"{DOMAIN}_{self.host}_{self.port}"
        self.state: dict[str, Any] = {}
        self.available = False
        self._listeners: list[Callable[[], None]] = []

    @property
    def _headers(self) -> dict[str, str]:
        # read on every request: a reauth updates the entry in place
        return auth_headers(self.entry.data.get(CONF_API_TOKEN))

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.unique_id)},
            name=f"CXA {self.host}",
            manufacturer="Cambridge Audio",
            configuration_url=f"{self.base_url}/state",
        )

    def start(self) -> None:
        self.entry.async_create_background_task(
            self.hass, self._listen(), f"{DOMAIN} events {self.host}"
        )

    @callback
    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    async def _listen(self) -> None:
        """Keep GET /events open; reconnect with backoff on any failure."""
        attempt = 0
        while True:
            try:
                await self._consume_stream()
                _LOGGER.debug("cxa-link event stream closed by daemon")
            except asyncio.CancelledError:
                raise
            except aiohttp.ClientResponseError as err:
                if err.status == 401:
                    _LOGGER.warning("cxa-link %s rejected the API token", self.host)
                    # asks the user for the new token; retries keep running so
                    # the entity recovers once the token is entered
                    self.entry.async_start_reauth(self.hass)
                else:
                    _LOGGER.debug("cxa-link event stream failed: %s", err)
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.debug("cxa-link event stream failed: %s", err)
            if self.available:
                attempt = 0  # was connected: restart the backoff
                _LOGGER.warning("cxa-link %s unreachable, reconnecting", self.host)
                self.available = False
                self.notify()
            await asyncio.sleep(
                RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
            )
            attempt += 1

    async def _consume_stream(self) -> None:
        timeout = aiohttp.ClientTimeout(
            total=None, connect=TIMEOUT, sock_read=STREAM_READ_TIMEOUT
        )
        async with self.session.get(
            f"{self.base_url}/events", timeout=timeout, headers=self._headers
        ) as resp:
            resp.raise_for_status()
            async for raw in resp.content:
                line = raw.decode(errors="replace").strip()
                if not line.startswith("data:"):
                    continue  # blank separators and ": ping" keepalives
                try:
                    state = json.loads(line[5:])
                except ValueError:
                    _LOGGER.warning("cxa-link sent invalid event: %s", line)
                    continue
                self._update_device(state)
                self.state = state
                if not self.available:
                    _LOGGER.info("cxa-link %s connected", self.host)
                self.available = True
                self.notify()

    @callback
    def _update_device(self, state: dict[str, Any]) -> None:
        """Model and daemon version as reported by the daemon."""
        model = MODEL_NAMES.get(state.get("model", ""), state.get("model"))
        version = state.get("version")
        if (model, version) == (
            MODEL_NAMES.get(self.state.get("model", ""), self.state.get("model")),
            self.state.get("version"),
        ):
            return
        registry = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(registry, self.entry.entry_id):
            registry.async_update_device(device.id, model=model, sw_version=version)

    async def command(self, cmd: str, **params: str) -> str:
        """Run an action; returns the daemon's reply ("OK ..." or the error)."""
        query = "&".join(f"{k}={v}" for k, v in (("cmd", cmd), *params.items()) if v)
        try:
            resp = await self.session.get(
                f"{self.base_url}/?{query}", timeout=TIMEOUT, headers=self._headers
            )
            return await resp.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            return str(err)
