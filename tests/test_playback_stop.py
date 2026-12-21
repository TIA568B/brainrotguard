"""/timer and /kill: the parent stops playback after a while, or closes the front end for a while."""

import asyncio
import re
import time
from types import SimpleNamespace

import pytest

from bot.core import BrainRotGuardBot
from config import AppConfig, Config
from data import playback_stop as ps
from data.video_store import VideoStore
from tests.test_toddler import _fill
from tests.test_web_integration import AppClient, _create_test_app, _login
from web.middleware import SecurityHeadersMiddleware
from web.routers.toddler import router as toddler_router

ADMIN = "-100123456"


@pytest.fixture
def store(tmp_path):
    s = VideoStore(db_path=str(tmp_path / "t.db"))
    s.create_profile("kid", "Kid", pin="1234")
    s.set_toddler_mode("kid", True)
    yield s
    s.close()


# --- parsing and state ---

@pytest.mark.parametrize("text,sec", [("5m", 300), ("5", 300), ("90s", 90), ("1h", 3600), ("1h30m", 5400),
                                      ("10min", 600), (" 2H ", 7200)])
def test_parse_duration(text, sec):
    assert ps.parse_duration(text) == sec


@pytest.mark.parametrize("text", ["", "0", "abc", "5x", "25h", "-5m", "m"])
def test_parse_duration_rejects(text):
    assert ps.parse_duration(text) is None


def test_timer_runs_then_stops_until_midnight(store):
    now = 1_700_000_000.0
    at = ps.set_timer(store, 300, "UTC", now=now)
    assert ps.timer_state(store, now)[0] == "running"
    assert ps.seconds_to_stop(store, now) == 300
    assert not ps.stopped(store, now)
    assert ps.stopped(store, at + 1)
    state, until = ps.timer_state(store, at + 1)
    assert state == "done" and until % 86400 == 0          # next UTC midnight
    assert not ps.stopped(store, until + 1)                 # a new day: lifted by itself
    ps.set_timer(store, 60, now=now)
    ps.clear_timer(store)
    assert ps.timer_state(store, now + 120)[0] == "none"


def test_pause_window(store):
    now = 1_700_000_000.0
    until = ps.set_pause(store, 1800, now=now)
    assert ps.paused_until(store, now) == until and ps.stopped(store, now)
    assert not ps.stopped(store, until + 1)
    ps.set_pause(store, 1800, now=now)
    ps.clear_pause(store)
    assert not ps.stopped(store, now)


def test_tighter():
    assert ps.tighter(-1, -1) == -1 and ps.tighter(-1, 5) == 5 and ps.tighter(9, -1) == 9 and ps.tighter(9, 5) == 5


# --- bot commands ---

def _bot(store):
    store.create_profile("default", "Default")
    bot = BrainRotGuardBot(admin_chat_id=ADMIN, video_store=store, config=Config(app=AppConfig(locale="en")))
    bot._app = SimpleNamespace(bot=None)
    return bot


def _run(bot, cmd, *args, user=ADMIN):
    msg = SimpleNamespace(replies=[])

    async def reply_text(text, **_kw):
        msg.replies.append(text)
    msg.reply_text = reply_text
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=user), effective_user=SimpleNamespace(id=user),
                             effective_message=msg, message=msg, callback_query=None)
    asyncio.run(getattr(bot, BrainRotGuardBot._COMMANDS[cmd])(update, SimpleNamespace(args=list(args))))
    return msg.replies


def test_timer_command(store):
    bot = _bot(store)
    assert "No timer" in _run(bot, "timer")[0]
    r = _run(bot, "timer", "5m")[0]
    assert r.startswith("Videos stop in 5 min, at ") and "/timer off" in r
    assert 295 <= ps.seconds_to_stop(store) <= 300
    assert "Videos stop at" in _run(bot, "timer")[0]
    assert "Use a time like" in _run(bot, "timer", "soon")[0]
    assert _run(bot, "timer", "off")[0].startswith("Timer cleared")
    assert ps.seconds_to_stop(store) == -1


def test_kill_command(store):
    bot = _bot(store)
    r = _run(bot, "kill")[0]
    assert "for 30 min" in r and "/kill off" in r
    assert 1790 < ps.paused_until(store) - time.time() <= 1800
    assert "closed until" in _run(bot, "kill", "status")[0]
    _run(bot, "kill", "10m")
    assert ps.paused_until(store) - time.time() <= 600
    assert _run(bot, "kill", "off")[0] == "The app is open again."
    assert not ps.paused_until(store)


def test_commands_need_admin(store):
    bot = _bot(store)
    _run(bot, "kill", user="999")
    _run(bot, "timer", "5m", user="999")
    assert not ps.paused_until(store) and ps.seconds_to_stop(store) == -1


# --- web ---

def _web(store):
    app = _create_test_app(store)
    app.include_router(toddler_router)
    app.add_middleware(SecurityHeadersMiddleware)
    c = AppClient(app)
    _login(c)
    return c


def test_kill_closes_pages_and_apis(store):
    _fill(store, 3)
    c = _web(store)
    ps.set_pause(store, 600)
    r = c.get("/toddler")
    assert r.status_code == 503 and "Videos are off. Back at" in r.text and 'http-equiv="refresh"' in r.text
    assert int(r.headers["Retry-After"]) <= 600
    assert c.get("/").status_code == 503
    hb = c.post("/api/watch-heartbeat", json={"video_id": "vid00000000", "seconds": 5})
    assert hb.status_code == 403 and hb.json()["error"] == "paused"
    play = c.get("/toddler/play/vid00000000", headers={"Accept": "application/json"})
    assert play.status_code == 403 and play.json()["reason"] == "sleep"
    assert c.get("/toddler/channels").json()["sleep"] is True
    assert c.get("/static/toddler.css").status_code == 200
    ps.clear_pause(store)
    assert c.get("/toddler").status_code == 200


def test_timer_counts_down_then_toddler_sleeps(store):
    _fill(store, 3)
    c = _web(store)
    ps.set_timer(store, 120)
    play = c.get("/toddler/play/vid00000000").json()
    assert play["ok"] and 115 <= play["remaining_sec"] <= 120      # no daily limit: the timer is the budget
    hb = c.post("/api/watch-heartbeat", json={"video_id": "vid00000000", "seconds": 5})
    assert 115 <= hb.json()["remaining"] <= 120
    ps.set_timer(store, 120, now=time.time() - 200)                 # it went off a minute ago
    assert 'class="tsleep"' in c.get("/toddler").text
    assert c.get("/toddler/play/vid00000001").json()["reason"] == "sleep"
    assert c.get("/toddler/shuffle").json() == {"sleep": True}
    ps.clear_timer(store)
    assert c.get("/toddler/play/vid00000001").json()["ok"]


def test_timer_stops_the_regular_watch_page(store):
    store.set_toddler_mode("kid", False)
    _fill(store, 2)
    c = _web(store)
    ps.set_timer(store, 300)
    page = c.get("/watch/vid00000000").text
    assert re.search(r"var stopIn = 29\d;|var stopIn = 300;", page)
    ps.set_timer(store, 60, now=time.time() - 120)
    assert "up for today" in c.get("/watch/vid00000000").text
    hb = c.post("/api/watch-heartbeat", json={"video_id": "vid00000000", "seconds": 5})
    assert hb.status_code == 403
