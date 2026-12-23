"""Binary sensors on the server device: bedtime mode, and whether the app is closed by /kill."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import KidSafeServerEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities([
        KidSafeFlag(coordinator, "bedtime_mode", "bedtime_mode"),
        KidSafeFlag(coordinator, "killed", "app_closed"),
    ])


class KidSafeFlag(KidSafeServerEntity, BinarySensorEntity):
    def __init__(self, coordinator, field: str, translation_key: str) -> None:
        super().__init__(coordinator, translation_key)
        self._field = field
        self._attr_translation_key = translation_key

    @property
    def is_on(self) -> bool | None:
        value = self.server.get(self._field)
        return None if value is None else bool(value)
