"""HTTP middleware: security headers + PIN-based profile authentication."""

import logging
import secrets
import time

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from data import playback_stop
from web.gate import is_toddler_locked

logger = logging.getLogger(__name__)

# A locked toddler session may only reach these. Everything else (the normal /watch page included)
# goes to the parent gate. /toddler/ covers the toddler player and its endpoints.
_TODDLER_ALLOWED = ("/toddler/", "/static/", "/api/watch-heartbeat", "/api/player/sync", "/api/status/",
                    "/api/yt-iframe-api.js", "/api/yt-widget-api.js")

# API paths safe to access without PIN auth
_API_AUTH_EXEMPT = ("/api/status/", "/api/yt-iframe-api.js", "/api/yt-widget-api.js")
_ROOT_AUTH_EXEMPT = ("/manifest.webmanifest", "/service-worker.js")


# The toddler view's JSON endpoints (GET), which its script reads for "sleep".
_TODDLER_JSON = ("/toddler/play/", "/toddler/channels", "/toddler/channel", "/toddler/shuffle", "/toddler/now",
                 "/toddler/search")


def _is_toddler_json(path: str) -> bool:
    return path.startswith(_TODDLER_JSON)


def build_csp(nonce: str) -> str:
    """CSP with no 'unsafe-inline': scripts need the per-request nonce, styles come from files."""
    return (
        "default-src 'self'; "
        "manifest-src 'self'; "
        f"script-src 'self' 'nonce-{nonce}'; "
        "style-src 'self'; "
        "img-src 'self' https://i.ytimg.com https://i1.ytimg.com https://i2.ytimg.com "
        "https://i3.ytimg.com https://i4.ytimg.com https://i9.ytimg.com https://img.youtube.com "
        "https://yt3.googleusercontent.com https://yt3.ggpht.com; "
        "frame-src https://www.youtube.com https://www.youtube-nocookie.com; "
        "connect-src 'self'; "
        "media-src https://*.googlevideo.com; "
        "worker-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses."""

    async def dispatch(self, request: Request, call_next) -> Response:
        nonce = secrets.token_urlsafe(16)
        request.state.csp_nonce = nonce
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = build_csp(nonce)
        return response


class PinAuthMiddleware(BaseHTTPMiddleware):
    """Require profile-based authentication when any profile has a PIN."""

    def __init__(self, app, pin: str = ""):
        super().__init__(app)
        self.pin = pin  # legacy single-PIN (used for backwards compat check)

    def _toddler_block(self, request: Request) -> Response | None:
        """Send a locked toddler session to the parent gate for every page outside the toddler view."""
        path = request.url.path
        if path in _ROOT_AUTH_EXEMPT or path == "/toddler" or path.startswith(_TODDLER_ALLOWED):
            return None
        vs = getattr(request.app.state, "video_store", None)
        child = request.session.get("child_id")
        if not vs or not child:
            return None
        if not is_toddler_locked(request.session, vs.get_profile(child)):
            return None
        if path.startswith("/api/"):
            return JSONResponse({"error": "locked"}, status_code=403)
        if path == "/":     # the app icon / start URL lands on the toddler home, not on the gate
            return RedirectResponse(url="/toddler", status_code=303)
        return RedirectResponse(url="/toddler/gate", status_code=303)

    def _pause_block(self, request: Request) -> Response | None:
        """While a parent's /kill is on, every page shows a sleep screen and every API refuses."""
        path = request.url.path
        if path.startswith("/static/") or path in _ROOT_AUTH_EXEMPT:
            return None
        vs = getattr(request.app.state, "video_store", None)
        until = playback_stop.paused_until(vs) if vs else 0
        if not until:
            return None
        retry = str(max(1, int(until - time.time())))
        if path.startswith("/api/") or (path.startswith("/toddler/") and request.method != "GET") \
                or "application/json" in request.headers.get("accept", "") or _is_toddler_json(path):
            # 403 stops both players (they treat it as time's up); "sleep" makes the toddler views show bedtime.
            return JSONResponse({"error": "paused", "ok": False, "reason": "sleep", "sleep": True},
                                status_code=403, headers={"Retry-After": retry})
        from web.shared import templates
        tz = getattr(getattr(request.app.state, "wl_config", None), "timezone", "") or ""
        return templates.TemplateResponse(request, "paused.html", {
            "back_at": playback_stop.clock(until, tz),
            "refresh_in": min(int(retry), 60),
        }, status_code=503, headers={"Retry-After": retry})

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.url.path.startswith("/api/ha/"):
            # Home Assistant has its own bearer token (web/ha_auth.py): no profile session, no PIN,
            # and it must work while /kill is on so HA can read the state and turn the app back on.
            return await call_next(request)
        paused = self._pause_block(request)
        if paused:
            return paused
        blocked = self._toddler_block(request)
        if blocked:
            return blocked
        # Allow unauthenticated access to login, static assets, and specific read-only APIs
        if request.url.path.startswith(("/login", "/static")):
            return await call_next(request)
        if request.url.path in _ROOT_AUTH_EXEMPT:
            return await call_next(request)
        if request.url.path.startswith(_API_AUTH_EXEMPT):
            return await call_next(request)

        # Profile-based auth: check if child_id is in session
        if request.session.get("child_id"):
            return await call_next(request)

        # Auto-login: if only one profile and it has no PIN, set session directly
        vs = getattr(request.app.state, "video_store", None)
        profiles = []
        if vs:
            profiles = vs.get_profiles()
            if len(profiles) == 1 and not profiles[0]["pin"]:
                request.session["child_id"] = profiles[0]["id"]
                request.session["child_name"] = profiles[0]["display_name"]
                request.session["avatar_icon"] = profiles[0].get("avatar_icon") or ""
                request.session["avatar_color"] = profiles[0].get("avatar_color") or ""
                blocked = self._toddler_block(request)
                return blocked or await call_next(request)
            if not profiles:
                # No profiles at all — shouldn't happen after bootstrap, but handle gracefully
                return await call_next(request)

        # Legacy: if no profiles exist but PIN auth is disabled
        if not self.pin and (not vs or not profiles):
            return await call_next(request)

        # Return JSON 401 for API endpoints instead of redirect
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return RedirectResponse(url="/login", status_code=303)
