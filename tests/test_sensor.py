"""Diagnostic firmware sensor."""

from __future__ import annotations

from homeassistant.const import STATE_UNAVAILABLE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import FakeDaemon
from .helpers import FIRMWARE, setup_entry, wait_for


async def test_firmware(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    await setup_entry(hass, daemon)
    await wait_for(hass, lambda: hass.states.get(FIRMWARE) is not None)
    state = hass.states.get(FIRMWARE)
    assert state.state == "05C00G01A61E"
    assert state.attributes["protocol_version"] == "1.1"
    entry = er.async_get(hass).async_get(FIRMWARE)
    assert entry.entity_category is EntityCategory.DIAGNOSTIC


async def test_unavailable_until_known(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    daemon.state["firmware"] = None
    await setup_entry(hass, daemon)
    await wait_for(hass, lambda: hass.states.get(FIRMWARE) is not None)
    assert hass.states.get(FIRMWARE).state == STATE_UNAVAILABLE
    daemon.push(firmware="05C00G01A61E")
    await wait_for(hass, lambda: hass.states.get(FIRMWARE).state == "05C00G01A61E")
