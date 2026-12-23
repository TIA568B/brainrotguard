"""Toddler tablet view (ages 2-4) and its parent gate (maths + language problem)."""

import random
from urllib.parse import urlparse

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from web import gate
from web.cache import build_catalog, get_profile_cache
from web.deps import get_child_store
from web.helpers import (VIDEO_ID_RE, base_ctx, get_category_time_info, get_csrf_token, get_schedule_info,
                         get_time_limit_info, resolve_setting_web, resolve_video_category, validate_csrf)
from web.shared import limiter, templates
from data import bedtime, playback_stop
from web.bedtime_terms import is_bedtime_video
from i18n import normalize_locale, t
from web.search_terms import SEARCH_TERMS, matches, term_by_id
from youtube.extractor import AVATAR_ALLOWED_HOSTS

router = APIRouter()
MAX_TILES = 120      # the home grid scrolls; thumbnails load lazily
SUGGESTIONS = 4


def bedtime_on(state, cs) -> bool:
    """Is bedtime mode on now (set with /bedtime)? Then only bedtime videos may be shown or played."""
    wl = state.wl_config
    if not state.video_store:
        return False
    start = resolve_setting_web("schedule_start", "", store=cs, wl_cfg=wl)
    return bedtime.is_bedtime(state.video_store, start, wl.timezone if wl else "")


def playable_videos(state, cs, channel: str = "") -> tuple[list[dict], bool]:
    """Catalog videos the child may start right now, and whether it is bedtime (nothing may play).

    Videos in a category whose daily budget is used up are left out, so a tap never
    lands on a time's-up page. With channel, only that channel's videos.
    """
    wl = state.wl_config
    if playback_stop.stopped(state.video_store):     # a parent's /timer went off, or /kill
        return [], True
    time_info = get_time_limit_info(store=cs, wl_cfg=wl)
    schedule = get_schedule_info(store=cs, wl_cfg=wl)
    if (time_info and time_info["exceeded"]) or (schedule and not schedule["allowed"]):
        return [], True
    videos = [v for v in build_catalog(state, channel_filter=channel, profile_id=cs.profile_id)
              if v.get("video_id")]
    if bedtime_on(state, cs):      # every toddler list, search and play goes through here
        videos = [v for v in videos if is_bedtime_video(v)]
        if not videos and not channel:
            return [], True
    cat_info = get_category_time_info(store=cs, wl_cfg=wl)
    if cat_info:
        spent = {c for c, info in cat_info["categories"].items() if info["exceeded"]}
        if spent:
            videos = [v for v in videos if (v.get("category") or "fun") not in spent]
            if not videos and not channel:     # nothing anywhere is left to play today
                return [], True
    return videos, False


def _card(v: dict) -> dict:
    """What the toddler view's script needs to draw one video card."""
    duration = int(v.get("duration") or 0)
    progress = int(v.get("progress_seconds") or 0)
    return {
        "video_id": v["video_id"],
        "title": v.get("title", ""),
        "thumbnail_url": v.get("thumbnail_url") or "",
        "progress_pct": min(100, round(progress * 100 / duration)) if duration and progress else 0,
    }


def _channel_keys(state, profile_id: str) -> dict[str, str]:
    """Allowlisted channels in the profile's channel cache: cache key -> display name."""
    cache = get_profile_cache(state, profile_id)
    names = cache.get("id_to_name", {})
    return {key: names.get(key, key) for key in cache.get("channels", {})}


def _channel_logo(state, profile_id: str, key: str) -> str:
    """The channel's logo URL from the channel cache, or "" (only https on the avatar CDN)."""
    for v in get_profile_cache(state, profile_id).get("channels", {}).get(key) or []:
        url = v.get("channel_avatar") or ""
        if url:
            parts = urlparse(url)
            return url if parts.scheme == "https" and parts.hostname in AVATAR_ALLOWED_HOSTS else ""
    return ""


def pick_suggestions(videos: list[dict], current: dict, n: int = SUGGESTIONS) -> list[dict]:
    """Up to n other videos: two from the same channel when there are any, the rest from elsewhere."""
    pool = [v for v in videos if v.get("video_id") and v["video_id"] != current.get("video_id")]
    same = [v for v in pool if v.get("channel_name") == current.get("channel_name")]
    other = [v for v in pool if v.get("channel_name") != current.get("channel_name")]
    random.shuffle(same)
    random.shuffle(other)
    picks = same[:2] + other[:n - min(2, len(same))]
    picks += same[2:2 + n - len(picks)]
    return picks[:n]


def _profile(request: Request):
    vs = request.app.state.video_store
    child = request.session.get("child_id")
    return vs.get_profile(child) if (vs and child) else None


def _locked(request: Request) -> bool:
    return gate.is_toddler_locked(request.session, _profile(request))


def time_left_for(state, cs, video: dict) -> tuple[bool, int]:
    """(may play now, seconds left in the budget that applies to this video, or -1 for no limit).

    A running /timer counts as a budget: the smaller of the two is returned.
    """
    if playback_stop.stopped(state.video_store):
        return False, 0
    allowed, left = _budget_left(state, cs, video)
    return allowed, playback_stop.tighter(left, playback_stop.seconds_to_stop(state.video_store)) if allowed else 0


def _budget_left(state, cs, video: dict) -> tuple[bool, int]:
    wl = state.wl_config
    schedule = get_schedule_info(store=cs, wl_cfg=wl)
    if schedule and not schedule["allowed"]:
        return False, 0
    cat_info = get_category_time_info(store=cs, wl_cfg=wl)
    if cat_info:
        budget = cat_info["categories"].get(resolve_video_category(video, store=cs), {})
        if budget.get("exceeded"):
            return False, 0
        return True, int(budget["remaining_sec"]) if budget.get("limit_min", 0) > 0 else -1
    time_info = get_time_limit_info(store=cs, wl_cfg=wl)
    if time_info and time_info["exceeded"]:
        return False, 0
    return True, int(time_info["remaining_sec"]) if time_info else -1


@router.get("/toddler", response_class=HTMLResponse)
async def toddler_home(request: Request, v: str = ""):
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return RedirectResponse(url="/", status_code=303)
    # Back on the child's screen means the parent is done: lock the gate again, so the gear asks
    # for the puzzle even if the parent left settings by Home instead of the padlock.
    gate.close_gate(request.session)
    cs = get_child_store(request)
    videos, asleep = playable_videos(request.app.state, cs)
    return templates.TemplateResponse(request, "toddler_home.html", {
        **base_ctx(request),
        "videos": videos[:MAX_TILES],
        "asleep": asleep,
        "player_config": {
            "profileId": cs.profile_id,
            # A /watch link lands here with ?v=: open that video straight away.
            "startVideo": v if (v and not asleep and VIDEO_ID_RE.match(v)) else "",
        },
    })


@router.get("/toddler/shuffle")
async def toddler_shuffle(request: Request, seen: str = ""):
    """A fresh home grid in random order: videos not on screen now (seen) come first."""
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return JSONResponse({"error": "not_found"}, status_code=404)
    cs = get_child_store(request)
    videos, asleep = playable_videos(request.app.state, cs)
    if asleep:
        return JSONResponse({"sleep": True})
    on_screen = {v for v in seen.split(",")[:MAX_TILES] if VIDEO_ID_RE.match(v)}
    fresh = [v for v in videos if v["video_id"] not in on_screen]
    again = [v for v in videos if v["video_id"] in on_screen]
    random.shuffle(fresh)
    random.shuffle(again)
    return JSONResponse({"videos": [_card(v) for v in (fresh + again)[:MAX_TILES]]})


@router.get("/toddler/channels")
async def toddler_channels(request: Request):
    """The child's channels, each with up to 4 thumbnails of what it has to play and its logo."""
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return JSONResponse({"error": "not_found"}, status_code=404)
    state = request.app.state
    cs = get_child_store(request)
    _, asleep = playable_videos(state, cs)
    if asleep:
        return JSONResponse({"sleep": True})
    channels = []
    for key, name in sorted(_channel_keys(state, cs.profile_id).items(), key=lambda kv: kv[1].casefold()):
        videos, _ = playable_videos(state, cs, channel=key)
        if videos:
            channels.append({
                "key": key,
                "name": name,
                "thumbs": [v["thumbnail_url"] for v in videos if v.get("thumbnail_url")][:4],
                "logo": _channel_logo(state, cs.profile_id, key),
            })
    return JSONResponse({"channels": channels})


@router.get("/toddler/channel")
async def toddler_channel(request: Request, c: str = ""):
    """One channel's videos, newest first."""
    profile = _profile(request)
    state = request.app.state
    if not profile or not profile.get("toddler_mode"):
        return JSONResponse({"error": "not_found"}, status_code=404)
    cs = get_child_store(request)
    if c not in _channel_keys(state, cs.profile_id):
        return JSONResponse({"error": "not_found"}, status_code=404)
    videos, asleep = playable_videos(state, cs, channel=c)
    if asleep:
        return JSONResponse({"sleep": True})
    return JSONResponse({"videos": [_card(v) for v in videos[:MAX_TILES]]})


@router.get("/toddler/search")
async def toddler_search(request: Request):
    """The emoji tiles for the toddler search screen. Reads nothing from the catalog and writes nothing."""
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return JSONResponse({"error": "not_found"}, status_code=404)
    _, asleep = playable_videos(request.app.state, get_child_store(request))
    if asleep:
        return JSONResponse({"sleep": True})
    locale = normalize_locale(getattr(request.app.state, "locale", "en"))
    return JSONResponse({"terms": [{"id": s.id, "emoji": s.emoji, "label": t(locale, s.label)}
                                   for s in SEARCH_TERMS]})


@router.get("/toddler/search/videos")
async def toddler_search_videos(request: Request, term: str = Query("", max_length=32)):
    """Approved, playable videos matching one fixed term, newest first. Never requests or searches YouTube."""
    profile = _profile(request)
    found = term_by_id(term)
    if not profile or not profile.get("toddler_mode") or not found:
        return JSONResponse({"error": "not_found"}, status_code=404)
    videos, asleep = playable_videos(request.app.state, get_child_store(request))
    if asleep:
        return JSONResponse({"sleep": True})
    hits = sorted((v for v in videos if matches(found, v)), key=lambda v: v.get("timestamp") or 0, reverse=True)
    return JSONResponse({"videos": [_card(v) for v in hits[:MAX_TILES]]})


def _approved(request: Request, cs) -> list[dict]:
    """The profile's approved videos (what the home shows). Nothing else is ever offered."""
    videos = [v for v in build_catalog(request.app.state, profile_id=cs.profile_id) if v.get("video_id")]
    if bedtime_on(request.app.state, cs):
        videos = [v for v in videos if is_bedtime_video(v)]
    return videos


def _playable(request: Request, video_id: str):
    """(child_store, video row, seconds left or -1) when this toddler profile may play `video_id` now, else None.

    Only this profile's approved videos (what the home shows) qualify; nothing is looked up on YouTube here.
    """
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode") or not VIDEO_ID_RE.match(video_id):
        return None
    cs = get_child_store(request)
    entry = next((v for v in _approved(request, cs) if v["video_id"] == video_id), None)
    if not entry:
        return None
    video = cs.get_video(video_id)
    if not video:   # approved through an allowed channel feed but not stored yet (as /watch does)
        cs.add_video(video_id=video_id, title=entry.get("title") or "", channel_name=entry.get("channel_name") or "",
                     thumbnail_url=entry.get("thumbnail_url"), duration=entry.get("duration"),
                     channel_id=entry.get("channel_id"), is_short=bool(entry.get("is_short")))
        cs.update_status(video_id, "approved")
        video = cs.get_video(video_id)
    if not video or video["status"] != "approved":
        return None
    allowed, remaining = time_left_for(request.app.state, cs, video)
    return (cs, video, remaining) if allowed else None


@router.get("/toddler/play/{video_id}")
async def toddler_play(request: Request, video_id: str):
    """Start a video in the toddler player: checks it may play now and makes it the video being watched.

    The player is already loading the video when this is called, so a refusal stops it.
    Lives under /toddler/ (the one prefix a locked session may reach); /watch stays behind the gate.
    """
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode") or not VIDEO_ID_RE.match(video_id):
        return JSONResponse({"ok": False, "reason": "not_found"}, status_code=404)
    ok = _playable(request, video_id)
    if not ok:
        state = request.app.state
        cs = get_child_store(request)
        # Sleep (hours/budget) differs from "not yours": the player shows bedtime for the first.
        sleeping = playable_videos(state, cs)[1]
        return JSONResponse({"ok": False, "reason": "sleep" if sleeping else "not_found"},
                            status_code=403 if sleeping else 404)
    cs, video, remaining = ok
    videos, _ = playable_videos(request.app.state, cs)
    cs.record_view(video_id)
    request.session["watching"] = video_id      # the heartbeat only counts this video
    return JSONResponse({
        "ok": True,
        "video_id": video_id,
        "remaining_sec": remaining,
        "suggestions": [
            {"video_id": s["video_id"], "title": s.get("title", ""), "thumbnail_url": s.get("thumbnail_url") or ""}
            for s in pick_suggestions(videos, video)
        ],
    })


def _render_gate(request: Request, profile: dict, *, wrong: bool = False, status: int = 200):
    """Show the current gate step, creating a challenge if the session has none."""
    level = gate.effective_level(profile.get("gate_level"))
    step = request.session.get("gate_step") or "math"
    cid, view = gate.new_challenge(profile["id"], step, level, replace_id=request.session.get("gate_cid", ""))
    request.session["gate_step"] = step
    request.session["gate_cid"] = cid
    return templates.TemplateResponse(request, "toddler_gate.html", {
        **base_ctx(request),
        "csrf_token": get_csrf_token(request),
        "step": step,
        "challenge": view,
        "cid": cid,
        "wrong": wrong,
        "locked_out": 0,
    }, status_code=status)


def _render_lockout(request: Request, seconds: int):
    return templates.TemplateResponse(request, "toddler_gate.html", {
        **base_ctx(request), "csrf_token": "", "step": "", "challenge": None, "cid": "",
        "wrong": False, "locked_out": seconds,
    }, status_code=429, headers={"Retry-After": str(seconds)})


@router.get("/toddler/gate", response_class=HTMLResponse)
async def gate_page(request: Request):
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return RedirectResponse(url="/", status_code=303)
    if gate.gate_is_open(request.session):
        return RedirectResponse(url="/toddler/settings", status_code=303)
    wait = gate.is_locked_out(profile["id"])
    if wait:
        return _render_lockout(request, wait)
    request.session["gate_step"] = "math"   # a fresh visit always starts with the maths problem
    return _render_gate(request, profile)


@router.post("/toddler/gate")
@limiter.limit("30/minute")
async def gate_submit(request: Request, choice: str = Form("", max_length=16),
                      cid: str = Form("", max_length=64), csrf_token: str = Form("")):
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return RedirectResponse(url="/", status_code=303)
    if not validate_csrf(request, csrf_token):
        return RedirectResponse(url="/toddler/gate", status_code=303)
    wait = gate.is_locked_out(profile["id"])
    if wait:
        return _render_lockout(request, wait)
    step = request.session.get("gate_step") or "math"
    if cid != request.session.get("gate_cid") or not gate.check_answer(cid, profile["id"], step, choice):
        gate.record_failure(profile["id"])
        request.session["gate_step"] = "math"       # any mistake restarts from the maths problem
        wait = gate.is_locked_out(profile["id"])
        if wait:
            request.session.pop("gate_cid", None)
            return _render_lockout(request, wait)
        return _render_gate(request, profile, wrong=True)
    if step == "math":
        request.session["gate_step"] = "lang"
        return _render_gate(request, profile)
    gate.open_gate(request.session)
    return RedirectResponse(url="/toddler/settings", status_code=303)


@router.get("/toddler/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return RedirectResponse(url="/", status_code=303)
    if not gate.gate_is_open(request.session):
        return RedirectResponse(url="/toddler/gate", status_code=303)
    return templates.TemplateResponse(request, "toddler_settings.html", {
        **base_ctx(request),
        "csrf_token": get_csrf_token(request),
        "level": gate.effective_level(profile.get("gate_level")),
        "max_level": gate.MAX_LEVEL,
        "profile_name": profile.get("display_name") or "",
    })


@router.post("/toddler/lock")
async def lock_again(request: Request, csrf_token: str = Form("")):
    if validate_csrf(request, csrf_token):
        gate.close_gate(request.session)
    return RedirectResponse(url="/toddler", status_code=303)
