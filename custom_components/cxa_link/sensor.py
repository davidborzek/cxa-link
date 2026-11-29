"""Diagnostic sensor: the amp's firmware, as the amp reports it."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client import CxaLinkClient


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([CxaFirmwareSensor(entry.runtime_data)])


class CxaFirmwareSensor(SensorEntity):
    """Raw firmware id from the serial version query (e.g. 05C00G01A61E)."""

    _attr_has_entity_name = True
    _attr_translation_key = "firmware"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False
    _attr_icon = "mdi:chip"

    def __init__(self, client: CxaLinkClient) -> None:
        self._client = client
        self._attr_unique_id = f"{client.unique_id}_firmware"
        self._attr_device_info = client.device_info

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._client.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._client.available and bool(self._client.state.get("firmware"))

    @property
    def native_value(self) -> str | None:
        return self._client.state.get("firmware")

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        protocol = self._client.state.get("protocol")
        return {"protocol_version": protocol} if protocol else None
