"""One coordinator for the whole server: polls /api/ha/state and sends commands."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import KidSafeApi, KidSafeAuthError, KidSafeCommandError, KidSafeConnectionError
from .const import DOMAIN, POLL_IDLE, POLL_PLAYING, REFRESH_AFTER_COMMAND_SEC

_LOGGER = logging.getLogger(__name__)


class KidSafeCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: KidSafeApi) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, config_entry=entry, update_interval=POLL_IDLE)
        self.api = api
        self._cancel_refresh: CALLBACK_TYPE | None = None

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.api.get_state()
        except KidSafeAuthError as err:
            raise ConfigEntryAuthFailed from err
        except KidSafeConnectionError as err:
            raise UpdateFailed(f"Cannot reach KidSafe: {err}") from err
        playing = any(p.get("state") == "playing" for p in data.get("profiles", []))
        self.update_interval = POLL_PLAYING if playing else POLL_IDLE
        return data

    @property
    def profiles(self) -> dict[str, dict[str, Any]]:
        return {p["id"]: p for p in (self.data or {}).get("profiles", [])}

    async def async_command(self, command: str, profile: str | None = None, minutes: int | None = None) -> None:
        """Send a command; raise HomeAssistantError with the server's reason. Refresh soon after."""
        try:
            await self.api.command(command, profile, minutes)
        except KidSafeCommandError as err:
            raise HomeAssistantError(f"KidSafe refused {command}: {err.reason}") from err
        except KidSafeAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError("KidSafe refused the token") from err
        except KidSafeConnectionError as err:
            raise HomeAssistantError(f"Cannot reach KidSafe: {err}") from err
        self._schedule_refresh()

    def _schedule_refresh(self) -> None:
        if self._cancel_refresh:
            self._cancel_refresh()

        async def _refresh(_now: Any) -> None:
            self._cancel_refresh = None
            await self.async_request_refresh()

        self._cancel_refresh = async_call_later(self.hass, REFRESH_AFTER_COMMAND_SEC, _refresh)

    async def async_shutdown(self) -> None:
        if self._cancel_refresh:
            self._cancel_refresh()
            self._cancel_refresh = None
        await super().async_shutdown()
