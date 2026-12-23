"""The API client maps status codes and network errors to its error types."""

import aiohttp
import pytest
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.kidsafe.api import (
    KidSafeApi, KidSafeAuthError, KidSafeCommandError, KidSafeConnectionError, KidSafeDisabledError,
)

from .conftest import COMMAND_URL, STATE_URL, TOKEN, URL, make_state


@pytest.fixture
def api(hass, mock_api):
    return KidSafeApi(async_get_clientsession(hass), URL + "/", TOKEN)


async def test_get_state_ok_sends_the_bearer_token(api, mock_api):
    mock_api.get(STATE_URL, json=make_state())
    assert (await api.get_state())["api_version"] == 1
    assert mock_api.mock_calls[0][3]["Authorization"] == f"Bearer {TOKEN}"


async def test_401_is_auth_error(api, mock_api):
    mock_api.get(STATE_URL, status=401, json={"detail": "unauthorized"})
    with pytest.raises(KidSafeAuthError):
        await api.get_state()


async def test_404_means_api_disabled(api, mock_api):
    mock_api.get(STATE_URL, status=404, json={"detail": "Not Found"})
    with pytest.raises(KidSafeDisabledError):
        await api.get_state()


@pytest.mark.parametrize("failure", [aiohttp.ClientConnectionError("down"), TimeoutError()])
async def test_network_errors_are_connection_errors(api, mock_api, failure):
    mock_api.get(STATE_URL, exc=failure)
    with pytest.raises(KidSafeConnectionError):
        await api.get_state()


@pytest.mark.parametrize("kwargs", [{"status": 500, "json": {}}, {"status": 200, "text": "<html>"},
                                    {"status": 200, "json": {"no": "profiles"}}])
async def test_unexpected_answers_are_connection_errors(api, mock_api, kwargs):
    mock_api.get(STATE_URL, **kwargs)
    with pytest.raises(KidSafeConnectionError):
        await api.get_state()


async def test_command_ok(api, mock_api):
    mock_api.post(COMMAND_URL, json={"ok": True})
    assert await api.command("pause", "kid") == {"ok": True}
    assert mock_api.mock_calls[0][2] == {"command": "pause", "profile": "kid"}


@pytest.mark.parametrize("status,reason", [(409, "idle"), (409, "killed"), (409, "nothing_playable"),
                                           (504, "not_delivered"), (404, "unknown_profile")])
async def test_command_refusals_carry_the_servers_reason(api, mock_api, status, reason):
    mock_api.post(COMMAND_URL, status=status, json={"ok": False, "reason": reason})
    with pytest.raises(KidSafeCommandError) as err:
        await api.command("pause", "kid")
    assert err.value.reason == reason


@pytest.mark.parametrize("status,error", [(422, KidSafeCommandError), (401, KidSafeAuthError),
                                          (500, KidSafeConnectionError)])
async def test_command_other_statuses(api, mock_api, status, error):
    mock_api.post(COMMAND_URL, status=status, json={})
    with pytest.raises(error):
        await api.command("timer", minutes=0)


async def test_command_server_down(api, mock_api):
    mock_api.post(COMMAND_URL, exc=aiohttp.ClientConnectionError("down"))
    with pytest.raises(KidSafeConnectionError):
        await api.command("kill")
