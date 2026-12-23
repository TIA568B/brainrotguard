"""Sensors, binary sensors, buttons, the kill switch, the services, unavailable and unload."""

from datetime import timedelta

import aiohttp
import pytest
import voluptuous as vol
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import COMMAND_URL, make_state, serve, setup_entry


def value(hass, entity_id):
    return hass.states.get(entity_id).state


async def test_sensor_values(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    assert float(value(hass, "sensor.kid_session_length")) == 35.0          # 2100 s shown in minutes
    assert float(value(hass, "sensor.kid_watched_today")) == 65.0
    assert float(value(hass, "sensor.kid_time_left")) == 25.0
    assert value(hass, "sensor.kidsafe_watch_sleep_timer_ends").startswith("2026-12-23T21:40:00")
    assert value(hass, "sensor.kidsafe_watch_requests_waiting") == "2"


async def test_unlimited_time_left_is_unknown_and_budgets_are_off_by_default(hass, entry, mock_api):
    body = make_state()
    body["profiles"][0]["remaining_seconds"] = None
    body.update(timer="none", timer_ends_at=None)
    await setup_entry(hass, entry, mock_api, body)
    assert value(hass, "sensor.kid_time_left") == "unknown"
    assert value(hass, "sensor.kidsafe_watch_sleep_timer_ends") == "unknown"
    reg = er.async_get(hass)
    fun = reg.async_get("sensor.kid_fun_time_left")
    assert fun is not None and fun.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_binary_sensors(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api, make_state("closed", bedtime_mode=True))
    assert value(hass, "binary_sensor.kidsafe_watch_bedtime_mode") == "on"
    assert value(hass, "binary_sensor.kidsafe_watch_app_closed") == "on"


async def test_buttons(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    mock_api.post(COMMAND_URL, json={"ok": True})
    await hass.services.async_call("button", "press", {ATTR_ENTITY_ID: "button.kid_random_video"}, blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": "skip_random", "profile": "kid"}
    await hass.services.async_call("button", "press", {ATTR_ENTITY_ID: "button.kidsafe_watch_cancel_sleep_timer"},
                                   blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": "timer_cancel"}


async def test_kill_switch(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    switch = "switch.kidsafe_watch_app_closed"
    assert value(hass, switch) == "off"
    mock_api.post(COMMAND_URL, json={"ok": True})
    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: switch}, blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": "kill", "minutes": 30}
    await hass.services.async_call("switch", "turn_off", {ATTR_ENTITY_ID: switch}, blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": "kill_off"}
    serve(mock_api, make_state("closed"))
    await entry.runtime_data.async_refresh()
    assert value(hass, switch) == "on"


async def test_services(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    mock_api.post(COMMAND_URL, json={"ok": True})
    await hass.services.async_call("kidsafe", "set_timer", {"minutes": 45}, blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": "timer", "minutes": 45}
    await hass.services.async_call("kidsafe", "kill", {}, blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": "kill", "minutes": 30}
    await hass.services.async_call("kidsafe", "kill", {"minutes": 90}, blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": "kill", "minutes": 90}
    await hass.services.async_call("kidsafe", "cancel_timer", {}, blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": "timer_cancel"}
    for bad in (0, 1441):
        with pytest.raises(vol.Invalid):
            await hass.services.async_call("kidsafe", "set_timer", {"minutes": bad}, blocking=True)


async def test_service_error_reaches_the_user(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    mock_api.post(COMMAND_URL, status=422, json={})
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("kidsafe", "set_timer", {"minutes": 5}, blocking=True)


async def test_unavailable_when_the_server_cannot_be_reached(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    assert value(hass, "media_player.kid") == "playing"
    serve(mock_api, exc=aiohttp.ClientConnectionError("down"))
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=15))
    await hass.async_block_till_done()
    for entity in ("media_player.kid", "sensor.kid_session_length", "button.kid_random_video",
                   "switch.kidsafe_watch_app_closed", "binary_sensor.kidsafe_watch_bedtime_mode",
                   "sensor.kidsafe_watch_requests_waiting"):
        assert value(hass, entity) == "unavailable", entity
    serve(mock_api)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=90))
    await hass.async_block_till_done()
    assert value(hass, "media_player.kid") == "playing"


async def test_card_is_served_and_loaded_with_a_version(hass, entry, mock_api, card):
    await setup_entry(hass, entry, mock_api)
    (configs,) = card.paths.call_args.args
    assert configs[0].url_path == "/kidsafe/kidsafe-card.js"
    assert configs[0].path.endswith("frontend/kidsafe-card.js")
    card.add_js.assert_called_once_with(hass, "/kidsafe/kidsafe-card.js?v=0.1.0")


async def test_removing_the_entry_removes_devices_and_entities(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    assert er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert hass.states.get("media_player.kid") is None
