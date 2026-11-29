"""Options: volume steps, input names (rows) and hidden inputs."""

from __future__ import annotations

from typing import Any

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
    ATTR_SOURCE_ID,
    CONF_HIDDEN_SOURCES,
    CONF_SOURCE_NAMES,
    CONF_VOLUME_REPEAT,
)

from .conftest import FakeDaemon
from .helpers import ENTITY, setup_entry, wait_for


def _rows(names: dict[str, str]) -> list[dict[str, str]]:
    return [{"source": source, "name": name} for source, name in names.items()]


async def _configure(
    hass: HomeAssistant,
    entry_id: str,
    names: dict[str, str] | None = None,
    **answers: Any,
):
    result = await hass.config_entries.options.async_init(entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    answers.setdefault(CONF_VOLUME_REPEAT, 1)
    answers[CONF_SOURCE_NAMES] = _rows(names or {})
    return await hass.config_entries.options.async_configure(result["flow_id"], answers)


async def test_form_fields(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    entry = await setup_entry(hass, daemon)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    fields = {str(key) for key in result["data_schema"].schema}
    assert fields == {CONF_VOLUME_REPEAT, CONF_SOURCE_NAMES, CONF_HIDDEN_SOURCES}


async def test_form_shows_existing_names_as_rows(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    entry = await setup_entry(hass, daemon)
    await _configure(hass, entry.entry_id, names={"d2": "TV"})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    (key,) = [k for k in result["data_schema"].schema if str(k) == CONF_SOURCE_NAMES]
    assert key.default() == [{"source": "d2", "name": "TV"}]


async def test_names_and_hidden_inputs(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    daemon.state.update(power="on", source="d2")
    entry = await setup_entry(hass, daemon)
    result = await _configure(
        hass,
        entry.entry_id,
        names={"a1": "Turntable", "d2": "TV"},
        volume_repeat=2,
        hidden_sources=["a3", "a4", "usb"],
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SOURCE_NAMES] == {"a1": "Turntable", "d2": "TV"}
    assert entry.options[CONF_HIDDEN_SOURCES] == ["a3", "a4", "usb"]
    await hass.async_block_till_done()

    state = hass.states.get(ENTITY)
    assert state.attributes[ATTR_INPUT_SOURCE] == "TV"
    assert state.attributes[ATTR_SOURCE_ID] == "d2"
    sources = state.attributes[ATTR_INPUT_SOURCE_LIST]
    assert sources[:2] == ["Turntable", "a2"]
    assert "TV" in sources
    assert not {"a3", "a4", "usb"} & set(sources)


async def test_select_by_name_or_raw_id(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    entry = await setup_entry(hass, daemon)
    await _configure(hass, entry.entry_id, names={"d2": "TV"})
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
    await _configure(hass, entry.entry_id, hidden_sources=["usb"])
    await wait_for(hass, lambda: hass.states.get(ENTITY) is not None)
    # the amp may still be on a hidden input (front panel): show it as is
    state = hass.states.get(ENTITY)
    assert state.attributes[ATTR_INPUT_SOURCE] == "usb"
    assert state.attributes[ATTR_SOURCE_ID] == "usb"


async def test_source_id_attribute_without_names(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    daemon.state.update(power="on", source="d2")
    await setup_entry(hass, daemon)
    state = hass.states.get(ENTITY)
    assert state.attributes[ATTR_INPUT_SOURCE] == "d2"
    assert state.attributes[ATTR_SOURCE_ID] == "d2"


async def test_invalid_names_rejected(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    entry = await setup_entry(hass, daemon)
    cases = (
        (
            [{"source": "d2", "name": "TV"}, {"source": "d2", "name": "Telly"}],
            "duplicate_source",
        ),
        (
            [{"source": "d1", "name": "TV"}, {"source": "d2", "name": "TV"}],
            "duplicate_name",
        ),
        ([{"source": "d2", "name": "  "}], "empty_name"),
        ([{"source": "a2", "name": "d2"}], "name_is_input_id"),
    )
    for rows, error in cases:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_VOLUME_REPEAT: 1, CONF_SOURCE_NAMES: rows}
        )
        assert result["type"] is FlowResultType.FORM, error
        assert result["errors"] == {CONF_SOURCE_NAMES: error}


async def test_volume_repeat_option(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    entry = await setup_entry(hass, daemon)
    await _configure(hass, entry.entry_id, volume_repeat=4)
    await hass.async_block_till_done()
    await hass.services.async_call(
        MP, "volume_up", {ATTR_ENTITY_ID: ENTITY}, blocking=True
    )
    assert daemon.commands[-1] == {"cmd": "volup", "repeat": "4"}
