"""Buttons: a random video for each profile, and cancel the sleep timer."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import KidSafeProfileEntity, KidSafeServerEntity, setup_profile_entities


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([KidSafeCancelTimer(entry.runtime_data)])
    setup_profile_entities(entry, hass, async_add_entities, lambda c, pid: [KidSafeRandomVideo(c, pid)])


class KidSafeRandomVideo(KidSafeProfileEntity, ButtonEntity):
    _attr_translation_key = "random_video"

    def __init__(self, coordinator, profile_id: str) -> None:
        super().__init__(coordinator, profile_id, "random_video")

    async def async_press(self) -> None:
        await self.coordinator.async_command("skip_random", profile=self.profile_id)


class KidSafeCancelTimer(KidSafeServerEntity, ButtonEntity):
    _attr_translation_key = "cancel_timer"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "cancel_timer")

    async def async_press(self) -> None:
        await self.coordinator.async_command("timer_cancel")
