"""Toddler tablet view (ages 2-4) and its parent gate (maths + language problem)."""

import random

from fastapi import APIRouter, Form, Header, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from web import gate
from web.cache import build_catalog
from web.deps import get_child_store
from web.helpers import (VIDEO_ID_RE, base_ctx, get_csrf_token, get_time_limit_info, get_schedule_info,
                         get_category_time_info, resolve_video_category, validate_csrf)
from web.shared import limiter, templates

router = APIRouter()
PAGE_SIZE = 8       # tiles per page: 4 columns x 2 rows landscape, 2 x 4 portrait
MAX_PAGES = 6       # the home screen never shows more than this many pages
END_SCREEN_SIZE = 6   # videos offered when playback ends
_SEED_MAX = 2**31
_rng = random.SystemRandom()  # nosec B311 - tests replace this to fix the end-screen pick


def _new_seed() -> int:
    """A fresh shuffle seed per load. Tests replace this to get a fixed order."""
    return random.SystemRandom().randrange(_SEED_MAX)  # nosec B311


def shuffled_pages(videos: list, seed: int) -> list[list]:
    """Shuffle with `seed`, cap at MAX_PAGES x PAGE_SIZE, split into pages. Empty list if no videos."""
    order = list(videos)
    random.Random(seed).shuffle(order)  # nosec B311 - display order only
    order = order[:MAX_PAGES * PAGE_SIZE]
    return [order[i:i + PAGE_SIZE] for i in range(0, len(order), PAGE_SIZE)]


def _profile(request: Request):
    vs = request.app.state.video_store
    child = request.session.get("child_id")
    return vs.get_profile(child) if (vs and child) else None


def _locked(request: Request) -> bool:
    return gate.is_toddler_locked(request.session, _profile(request))


@router.get("/toddler", response_class=HTMLResponse)
async def toddler_home(request: Request, page: int = 0, seed: int | None = None):
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return RedirectResponse(url="/", status_code=303)
    state = request.app.state
    cs = get_child_store(request)
    videos = [v for v in build_catalog(state, profile_id=cs.profile_id) if v.get("video_id")]
    # A load without a seed gets a new random order. The seed in the arrow links keeps that order
    # when JavaScript is off and the child moves to another page.
    if seed is None or not 0 <= seed < _SEED_MAX:
        seed = _new_seed()
    pages = shuffled_pages(videos, seed)
    page = max(0, min(page, max(len(pages) - 1, 0)))
    time_info = get_time_limit_info(store=cs, wl_cfg=state.wl_config)
    schedule = get_schedule_info(store=cs, wl_cfg=state.wl_config)
    asleep = bool((time_info and time_info["exceeded"]) or (schedule and not schedule["allowed"]))
    return templates.TemplateResponse(request, "toddler_home.html", {
        **base_ctx(request),
        "pages": [] if asleep else pages,
        "asleep": asleep,
        "page": page,
        "seed": seed,
        "gate_open": gate.gate_is_open(request.session),
        **_player_ctx(request),
    })


def _player_ctx(request: Request) -> dict:
    return {"csrf_token": get_csrf_token(request), "autoplay_id": ""}


def _approved(request: Request, cs) -> list[dict]:
    """The profile's approved videos (what the home shows). Nothing else is ever offered."""
    return [v for v in build_catalog(request.app.state, profile_id=cs.profile_id) if v.get("video_id")]


def _may_play_now(request: Request, cs, video: dict) -> bool:
    """Same limits as the normal watch page: category or daily time budget, and allowed hours."""
    wl_cfg = request.app.state.wl_config
    cat_info = get_category_time_info(store=cs, wl_cfg=wl_cfg)
    if cat_info:
        if cat_info["categories"].get(resolve_video_category(video, store=cs), {}).get("exceeded"):
            return False
    else:
        ti = get_time_limit_info(store=cs, wl_cfg=wl_cfg)
        if ti and ti["exceeded"]:
            return False
    sched = get_schedule_info(store=cs, wl_cfg=wl_cfg)
    return not (sched and not sched["allowed"])


def _playable(request: Request, video_id: str):
    """(child_store, video row) when this toddler profile may play `video_id` now, else None."""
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
    if not video or video["status"] != "approved" or not _may_play_now(request, cs, video):
        return None
    return cs, video


@router.get("/toddler/play/{video_id}", response_class=HTMLResponse)
async def toddler_play(request: Request, video_id: str):
    """Full-screen toddler player as a page (deep link, reload, no-JS fallback). The home opens it as an overlay."""
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return RedirectResponse(url="/", status_code=303)
    ok = _playable(request, video_id)
    if not ok:
        return RedirectResponse(url="/toddler", status_code=303)
    cs, video = ok
    cs.record_view(video_id)
    request.session["watching"] = video_id
    return templates.TemplateResponse(request, "toddler_play.html", {
        **base_ctx(request), **_player_ctx(request), "autoplay_id": video_id,
    })


@router.post("/toddler/api/play/{video_id}")
async def toddler_play_register(request: Request, video_id: str, x_csrf_token: str = Header("")):
    """The overlay calls this when a tile is tapped: checks limits, counts the view, lets heartbeats through."""
    if not validate_csrf(request, x_csrf_token):
        return JSONResponse({"error": "csrf"}, status_code=403)
    ok = _playable(request, video_id)
    if not ok:
        return JSONResponse({"error": "not_allowed"}, status_code=403)
    ok[0].record_view(video_id)
    request.session["watching"] = video_id
    return JSONResponse({"ok": True})


@router.get("/toddler/api/next/{video_id}")
async def toddler_next(request: Request, video_id: str):
    """Six other approved videos for the end screen: random each call, never `video_id`."""
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode") or not VIDEO_ID_RE.match(video_id):
        return JSONResponse({"error": "not_allowed"}, status_code=403)
    cs = get_child_store(request)
    others = [v for v in _approved(request, cs) if v["video_id"] != video_id]
    pick = _rng.sample(others, min(END_SCREEN_SIZE, len(others)))
    return JSONResponse({"videos": [
        {"video_id": v["video_id"], "thumbnail_url": v.get("thumbnail_url") or "", "title": v.get("title") or ""}
        for v in pick]})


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
    })


@router.post("/toddler/lock")
async def lock_again(request: Request, csrf_token: str = Form("")):
    if validate_csrf(request, csrf_token):
        gate.close_gate(request.session)
    return RedirectResponse(url="/toddler", status_code=303)
