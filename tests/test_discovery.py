"""Discovery: the daemon announces _cxa-link._tcp, HA offers to add it."""

from __future__ import annotations

from ipaddress import ip_address

from homeassistant import config_entries
from homeassistant.const import CONF_API_TOKEN, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from custom_components.cxa_link.const import CONF_VOLUME_REPEAT, DOMAIN

from .conftest import FakeDaemon
from .helpers import setup_entry


def _service(daemon: FakeDaemon, auth: str = "0") -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ip_address(daemon.host),
        ip_addresses=[ip_address(daemon.host)],
        port=daemon.port,
        hostname="mestro.local.",
        type="_cxa-link._tcp.local.",
        name="cxa-link on mestro._cxa-link._tcp.local.",
        properties={"version": "0.3.0", "model": "cxa61", "auth": auth},
    )


async def _discover(hass: HomeAssistant, daemon: FakeDaemon, auth: str = "0"):
    return await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_ZEROCONF},
        data=_service(daemon, auth),
    )


async def test_discovered_daemon_is_offered(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    result = await _discover(hass, daemon)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    # no token needed: only the volume steps are asked
    assert {str(k) for k in result["data_schema"].schema} == {CONF_VOLUME_REPEAT}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_VOLUME_REPEAT: 2}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_HOST: daemon.host,
        CONF_PORT: daemon.port,
        CONF_VOLUME_REPEAT: 2,
    }
    assert result["result"].unique_id == f"{daemon.host}:{daemon.port}"


async def test_discovered_daemon_with_token(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    daemon.token = "s3cret"
    result = await _discover(hass, daemon, auth="1")
    assert CONF_API_TOKEN in {str(k) for k in result["data_schema"].schema}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_VOLUME_REPEAT: 1, CONF_API_TOKEN: "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_VOLUME_REPEAT: 1, CONF_API_TOKEN: "s3cret"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_API_TOKEN] == "s3cret"


async def test_known_daemon_not_offered_again(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    await setup_entry(hass, daemon)
    result = await _discover(hass, daemon)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_unreachable_discovery_aborts(
    hass: HomeAssistant, daemon: FakeDaemon
) -> None:
    await daemon.server.close()
    result = await _discover(hass, daemon)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"
