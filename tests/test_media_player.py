"""Media player: live state, commands, optimistic state, reconnect."""

from __future__ import annotations

from homeassistant.components.media_player import (
    ATTR_INPUT_SOURCE,
    ATTR_INPUT_SOURCE_LIST,
    ATTR_MEDIA_VOLUME_MUTED,
)
from homeassistant.components.media_player import (
    DOMAIN as MP,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from custom_components.cxa_link.const import DOMAIN

from .conftest import SOURCES, FakeDaemon
from .helpers import ENTITY, setup_entry, wait_for


async def test_state_follows_events(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    await setup_entry(hass, daemon)
    state = hass.states.get(ENTITY)
    assert state.state == STATE_OFF
    assert state.attributes[ATTR_INPUT_SOURCE_LIST] == SOURCES

    daemon.push(power="on", source="d2", mute="on")
    await wait_for(hass, lambda: hass.states.get(ENTITY).state == STATE_ON)
    state = hass.states.get(ENTITY)
    assert state.attributes[ATTR_INPUT_SOURCE] == "d2"
    assert state.attributes[ATTR_MEDIA_VOLUME_MUTED] is True


async def test_device_info(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    entry = await setup_entry(hass, daemon)
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.manufacturer == "Cambridge Audio"
    assert device.model == "CXA61"
    assert device.sw_version == "9.9.9"
    assert (DOMAIN, f"{DOMAIN}_{daemon.host}_{daemon.port}") in device.identifiers


async def test_commands(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    await setup_entry(hass, daemon, volume_repeat=3)
    calls = [
        ("turn_on", {}),
        ("volume_mute", {ATTR_MEDIA_VOLUME_MUTED: True}),
        ("volume_up", {}),
        ("select_source", {ATTR_INPUT_SOURCE: "bluetooth"}),
    ]
    for service, data in calls:
        await hass.services.async_call(
            MP, service, {ATTR_ENTITY_ID: ENTITY, **data}, blocking=True
        )
    assert daemon.commands == [
        {"cmd": "on"},
        {"cmd": "muteon"},
        {"cmd": "volup", "repeat": "3"},
        {"cmd": "sourceset", "data": "bluetooth"},
    ]


async def test_optimistic_until_confirmed(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    await setup_entry(hass, daemon)
    await hass.services.async_call(
        MP, "turn_on", {ATTR_ENTITY_ID: ENTITY}, blocking=True
    )
    # shown as on right away, before the amp has confirmed it
    assert hass.states.get(ENTITY).state == STATE_ON
    daemon.push(power="on")
    await wait_for(hass, lambda: hass.states.get(ENTITY).state == STATE_ON)


async def test_failed_command_drops_optimistic_state(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    daemon.state["power"] = "on"  # attributes are only shown while on
    await setup_entry(hass, daemon)
    daemon.reply = "Error: serial timeout"
    await hass.services.async_call(
        MP,
        "volume_mute",
        {ATTR_ENTITY_ID: ENTITY, ATTR_MEDIA_VOLUME_MUTED: True},
        blocking=True,
    )
    assert hass.states.get(ENTITY).attributes[ATTR_MEDIA_VOLUME_MUTED] is False


async def test_reconnects_after_stream_drop(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    await setup_entry(hass, daemon)
    daemon.state["power"] = "on"
    daemon.drop_streams()
    # the stream reconnects and its first event is the current state
    await wait_for(
        hass, lambda: hass.states.get(ENTITY).state == STATE_ON, attempts=300
    )


async def test_unavailable_when_daemon_gone(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    await setup_entry(hass, daemon)
    # daemon stops: its streams end, then nothing listens on the port
    daemon.drop_streams()
    await daemon.server.close()
    await wait_for(hass, lambda: hass.states.get(ENTITY).state == STATE_UNAVAILABLE)
