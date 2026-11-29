"""Config flow: setup against a reachable, unreachable and known daemon."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.cxa_link.const import CONF_VOLUME_REPEAT, DOMAIN

from .conftest import FakeDaemon


async def _start(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


async def test_creates_entry(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: daemon.host, CONF_PORT: daemon.port, CONF_VOLUME_REPEAT: 2},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"CXA {daemon.host}"
    assert result["data"][CONF_VOLUME_REPEAT] == 2
    assert result["result"].unique_id == f"{daemon.host}:{daemon.port}"


async def test_cannot_connect(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    port = daemon.port
    await daemon.server.close()
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: port}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_already_configured(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    data = {CONF_HOST: daemon.host, CONF_PORT: daemon.port}
    for expected in (FlowResultType.CREATE_ENTRY, FlowResultType.ABORT):
        result = await _start(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
        assert result["type"] is expected
    assert result["reason"] == "already_configured"
