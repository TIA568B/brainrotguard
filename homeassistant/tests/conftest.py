"""Shared fixtures: a mocked KidSafe server (aioresponses) and a set-up config entry. Tokens are fake."""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kidsafe.const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL, DOMAIN

URL = "http://kidsafe.test:8080"
TOKEN = "fake-test-token-" + "x" * 32
STATE_URL = f"{URL}/api/ha/state"
COMMAND_URL = f"{URL}/api/ha/command"


def make_state(profile_state: str = "playing", **over: Any) -> dict[str, Any]:
    """A /api/ha/state body with one profile, shaped like the server's."""
    body: dict[str, Any] = {
        "api_version": 1, "server_time": "2026-12-23T21:10:04Z",
        "killed": False, "killed_until": None,
        "timer": "running", "timer_ends_at": "2026-12-23T21:40:00Z",
        "pending_count": 2, "bedtime_mode": False, "bedtime_time": "18:30",
        "profiles": [{
            "id": "kid", "name": "Kid", "toddler": True, "state": profile_state,
            "reported_at": "2026-12-23T21:10:02Z",
            "video": {"video_id": "abcdefghijk", "title": "Counting Song", "channel": "Sing Along",
                      "thumbnail_url": "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg",
                      "duration_seconds": 3600},
            "position_seconds": 1800, "session_seconds": 2100, "session_started_at": "2026-12-23T20:35:00Z",
            "today_seconds": 3900, "remaining_seconds": 1500,
            "edu_remaining_seconds": None, "fun_remaining_seconds": 1500,
        }],
    }
    if profile_state in ("idle", "closed"):
        body["profiles"][0].update(video=None, position_seconds=None, reported_at=None)
    if profile_state == "closed":
        body.update(killed=True, killed_until="2026-12-23T21:40:00Z")
    for key, value in over.items():
        body[key] = value
    return copy.deepcopy(body)


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components/kidsafe from this folder."""


@pytest.fixture(autouse=True)
def card(hass):
    """The real frontend and http components are heavy; stand in for them and record what the card needs."""
    hass.http = MagicMock(async_register_static_paths=AsyncMock())
    with patch("homeassistant.components.frontend.async_setup", return_value=True), \
         patch("homeassistant.components.http.async_setup", return_value=True), \
         patch("custom_components.kidsafe.add_extra_js_url") as add_js:
        yield MagicMock(paths=hass.http.async_register_static_paths, add_js=add_js)


@pytest.fixture
def mock_api(aioclient_mock):
    """HA's own mocker for the aiohttp session that async_get_clientsession returns."""
    return aioclient_mock


@pytest.fixture
def entry(hass) -> MockConfigEntry:
    e = MockConfigEntry(domain=DOMAIN, unique_id="kidsafe.test:8080", title="KidSafe (kidsafe.test:8080)",
                        data={CONF_URL: URL, CONF_TOKEN: TOKEN, CONF_VERIFY_SSL: True})
    e.add_to_hass(hass)
    return e


def serve(mock_api, state: dict | None = None, **kwargs):
    """Make the mocked server answer GET /api/ha/state (the first registered answer wins, so reset first)."""
    mock_api.clear_requests()
    mock_api.get(STATE_URL, **({"json": state or make_state()} | kwargs))


async def setup_entry(hass, entry, mock_api, state: dict | None = None):
    serve(mock_api, state)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
