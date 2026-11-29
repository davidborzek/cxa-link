"""CXA Link: Cambridge Audio CXA amplifiers via the cxa-link
daemon (RC5 volume + RS-232 everything else)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .client import CxaLinkClient

PLATFORMS = [Platform.MEDIA_PLAYER, Platform.SENSOR]

type CxaLinkConfigEntry = ConfigEntry[CxaLinkClient]


async def async_setup_entry(hass: HomeAssistant, entry: CxaLinkConfigEntry) -> bool:
    entry.runtime_data = CxaLinkClient(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.runtime_data.start()
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    return True


async def _options_updated(hass: HomeAssistant, entry: CxaLinkConfigEntry) -> None:
    """Names and hidden inputs only change how state is shown: just redraw."""
    entry.runtime_data.notify()


async def async_unload_entry(hass: HomeAssistant, entry: CxaLinkConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
