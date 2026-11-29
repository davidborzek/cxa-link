"""Options: volume steps, input names and hidden inputs."""

from __future__ import annotations

from homeassistant.components.media_player import (
    ATTR_INPUT_SOURCE,
    ATTR_INPUT_SOURCE_LIST,
)
from homeassistant.components.media_player import (
    DOMAIN as MP,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.cxa_link.const import (
    CONF_HIDDEN_SOURCES,
    CONF_SOURCE_NAMES,
    CONF_VOLUME_REPEAT,
)

from .conftest import FakeDaemon
from .helpers import ENTITY, setup_entry, wait_for


async def _configure(hass: HomeAssistant, entry_id: str, **answers):
    result = await hass.config_entries.options.async_init(entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    return await hass.config_entries.options.async_configure(result["flow_id"], answers)


async def test_options_form_lists_the_inputs(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    entry = await setup_entry(hass, daemon)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    fields = {str(key) for key in result["data_schema"].schema}
    assert {CONF_VOLUME_REPEAT, CONF_HIDDEN_SOURCES, "name_a1", "name_usb"} <= fields


async def test_names_and_hidden_inputs(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    daemon.state.update(power="on", source="d2")
    entry = await setup_entry(hass, daemon)
    result = await _configure(
        hass,
        entry.entry_id,
        volume_repeat=2,
        name_a1="Turntable",
        name_d2="TV",
        hidden_sources=["a3", "a4", "usb"],
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SOURCE_NAMES] == {"a1": "Turntable", "d2": "TV"}
    assert entry.options[CONF_HIDDEN_SOURCES] == ["a3", "a4", "usb"]
    await hass.async_block_till_done()

    state = hass.states.get(ENTITY)
    assert state.attributes[ATTR_INPUT_SOURCE] == "TV"
    sources = state.attributes[ATTR_INPUT_SOURCE_LIST]
    assert sources[:2] == ["Turntable", "a2"]
    assert "TV" in sources
    assert not {"a3", "a4", "usb"} & set(sources)


async def test_select_by_name_or_raw_id(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    entry = await setup_entry(hass, daemon)
    await _configure(hass, entry.entry_id, volume_repeat=1, name_d2="TV")
    await hass.async_block_till_done()
    for source in ("TV", "d2"):
        await hass.services.async_call(
            MP,
            "select_source",
            {ATTR_ENTITY_ID: ENTITY, ATTR_INPUT_SOURCE: source},
            blocking=True,
        )
    assert [c["data"] for c in daemon.commands] == ["d2", "d2"]


async def test_hidden_current_input_still_shown(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    daemon.state.update(power="on", source="usb")
    entry = await setup_entry(hass, daemon)
    await _configure(hass, entry.entry_id, volume_repeat=1, hidden_sources=["usb"])
    await wait_for(hass, lambda: hass.states.get(ENTITY) is not None)
    # the amp may still be on a hidden input (front panel): show it as is
    assert hass.states.get(ENTITY).attributes[ATTR_INPUT_SOURCE] == "usb"


async def test_volume_repeat_option(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    entry = await setup_entry(hass, daemon)
    await _configure(hass, entry.entry_id, volume_repeat=4)
    await hass.async_block_till_done()
    await hass.services.async_call(
        MP, "volume_up", {ATTR_ENTITY_ID: ENTITY}, blocking=True
    )
    assert daemon.commands[-1] == {"cmd": "volup", "repeat": "4"}
