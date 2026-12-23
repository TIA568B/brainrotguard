"""Config flow: server URL, token, verify TLS. Checks them with GET /api/ha/state."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import KidSafeApi, KidSafeAuthError, KidSafeConnectionError, KidSafeDisabledError
from .const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL, DOMAIN

TOKEN_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _normalise(url: str) -> str | None:
    """'https://host:port' without a trailing slash, or None when it is not an http(s) URL."""
    url = url.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return url


def _unique_id(url: str) -> str:
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return f"{parts.hostname}:{port}"


async def _check(hass, url: str, token: str, verify_ssl: bool) -> str | None:
    """None when the server answers with this token, else the error key."""
    api = KidSafeApi(async_get_clientsession(hass, verify_ssl=verify_ssl), url, token)
    try:
        await api.get_state()
    except KidSafeAuthError:
        return "invalid_auth"
    except KidSafeDisabledError:
        return "api_disabled"
    except KidSafeConnectionError:
        return "cannot_connect"
    return None


class KidSafeConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        user_input = user_input or {}
        if user_input:
            url = _normalise(user_input[CONF_URL])
            if url is None:
                errors[CONF_URL] = "invalid_url"
            else:
                await self.async_set_unique_id(_unique_id(url))
                self._abort_if_unique_id_configured()
                error = await _check(self.hass, url, user_input[CONF_TOKEN].strip(), user_input[CONF_VERIFY_SSL])
                if error:
                    errors["base"] = error
                else:
                    return self.async_create_entry(
                        title=f"KidSafe ({_unique_id(url)})",
                        data={CONF_URL: url, CONF_TOKEN: user_input[CONF_TOKEN].strip(),
                              CONF_VERIFY_SSL: user_input[CONF_VERIFY_SSL]},
                    )
        schema = vol.Schema({
            vol.Required(CONF_URL, default=user_input.get(CONF_URL, "")): str,
            vol.Required(CONF_TOKEN): TOKEN_SELECTOR,
            vol.Required(CONF_VERIFY_SSL, default=user_input.get(CONF_VERIFY_SSL, True)): bool,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        errors: dict[str, str] = {}
        if user_input:
            token = user_input[CONF_TOKEN].strip()
            error = await _check(self.hass, entry.data[CONF_URL], token, entry.data.get(CONF_VERIFY_SSL, True))
            if not error:
                self.hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TOKEN: token})
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=vol.Schema({vol.Required(CONF_TOKEN): TOKEN_SELECTOR}),
            errors=errors, description_placeholders={"url": entry.data[CONF_URL]},
        )
