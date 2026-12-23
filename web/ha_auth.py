"""Token check for the Home Assistant API (/api/ha/). The token is a secret: it is never logged or shown."""

import secrets
import time
from collections import deque

from fastapi import HTTPException, Request

from web.shared import _rate_limit_key

FAIL_LIMIT = 10          # wrong tokens from one client address ...
FAIL_WINDOW_SEC = 300    # ... within this many seconds: that client gets 429
_MAX_TRACKED = 1000      # client addresses remembered at once

_failures: dict[str, deque] = {}
_clock = time.monotonic     # tests replace this


def reset_failures() -> None:
    _failures.clear()


def _recent(key: str) -> deque:
    q = _failures.setdefault(key, deque())
    cutoff = _clock() - FAIL_WINDOW_SEC
    while q and q[0] <= cutoff:
        q.popleft()
    return q


def _remember_failure(key: str) -> None:
    if len(_failures) >= _MAX_TRACKED:
        for k in [k for k in _failures if not _recent(k)]:
            del _failures[k]
        if len(_failures) >= _MAX_TRACKED:
            _failures.pop(next(iter(_failures)))
    _recent(key).append(_clock())


def require_ha(request: Request) -> None:
    """FastAPI dependency: 404 when the API is off, 429 after too many failures, 401 for a bad token."""
    token = getattr(getattr(request.app.state, "web_config", None), "ha_token", "") or ""
    if not token:
        raise HTTPException(status_code=404)
    key = _rate_limit_key(request)
    if len(_recent(key)) >= FAIL_LIMIT:
        raise HTTPException(status_code=429, headers={"Retry-After": str(FAIL_WINDOW_SEC)})
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(supplied.strip().encode(), token.encode()):
        _remember_failure(key)
        raise HTTPException(status_code=401, detail="unauthorized", headers={"WWW-Authenticate": "Bearer"})
