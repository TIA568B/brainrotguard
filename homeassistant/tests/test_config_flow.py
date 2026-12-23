"""Config flow: success, each error, a duplicate server, and reauth."""

import aiohttp
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kidsafe.const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL, DOMAIN

from .conftest import TOKEN, URL, make_state, serve

NEW_TOKEN = "another-fake-token-" + "z" * 32


async def _start(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    return result["flow_id"]


async def _submit(hass, flow_id, url=URL, token=TOKEN):
    return await hass.config_entries.flow.async_configure(
        flow_id, {CONF_URL: url, CONF_TOKEN: token, CONF_VERIFY_SSL: True})


async def test_success(hass, mock_api):
    serve(mock_api)
    result = await _submit(hass, await _start(hass), url=URL + "/")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_URL: URL, CONF_TOKEN: TOKEN, CONF_VERIFY_SSL: True}
    assert result["result"].unique_id == "kidsafe.test:8080"


async def test_errors_then_recovery(hass, mock_api):
    flow_id = await _start(hass)
    for kwargs, error in [({"status": 401, "json": {}}, "invalid_auth"),
                          ({"status": 404, "json": {}}, "api_disabled"),
                          ({"exc": aiohttp.ClientConnectionError("down")}, "cannot_connect")]:
        serve(mock_api, **kwargs)
        result = await _submit(hass, flow_id)
        assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": error}
    serve(mock_api)
    assert (await _submit(hass, flow_id))["type"] is FlowResultType.CREATE_ENTRY


async def test_bad_url(hass):
    result = await _submit(hass, await _start(hass), url="kidsafe.test")
    assert result["errors"] == {CONF_URL: "invalid_url"}


async def test_duplicate_server_is_refused(hass, entry):
    result = await _submit(hass, await _start(hass))
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


async def test_reauth(hass, entry, mock_api):
    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reauth_confirm"
    serve(mock_api, status=401, json={})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "bad"})
    assert result["errors"] == {"base": "invalid_auth"}
    serve(mock_api)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: NEW_TOKEN})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] == NEW_TOKEN
