"""One media player per profile."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import voluptuous as vol

from homeassistant.components.media_player import (
    MediaPlayerEntity, MediaPlayerEntityFeature, MediaPlayerState, MediaType,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import KidSafeProfileEntity, setup_profile_entities

STATE_MAP = {
    "playing": MediaPlayerState.PLAYING,
    "paused": MediaPlayerState.PAUSED,
    "idle": MediaPlayerState.IDLE,
    "closed": MediaPlayerState.OFF,
}
ATTRIBUTES = ("session_seconds", "session_started_at", "today_seconds", "remaining_seconds")
SERVER_ATTRIBUTES = ("timer", "timer_ends_at", "killed", "killed_until")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    setup_profile_entities(entry, hass, async_add_entities, lambda c, pid: [KidSafeMediaPlayer(c, pid)])
    entity_platform.async_get_current_platform().async_register_entity_service(
        "add_bonus_minutes",
        {vol.Required("minutes"): vol.All(vol.Coerce(int), vol.Range(min=1, max=480))},
        "async_add_bonus_minutes",
    )


class KidSafeMediaPlayer(KidSafeProfileEntity, MediaPlayerEntity):
    _attr_name = None
    _attr_media_content_type = MediaType.VIDEO
    _attr_media_image_remote_accessible = True

    def __init__(self, coordinator, profile_id: str) -> None:
        super().__init__(coordinator, profile_id, "media_player")

    @property
    def state(self) -> MediaPlayerState | None:
        return STATE_MAP.get(self.profile.get("state", "idle"), MediaPlayerState.IDLE)

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        # Only while a video is loaded: the card and HA grey the buttons out otherwise.
        if self.profile.get("state") in ("playing", "paused"):
            return (MediaPlayerEntityFeature.PAUSE | MediaPlayerEntityFeature.PLAY
                    | MediaPlayerEntityFeature.NEXT_TRACK)
        return MediaPlayerEntityFeature(0)

    @property
    def _video(self) -> dict[str, Any]:
        return self.profile.get("video") or {}

    @property
    def media_title(self) -> str | None:
        return self._video.get("title")

    @property
    def media_artist(self) -> str | None:
        return self._video.get("channel")

    @property
    def media_image_url(self) -> str | None:
        return self._video.get("thumbnail_url")

    @property
    def media_duration(self) -> int | None:
        return self._video.get("duration_seconds") or None

    @property
    def media_position(self) -> int | None:
        return self.profile.get("position_seconds")

    @property
    def media_position_updated_at(self) -> datetime | None:
        reported = self.profile.get("reported_at")
        return dt_util.parse_datetime(reported) if reported and self._video else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = {k: self.profile.get(k) for k in ATTRIBUTES}
        attrs.update({k: (self.coordinator.data or {}).get(k) for k in SERVER_ATTRIBUTES})
        return attrs

    async def async_media_pause(self) -> None:
        await self.coordinator.async_command("pause", profile=self.profile_id)

    async def async_media_play(self) -> None:
        await self.coordinator.async_command("play", profile=self.profile_id)

    async def async_media_next_track(self) -> None:
        await self.coordinator.async_command("skip_random", profile=self.profile_id)

    async def async_add_bonus_minutes(self, minutes: int) -> None:
        await self.coordinator.async_command("bonus_minutes", profile=self.profile_id, minutes=minutes)
