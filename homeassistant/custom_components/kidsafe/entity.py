"""Base entities: one device per profile, one for the server."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import KidSafeCoordinator


class KidSafeServerEntity(CoordinatorEntity[KidSafeCoordinator]):
    """An entity of the KidSafe server itself (timer, kill, pending requests, bedtime)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: KidSafeCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_server_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_server")}, name="KidSafe Watch",
            manufacturer="KidSafe", model="Server",
        )

    @property
    def server(self) -> dict[str, Any]:
        return self.coordinator.data or {}


class KidSafeProfileEntity(CoordinatorEntity[KidSafeCoordinator]):
    """An entity of one child profile."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: KidSafeCoordinator, profile_id: str, key: str) -> None:
        super().__init__(coordinator)
        self.profile_id = profile_id
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{profile_id}_{key}"
        name = coordinator.profiles.get(profile_id, {}).get("name", profile_id)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{profile_id}")}, name=name,
            manufacturer="KidSafe", model="Profile",
            via_device=(DOMAIN, f"{entry_id}_server"),
        )

    @property
    def profile(self) -> dict[str, Any]:
        return self.coordinator.profiles.get(self.profile_id, {})

    @property
    def available(self) -> bool:
        return super().available and self.profile_id in self.coordinator.profiles


def setup_profile_entities(
    entry: ConfigEntry,
    hass: HomeAssistant,
    async_add_entities: AddEntitiesCallback,
    factory: Callable[[KidSafeCoordinator, str], list[Entity]],
) -> None:
    """Add `factory(coordinator, profile_id)` entities now and for every profile that appears later."""
    coordinator: KidSafeCoordinator = entry.runtime_data
    known: set[str] = set()

    def _add() -> None:
        new = [pid for pid in coordinator.profiles if pid not in known]
        if not new:
            return
        known.update(new)
        async_add_entities([e for pid in new for e in factory(coordinator, pid)])

    _add()
    entry.async_on_unload(coordinator.async_add_listener(_add))
