"""Toddler tablet view (ages 2-4) and its parent gate (maths + language problem)."""

import random

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from web import gate
from web.cache import build_catalog
from web.deps import get_child_store
from web.helpers import (VIDEO_ID_RE, base_ctx, get_category_time_info, get_csrf_token, get_schedule_info,
                         get_time_limit_info, resolve_video_category, validate_csrf)
from web.shared import limiter, templates

router = APIRouter()
MAX_TILES = 120      # the home grid scrolls; thumbnails load lazily
SUGGESTIONS = 4


def playable_videos(state, cs) -> tuple[list[dict], bool]:
    """Catalog videos the child may start right now, and whether it is bedtime (nothing may play).

    Videos in a category whose daily budget is used up are left out, so a tap never
    lands on a time's-up page.
    """
    wl = state.wl_config
    time_info = get_time_limit_info(store=cs, wl_cfg=wl)
    schedule = get_schedule_info(store=cs, wl_cfg=wl)
    if (time_info and time_info["exceeded"]) or (schedule and not schedule["allowed"]):
        return [], True
    videos = [v for v in build_catalog(state, profile_id=cs.profile_id) if v.get("video_id")]
    cat_info = get_category_time_info(store=cs, wl_cfg=wl)
    if cat_info:
        spent = {c for c, info in cat_info["categories"].items() if info["exceeded"]}
        if spent:
            videos = [v for v in videos if (v.get("category") or "fun") not in spent]
            if not videos:
                return [], True
    return videos, False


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


@router.get("/toddler", response_class=HTMLResponse)
async def toddler_home(request: Request):
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return RedirectResponse(url="/", status_code=303)
    videos, asleep = playable_videos(request.app.state, get_child_store(request))
    return templates.TemplateResponse(request, "toddler_home.html", {
        **base_ctx(request),
        "videos": videos[:MAX_TILES],
        "asleep": asleep,
        "gate_open": gate.gate_is_open(request.session),
    })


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
    """The toddler player. Only this profile's approved videos play, and only inside the allowed hours and budgets.

    It lives under /toddler/ (the one prefix a locked session may reach); the normal /watch page stays behind the gate.
    """
    profile = _profile(request)
    if not profile or not profile.get("toddler_mode"):
        return RedirectResponse(url="/", status_code=303)
    ok = _playable(request, video_id)
    if not ok:
        return RedirectResponse(url="/toddler", status_code=303)
    cs, video = ok
    videos, _ = playable_videos(request.app.state, cs)
    cs.record_view(video_id)
    request.session["watching"] = video_id
    return templates.TemplateResponse(request, "toddler_watch.html", {
        **base_ctx(request),
        "video": video,
        "time_info": get_time_limit_info(store=cs, wl_cfg=request.app.state.wl_config),
        "suggestions": pick_suggestions(videos, video),
        "profile_id": cs.profile_id,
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
    })


@router.post("/toddler/lock")
async def lock_again(request: Request, csrf_token: str = Form("")):
    if validate_csrf(request, csrf_token):
        gate.close_gate(request.session)
    return RedirectResponse(url="/toddler", status_code=303)
