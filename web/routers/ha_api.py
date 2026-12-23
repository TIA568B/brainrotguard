"""Home Assistant API: what the players are doing, and a few commands. Bearer token only (web/ha_auth.py).

Nothing here is reachable with a child's session, and nothing returns a PIN, avatar, search
history or approval detail. The timer and /kill are global, as in chat.
"""

import asyncio
import logging
import random
import time
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from data import bedtime, playback_stop
from data.child_store import ChildStore
from data.player_state import NotDeliverable
from utils import add_bonus_minutes, get_day_utc_bounds, get_today_str
from web.ha_auth import require_ha
from web.helpers import (get_category_time_info, get_time_limit_info, resolve_video_category)
from web.playback import bedtime_on, playable_videos
from web.shared import limiter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ha", dependencies=[Depends(require_ha)])

API_VERSION = 1
ACK_WAIT_SEC = 4
NO_STORE = {"Cache-Control": "no-store"}


def _iso(epoch: float | None) -> str | None:
    if not epoch:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _none_if_unlimited(sec: int | None) -> int | None:
    return None if sec is None or sec < 0 else int(sec)


def _tz(state) -> str:
    wl = state.wl_config
    return wl.timezone if wl else ""


def _profile_state(state, p: dict, now: float, killed: bool) -> dict:
    vs, wl = state.video_store, state.wl_config
    cs = ChildStore(vs, p["id"])
    view = state.players.view(p["id"], now)
    status = "closed" if killed else view.status
    out = {
        "id": p["id"], "name": p["display_name"], "toddler": bool(p.get("toddler_mode")),
        "state": status,
        "reported_at": _iso(view.record.reported_at) if view.record and status in ("playing", "paused") else None,
        "video": None, "position_seconds": None,
        "session_seconds": None if killed else view.session_seconds,
        "session_started_at": None if killed else _iso(view.session_started_at),
    }
    video = None
    if status in ("playing", "paused") and view.record:
        video = cs.get_video(view.record.video_id)
        if video:
            thumb = video.get("thumbnail_url") or ""
            out["video"] = {
                "video_id": video["video_id"], "title": video.get("title", ""),
                "channel": video.get("channel_name", ""),
                "thumbnail_url": thumb if thumb.startswith("https://") else None,
                "duration_seconds": int(video.get("duration") or view.record.duration or 0),
            }
            out["position_seconds"] = view.record.position
    tz = _tz(state)
    today = get_today_str(tz)
    out["today_seconds"] = int(round(cs.get_daily_watch_minutes(today, utc_bounds=get_day_utc_bounds(today, tz)) * 60))
    time_info = get_time_limit_info(store=cs, wl_cfg=wl)
    cat_info = get_category_time_info(store=cs, wl_cfg=wl)
    cats = (cat_info or {}).get("categories", {})
    budget = time_info["remaining_sec"] if time_info else -1
    if video and cats:
        info = cats.get(resolve_video_category(video, cs))
        if info and info["remaining_sec"] >= 0:
            budget = info["remaining_sec"]
    left = playback_stop.tighter(budget, playback_stop.seconds_to_stop(vs, now))
    if playback_stop.timer_state(vs, now)[0] == "done":
        left = 0
    out["remaining_seconds"] = _none_if_unlimited(left)
    for cat in ("edu", "fun"):
        out[f"{cat}_remaining_seconds"] = _none_if_unlimited(cats.get(cat, {}).get("remaining_sec"))
    return out


@router.get("/state")
@limiter.limit("120/minute")
async def ha_state(request: Request):
    state = request.app.state
    vs = state.video_store
    now = time.time()
    profiles = vs.get_profiles()
    killed_until = playback_stop.paused_until(vs, now)
    timer, timer_at = playback_stop.timer_state(vs, now)
    first = ChildStore(vs, profiles[0]["id"]) if profiles else None
    body = {
        "api_version": API_VERSION,
        "server_time": _iso(now),
        "killed": bool(killed_until), "killed_until": _iso(killed_until),
        "timer": timer, "timer_ends_at": _iso(timer_at) if timer == "running" else None,
        "pending_count": sum(len(vs.get_pending(p["id"])) for p in profiles),
        "bedtime_mode": bool(first and bedtime_on(state, first)),
        "bedtime_time": bedtime.get_bedtime(vs),
        "profiles": [_profile_state(state, p, now, bool(killed_until)) for p in profiles],
    }
    return JSONResponse(body, headers=NO_STORE)


class HaCommand(BaseModel):
    command: Literal["pause", "play", "skip_random", "timer", "timer_cancel",
                     "kill", "kill_off", "bonus_minutes"]
    profile: str | None = Field(None, max_length=64)
    minutes: int | None = Field(None, ge=1, le=1440)


def _refuse(status: int, reason: str) -> JSONResponse:
    return JSONResponse({"ok": False, "reason": reason}, status_code=status, headers=NO_STORE)


def _pick_profile(vs, wanted: str | None) -> str | None:
    """The profile id, or None when it is unknown or must be named (more than one profile)."""
    ids = [p["id"] for p in vs.get_profiles()]
    if wanted:
        return wanted if wanted in ids else None
    return ids[0] if len(ids) == 1 else None


async def _deliver(state, profile: str, kind: str, video_id: str = "") -> JSONResponse:
    registry = state.players
    try:
        cmd = registry.queue(profile, kind, video_id)
    except NotDeliverable:
        return _refuse(409, "idle")
    try:
        await asyncio.wait_for(cmd.delivered.wait(), ACK_WAIT_SEC)
    except asyncio.TimeoutError:
        if registry.commands.get(profile) is cmd:
            del registry.commands[profile]
        return _refuse(504, "not_delivered")
    return JSONResponse({"ok": True, "video_id": video_id or None}, headers=NO_STORE)


@router.post("/command")
@limiter.limit("120/minute")
async def ha_command(request: Request, body: HaCommand):
    state = request.app.state
    vs = state.video_store
    name, minutes = body.command, body.minutes
    needs_profile = name in ("pause", "play", "skip_random", "bonus_minutes")
    profile = None
    if needs_profile:
        profile = _pick_profile(vs, body.profile)
        if profile is None:
            if body.profile is None and len(vs.get_profiles()) > 1:
                raise HTTPException(status_code=422, detail="profile")
            return _refuse(404, "unknown_profile")
    logger.info("ha command=%s profile=%s", name, profile or "-")

    if name in ("pause", "play", "skip_random"):
        if playback_stop.paused_until(vs):
            return _refuse(409, "killed")
        if state.players.view(profile).status == "idle":
            return _refuse(409, "idle")
        if name != "skip_random":
            return await _deliver(state, profile, name)
        videos, _ = playable_videos(state, ChildStore(vs, profile))
        current = state.players.view(profile).record
        choices = [v["video_id"] for v in videos if not current or v["video_id"] != current.video_id]
        if not choices:
            return _refuse(409, "nothing_playable")
        return await _deliver(state, profile, "skip", random.choice(choices))

    if name == "timer":
        if minutes is None:
            raise HTTPException(status_code=422, detail="minutes")
        at = playback_stop.set_timer(vs, minutes * 60, _tz(state))
        return JSONResponse({"ok": True, "timer_ends_at": _iso(at)}, headers=NO_STORE)
    if name == "timer_cancel":
        playback_stop.clear_timer(vs)
        return JSONResponse({"ok": True}, headers=NO_STORE)
    if name == "kill":
        seconds = (minutes * 60) if minutes else playback_stop.KILL_DEFAULT_SEC
        until = playback_stop.set_pause(vs, seconds)
        return JSONResponse({"ok": True, "killed_until": _iso(until)}, headers=NO_STORE)
    if name == "kill_off":
        playback_stop.clear_pause(vs)
        return JSONResponse({"ok": True}, headers=NO_STORE)
    # bonus_minutes: the same limits as /time add
    if minutes is None or minutes > 480:
        raise HTTPException(status_code=422, detail="minutes")
    cs = ChildStore(vs, profile)
    total = add_bonus_minutes(cs, minutes, get_today_str(_tz(state)))
    return JSONResponse({"ok": True, "bonus_minutes_today": total}, headers=NO_STORE)
