"""Switch: close the app for every child (/kill). On uses the 30 minute default, off opens it again."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DEFAULT_KILL_MINUTES
from .entity import KidSafeServerEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([KidSafeKillSwitch(entry.runtime_data)])


class KidSafeKillSwitch(KidSafeServerEntity, SwitchEntity):
    _attr_translation_key = "app_closed"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "app_closed_switch")

    @property
    def is_on(self) -> bool | None:
        value = self.server.get("killed")
        return None if value is None else bool(value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_command("kill", minutes=DEFAULT_KILL_MINUTES)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_command("kill_off")
