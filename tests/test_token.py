"""API token: setup, use on every request, reauth on a changed token."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.components.media_player import DOMAIN as MP
from homeassistant.const import ATTR_ENTITY_ID, CONF_API_TOKEN, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.cxa_link.const import DOMAIN

from .conftest import FakeDaemon
from .helpers import ENTITY, setup_entry, wait_for


async def _user_flow(hass: HomeAssistant, daemon: FakeDaemon, **extra):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: daemon.host, CONF_PORT: daemon.port, **extra},
    )


async def test_setup_needs_the_token(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    daemon.token = "s3cret"
    result = await _user_flow(hass, daemon)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    result = await _user_flow(hass, daemon, **{CONF_API_TOKEN: "wrong"})
    assert result["errors"] == {"base": "invalid_auth"}

    result = await _user_flow(hass, daemon, **{CONF_API_TOKEN: "s3cret"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_API_TOKEN] == "s3cret"


async def test_token_sent_on_stream_and_commands(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    daemon.token = "s3cret"
    await setup_entry(hass, daemon, token="s3cret")
    await hass.services.async_call(
        MP, "turn_on", {ATTR_ENTITY_ID: ENTITY}, blocking=True
    )
    assert daemon.commands == [{"cmd": "on"}]


async def test_changed_token_starts_reauth(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    daemon.token = "s3cret"
    entry = await setup_entry(hass, daemon, token="s3cret")

    # the token is changed on the daemon: the stream reconnects and gets 401
    daemon.token = "n3w"
    daemon.drop_streams()
    await wait_for(
        hass,
        lambda: any(
            flow["context"]["source"] == config_entries.SOURCE_REAUTH
            for flow in hass.config_entries.flow.async_progress()
        ),
        attempts=300,
    )
    assert hass.states.get(ENTITY).state == "unavailable"

    (flow,) = hass.config_entries.flow.async_progress()
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_API_TOKEN: "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_API_TOKEN: "n3w"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_API_TOKEN] == "n3w"
    await wait_for(hass, lambda: hass.states.get(ENTITY).state != "unavailable")


async def test_no_token_still_works(hass: HomeAssistant, daemon: FakeDaemon) -> None:
    result = await _user_flow(hass, daemon)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_API_TOKEN not in result["data"]
