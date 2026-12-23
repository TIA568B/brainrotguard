"""Sensors: per profile (session, today, time left) and on the server (timer end, requests waiting)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import KidSafeProfileEntity, KidSafeServerEntity, setup_profile_entities


@dataclass(frozen=True, kw_only=True)
class KidSafeSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]


def _seconds(key: str, **kw: Any) -> KidSafeSensorDescription:
    return KidSafeSensorDescription(
        key=key, translation_key=kw.pop("translation_key", key), device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS, suggested_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda p, k=key: p.get(k), **kw,
    )


PROFILE_SENSORS = (
    _seconds("session_seconds", translation_key="session_length"),
    _seconds("today_seconds", translation_key="watched_today"),
    _seconds("remaining_seconds", translation_key="time_left"),
    _seconds("edu_remaining_seconds", translation_key="edu_time_left", entity_registry_enabled_default=False),
    _seconds("fun_remaining_seconds", translation_key="fun_time_left", entity_registry_enabled_default=False),
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities([KidSafeTimerEnds(coordinator), KidSafePendingRequests(coordinator)])
    setup_profile_entities(entry, hass, async_add_entities,
                           lambda c, pid: [KidSafeProfileSensor(c, pid, d) for d in PROFILE_SENSORS])


class KidSafeProfileSensor(KidSafeProfileEntity, SensorEntity):
    entity_description: KidSafeSensorDescription

    def __init__(self, coordinator, profile_id: str, description: KidSafeSensorDescription) -> None:
        super().__init__(coordinator, profile_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.profile)


class KidSafeTimerEnds(KidSafeServerEntity, SensorEntity):
    _attr_translation_key = "timer_ends"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "timer_ends")

    @property
    def native_value(self) -> datetime | None:
        value = self.server.get("timer_ends_at")
        return dt_util.parse_datetime(value) if value else None


class KidSafePendingRequests(KidSafeServerEntity, SensorEntity):
    _attr_translation_key = "pending_requests"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "pending_requests")

    @property
    def native_value(self) -> int | None:
        return self.server.get("pending_count")
