"""Shared helpers: set up an entry against the fake daemon."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from homeassistant.const import CONF_API_TOKEN, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.cxa_link.const import CONF_VOLUME_REPEAT, DOMAIN

from .conftest import FakeDaemon

ENTITY = "media_player.cxa_127_0_0_1"
FIRMWARE = "sensor.cxa_127_0_0_1_amplifier_firmware"


async def setup_entry(
    hass: HomeAssistant,
    daemon: FakeDaemon,
    volume_repeat: int = 1,
    token: str | None = None,
    wait_available: bool = True,
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"{daemon.host}:{daemon.port}",
        title=f"CXA {daemon.host}",
        data={
            CONF_HOST: daemon.host,
            CONF_PORT: daemon.port,
            CONF_VOLUME_REPEAT: volume_repeat,
            **({CONF_API_TOKEN: token} if token else {}),
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    if not wait_available:
        return entry
    await wait_for(
        hass,
        lambda: (
            hass.states.get(ENTITY) is not None
            and hass.states.get(ENTITY).state != "unavailable"
        ),
    )
    return entry


async def wait_for(
    hass: HomeAssistant, condition: Callable[[], bool], attempts: int = 100
) -> None:
    """Let the event stream deliver; the SSE task runs on real sockets."""
    for _ in range(attempts):
        await hass.async_block_till_done()
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met")
