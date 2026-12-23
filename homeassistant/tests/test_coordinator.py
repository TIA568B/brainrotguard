"""The coordinator polls every 10 s while a profile plays and every 60 s otherwise, and refreshes after a command."""

from datetime import timedelta

import aiohttp
from homeassistant.config_entries import ConfigEntryState
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.kidsafe.const import POLL_IDLE, POLL_PLAYING

from .conftest import COMMAND_URL, STATE_URL, make_state, serve, setup_entry


async def test_interval_follows_playing(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api, make_state("idle"))
    coordinator = entry.runtime_data
    assert coordinator.update_interval == POLL_IDLE == timedelta(seconds=60)
    serve(mock_api, make_state("playing"))
    await coordinator.async_refresh()
    assert coordinator.update_interval == POLL_PLAYING == timedelta(seconds=10)
    serve(mock_api, make_state("paused"))
    await coordinator.async_refresh()
    assert coordinator.update_interval == POLL_IDLE


async def test_refresh_two_seconds_after_a_command(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api, make_state("playing"))
    coordinator = entry.runtime_data
    mock_api.post(COMMAND_URL, json={"ok": True})
    await coordinator.async_command("pause", profile="kid")
    assert coordinator.data["profiles"][0]["state"] == "playing"      # not yet
    serve(mock_api, make_state("paused"))
    mock_api.post(COMMAND_URL, json={"ok": True})
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))
    await hass.async_block_till_done()
    assert coordinator.data["profiles"][0]["state"] == "paused"


async def test_server_down_makes_the_update_fail(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    serve(mock_api, exc=aiohttp.ClientConnectionError("down"))
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success is False


async def test_a_401_starts_reauth(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    serve(mock_api, status=401, json={})
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert any(f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress())


async def test_first_refresh_failure_retries_setup(hass, entry, mock_api):
    serve(mock_api, exc=aiohttp.ClientConnectionError("down"))
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
