"""KidSafe Watch: see and control the KidSafe player from Home Assistant."""

from __future__ import annotations

from pathlib import Path

import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import async_get_integration

from .api import KidSafeApi
from .const import CARD_URL, CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL, DEFAULT_KILL_MINUTES, DOMAIN
from .coordinator import KidSafeCoordinator

PLATFORMS = [Platform.MEDIA_PLAYER, Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SWITCH]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

MINUTES_DAY = vol.All(vol.Coerce(int), vol.Range(min=1, max=1440))
SERVICE_SET_TIMER = "set_timer"
SERVICE_KILL = "kill"
SERVICE_CANCEL_TIMER = "cancel_timer"
SET_TIMER_SCHEMA = vol.Schema({vol.Required("minutes"): MINUTES_DAY})
KILL_SCHEMA = vol.Schema({vol.Optional("minutes", default=DEFAULT_KILL_MINUTES): MINUTES_DAY})
CANCEL_SCHEMA = vol.Schema({})


def _coordinators(hass: HomeAssistant) -> list[KidSafeCoordinator]:
    return [e.runtime_data for e in hass.config_entries.async_entries(DOMAIN) if getattr(e, "runtime_data", None)]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Serve the card and load it on every dashboard; register the services (global, so once)."""
    integration = await async_get_integration(hass, DOMAIN)
    card = Path(__file__).parent / "frontend" / "kidsafe-card.js"
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(card), False)])
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")

    async def _run(call: ServiceCall, command: str, minutes: int | None) -> None:
        coordinators = _coordinators(hass)
        if not coordinators:
            raise ServiceValidationError("KidSafe is not set up")
        for coordinator in coordinators:
            await coordinator.async_command(command, minutes=minutes)

    async def set_timer(call: ServiceCall) -> None:
        await _run(call, "timer", call.data["minutes"])

    async def kill(call: ServiceCall) -> None:
        await _run(call, "kill", call.data["minutes"])

    async def cancel_timer(call: ServiceCall) -> None:
        await _run(call, "timer_cancel", None)

    hass.services.async_register(DOMAIN, SERVICE_SET_TIMER, set_timer, SET_TIMER_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_KILL, kill, KILL_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_CANCEL_TIMER, cancel_timer, CANCEL_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    session = async_get_clientsession(hass, verify_ssl=entry.data.get(CONF_VERIFY_SSL, True))
    api = KidSafeApi(session, entry.data[CONF_URL], entry.data[CONF_TOKEN])
    coordinator = KidSafeCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload. Removing the entry in the UI then removes its devices and entities (R9.10)."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
