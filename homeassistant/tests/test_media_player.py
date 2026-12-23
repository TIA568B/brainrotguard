"""media_player: state mapping, features, attributes, position time, command errors."""

import pytest
import voluptuous as vol
from homeassistant.components.media_player import MediaPlayerEntityFeature as F
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.exceptions import HomeAssistantError

from .conftest import COMMAND_URL, make_state, serve, setup_entry

ENTITY = "media_player.kid"


async def _state(hass, entry, mock_api, profile_state):
    await setup_entry(hass, entry, mock_api, make_state(profile_state))
    return hass.states.get(ENTITY)


@pytest.mark.parametrize("server,ha_state", [("playing", "playing"), ("paused", "paused"),
                                             ("idle", "idle"), ("closed", "off")])
async def test_state_mapping(hass, entry, mock_api, server, ha_state):
    assert (await _state(hass, entry, mock_api, server)).state == ha_state


@pytest.mark.parametrize("server,has", [("playing", True), ("paused", True), ("idle", False), ("closed", False)])
async def test_features_only_while_a_video_is_loaded(hass, entry, mock_api, server, has):
    features = (await _state(hass, entry, mock_api, server)).attributes["supported_features"]
    want = F.PAUSE | F.PLAY | F.NEXT_TRACK
    assert (features & want == want) is has
    assert not features & (F.SEEK | F.VOLUME_SET)


async def test_playing_attributes(hass, entry, mock_api):
    a = (await _state(hass, entry, mock_api, "playing")).attributes
    assert a["media_title"] == "Counting Song" and a["media_artist"] == "Sing Along"
    assert a["media_duration"] == 3600 and a["media_position"] == 1800
    assert a["media_content_type"] == "video"
    assert a["media_position_updated_at"].isoformat().startswith("2026-12-23T21:10:02")     # the report time, not the poll time
    assert a["session_seconds"] == 2100 and a["today_seconds"] == 3900 and a["remaining_seconds"] == 1500
    assert a["timer"] == "running" and a["timer_ends_at"] == "2026-12-23T21:40:00Z"
    assert a["killed"] is False and a["killed_until"] is None
    assert a["entity_picture"].startswith("/api/media_player_proxy/")      # HA proxies the thumbnail


async def test_idle_has_no_video_attributes(hass, entry, mock_api):
    a = (await _state(hass, entry, mock_api, "idle")).attributes
    assert "media_title" not in a and "media_position" not in a


async def test_device_per_profile(hass, entry, mock_api):
    from homeassistant.helpers import device_registry as dr
    await setup_entry(hass, entry, mock_api)
    reg = dr.async_get(hass)
    names = {d.name for d in dr.async_entries_for_config_entry(reg, entry.entry_id)}
    assert names == {"Kid", "KidSafe Watch"}


@pytest.mark.parametrize("service,command", [("media_pause", "pause"), ("media_play", "play"),
                                             ("media_next_track", "skip_random")])
async def test_commands_go_to_the_server(hass, entry, mock_api, service, command):
    await setup_entry(hass, entry, mock_api)
    mock_api.post(COMMAND_URL, json={"ok": True})
    await hass.services.async_call("media_player", service, {ATTR_ENTITY_ID: ENTITY}, blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": command, "profile": "kid"}


async def test_command_error_shows_the_servers_reason(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    mock_api.post(COMMAND_URL, status=409, json={"ok": False, "reason": "idle"})
    with pytest.raises(HomeAssistantError, match="idle"):
        await hass.services.async_call("media_player", "media_pause", {ATTR_ENTITY_ID: ENTITY}, blocking=True)


async def test_add_bonus_minutes_service(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    mock_api.post(COMMAND_URL, json={"ok": True, "bonus_minutes_today": 15})
    await hass.services.async_call("kidsafe", "add_bonus_minutes", {ATTR_ENTITY_ID: ENTITY, "minutes": 15},
                                   blocking=True)
    assert mock_api.mock_calls[-1][2] == {"command": "bonus_minutes", "profile": "kid", "minutes": 15}
    with pytest.raises(vol.Invalid):
        await hass.services.async_call("kidsafe", "add_bonus_minutes", {ATTR_ENTITY_ID: ENTITY, "minutes": 999},
                                       blocking=True)


async def test_a_profile_added_later_gets_a_player(hass, entry, mock_api):
    await setup_entry(hass, entry, mock_api)
    body = make_state()
    other = dict(body["profiles"][0], id="second", name="Second", state="idle", video=None)
    body["profiles"].append(other)
    serve(mock_api, body)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("media_player.second").state == "idle"
