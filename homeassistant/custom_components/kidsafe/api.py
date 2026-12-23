"""Thin client for the KidSafe /api/ha/ API. No extra packages: it uses HA's own aiohttp session."""

from __future__ import annotations

from typing import Any

import aiohttp

from .const import REQUEST_TIMEOUT_SEC


class KidSafeError(Exception):
    """Base class for everything this client raises."""


class KidSafeAuthError(KidSafeError):
    """The server refused the token (401)."""


class KidSafeConnectionError(KidSafeError):
    """The server could not be reached, or answered something unexpected."""


class KidSafeDisabledError(KidSafeConnectionError):
    """The server answered 404: the HA API is off because no token is set there."""


class KidSafeCommandError(KidSafeError):
    """The server refused a command. `reason` is its word for why (idle, killed, nothing_playable, ...)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class KidSafeApi:
    def __init__(self, session: aiohttp.ClientSession, url: str, token: str) -> None:
        self._session = session
        self._base = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}

    async def _request(self, method: str, path: str, **kwargs: Any) -> tuple[int, Any]:
        try:
            async with self._session.request(
                method, f"{self._base}{path}", headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SEC), **kwargs,
            ) as resp:
                try:
                    body = await resp.json(content_type=None)
                except (aiohttp.ContentTypeError, ValueError):
                    body = None
                return resp.status, body
        except (aiohttp.ClientError, TimeoutError) as err:
            raise KidSafeConnectionError(str(err) or type(err).__name__) from err

    async def get_state(self) -> dict[str, Any]:
        status, body = await self._request("GET", "/api/ha/state")
        if status == 401:
            raise KidSafeAuthError
        if status == 404:
            raise KidSafeDisabledError
        if status != 200 or not isinstance(body, dict) or "profiles" not in body:
            raise KidSafeConnectionError(f"unexpected answer ({status})")
        return body

    async def command(self, command: str, profile: str | None = None, minutes: int | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"command": command}
        if profile is not None:
            payload["profile"] = profile
        if minutes is not None:
            payload["minutes"] = minutes
        status, body = await self._request("POST", "/api/ha/command", json=payload)
        if status == 200 and isinstance(body, dict):
            return body
        if status == 401:
            raise KidSafeAuthError
        if status in (404, 409, 504) and isinstance(body, dict) and body.get("reason"):
            raise KidSafeCommandError(str(body["reason"]))
        if status == 422:
            raise KidSafeCommandError("invalid_value")
        if status == 429:
            raise KidSafeCommandError("rate_limited")
        raise KidSafeConnectionError(f"unexpected answer ({status})")
