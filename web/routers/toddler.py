"""Toddler tablet view (ages 2-4) and its parent gate (maths + language problem)."""

import random

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from web import gate
from web.cache import build_catalog
from web.deps import get_child_store
from web.helpers import base_ctx, get_csrf_token, get_time_limit_info, get_schedule_info, validate_csrf
from web.shared import limiter, templates

router = APIRouter()
PAGE_SIZE = 8       # tiles per page: 4 columns x 2 rows landscape, 2 x 4 portrait
MAX_PAGES = 6       # the home screen never shows more than this many pages
_SEED_MAX = 2**31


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
