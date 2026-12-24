"""The Home Assistant API: /api/ha/state and /api/ha/command. Tokens here are fake."""

import logging
import threading
import time
from datetime import datetime, timezone

import pytest

from data import bedtime as bt
from data import playback_stop as ps
from data.child_store import ChildStore
from data.video_store import VideoStore
from config import WebConfig
from tests.test_toddler import _fill
from tests.test_web_integration import AppClient, _create_test_app, _login
from utils import get_bonus_minutes, get_today_str
from web import gate, ha_auth
from web.middleware import SecurityHeadersMiddleware
from web.routers import ha_api
from web.routers.ha_api import router as ha_router
from web.routers.player_sync import router as sync_router
from web.routers.toddler import router as toddler_router
from web.shared import limiter

TOKEN = "fake-test-token-" + "x" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CLIENT = "clientAAAA"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("BRG_GATE_LEVEL", raising=False)
    monkeypatch.delenv("BRG_HA_TOKEN_FILE", raising=False)
    monkeypatch.delenv("BRG_HA_TOKEN", raising=False)
    gate.reset_state()
    ha_auth.reset_failures()
    limiter.enabled = False
    yield
    limiter.enabled = True
    ha_auth.reset_failures()


@pytest.fixture
def store(tmp_path):
    s = VideoStore(db_path=str(tmp_path / "t.db"))
    s.create_profile("kid", "Kid", pin="1234")
    s.set_toddler_mode("kid", True)
    _fill(s, 4, pending=2)
    yield s
    s.close()


def _app(store, token=TOKEN):
    app = _create_test_app(store)
    app.include_router(toddler_router)
    app.include_router(sync_router)
    app.include_router(ha_router)
    app.add_middleware(SecurityHeadersMiddleware)
    app.state.web_config = WebConfig(host="127.0.0.1", port=8080, pin="1234", ha_token=token)
    return app


@pytest.fixture
def app(store):
    return _app(store)


@pytest.fixture
def ha(app):
    return AppClient(app)       # no session at all: Home Assistant


@pytest.fixture
def child(app):
    c = AppClient(app)
    _login(c)
    return c


def get_state(ha, headers=AUTH):
    return ha.get("/api/ha/state", headers=headers)


def cmd(ha, command, **body):
    return ha.post("/api/ha/command", json={"command": command, **body}, headers=AUTH)


def report(app, state="playing", video="vid00000000", position=30, client=CLIENT):
    app.state.players.report("kid", client, video, state, position, 60)


def auto_ack(app, monkeypatch):
    """Pretend the browser acknowledges every command at once."""
    reg = app.state.players
    real = reg.queue

    def queue(*a, **kw):
        c = real(*a, **kw)
        c.delivered.set()
        return c
    monkeypatch.setattr(reg, "queue", queue)


# --- auth (R1) ---

def test_off_without_token_answers_404(store):
    ha = AppClient(_app(store, token=""))
    assert ha.get("/api/ha/state", headers=AUTH).status_code == 404
    assert ha.post("/api/ha/command", json={"command": "kill_off"}, headers=AUTH).status_code == 404


@pytest.mark.parametrize("headers", [
    {}, {"Authorization": "Bearer wrong-token-" + "y" * 32}, {"Authorization": "Bearer short"},
    {"Authorization": "Basic " + TOKEN}, {"Authorization": TOKEN}, {"Authorization": "Bearer "},
])
def test_bad_tokens_get_401_without_detail(ha, headers):
    r = ha.get("/api/ha/state", headers=headers)
    assert r.status_code == 401 and TOKEN not in r.text
    assert ha.post("/api/ha/command", json={"command": "kill"}, headers=headers).status_code == 401


def test_a_child_session_does_not_help(child):
    assert child.get("/api/ha/state").status_code == 401
    assert child.post("/api/ha/command", json={"command": "kill"}).status_code == 401


def test_throttle_after_ten_failures(ha):
    for _ in range(10):
        assert ha.get("/api/ha/state", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert ha.get("/api/ha/state", headers={"Authorization": "Bearer nope"}).status_code == 429
    assert get_state(ha).status_code == 429      # even the right token, for the rest of the window


def test_throttle_window_expires(ha, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(ha_auth, "_clock", lambda: t[0])
    for _ in range(10):
        ha.get("/api/ha/state", headers={"Authorization": "Bearer nope"})
    assert get_state(ha).status_code == 429
    t[0] += ha_auth.FAIL_WINDOW_SEC + 1
    assert get_state(ha).status_code == 200


def test_throttle_ignores_spoofed_forwarded_for(ha):
    """A client cannot dodge the failure throttle by rotating X-Forwarded-For (the peer address is the key)."""
    for i in range(10):
        ha.get("/api/ha/state", headers={"Authorization": "Bearer nope", "X-Forwarded-For": f"10.0.0.{i}"})
    assert ha.get("/api/ha/state", headers={**AUTH, "X-Forwarded-For": "10.0.1.1"}).status_code == 429
    assert ha.get("/api/ha/state", headers={**AUTH, "X-Real-IP": "10.0.1.2"}).status_code == 429


def test_works_while_kill_is_on_and_with_pin_and_no_session(ha, store):
    ps.set_pause(store, 600)
    r = get_state(ha)
    assert r.status_code == 200 and r.json()["killed"] is True
    assert cmd(ha, "kill_off").status_code == 200
    assert not ps.paused_until(store)


def test_token_never_logged(ha, caplog):
    caplog.set_level(logging.DEBUG)
    ha.get("/api/ha/state", headers={"Authorization": "Bearer " + TOKEN + "z"})
    cmd(ha, "kill")
    assert TOKEN not in caplog.text


# --- state (R2, R3, R8) ---

def test_state_idle(ha, store):
    r = get_state(ha)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    d = r.json()
    assert d["api_version"] == 1 and d["server_time"].endswith("Z")
    assert d["killed"] is False and d["killed_until"] is None
    assert d["timer"] == "none" and d["timer_ends_at"] is None
    assert d["pending_count"] == 2
    assert d["bedtime_mode"] is False and d["bedtime_time"] is None
    p = d["profiles"][0]
    assert p["id"] == "kid" and p["name"] == "Kid" and p["toddler"] is True
    assert p["state"] == "idle" and p["video"] is None and p["position_seconds"] is None
    assert p["session_seconds"] is None and p["session_started_at"] is None
    assert p["today_seconds"] == 0 and p["remaining_seconds"] is None
    assert p["edu_remaining_seconds"] is None and p["fun_remaining_seconds"] is None


def test_state_playing_and_paused(ha, app):
    report(app)
    p = get_state(ha).json()["profiles"][0]
    assert p["state"] == "playing" and p["position_seconds"] == 30
    assert p["video"] == {"video_id": "vid00000000", "title": "T0", "channel": "Ch",
                          "thumbnail_url": None, "duration_seconds": 60}
    assert p["reported_at"].endswith("Z") and p["session_started_at"].endswith("Z")
    report(app, state="paused")
    assert get_state(ha).json()["profiles"][0]["state"] == "paused"
    report(app, state="ended")
    assert get_state(ha).json()["profiles"][0]["state"] == "paused"


def test_thumbnail_only_when_https(ha, app, store):
    store.add_video("img00000001", "I", "Ch", channel_id="UCx", duration=60, profile_id="kid",
                    thumbnail_url="https://i.ytimg.com/vi/img00000001/hqdefault.jpg")
    store.add_video("img00000002", "J", "Ch", channel_id="UCx", duration=60, profile_id="kid",
                    thumbnail_url="http://insecure.example/x.jpg")
    for vid in ("img00000001", "img00000002"):
        store.update_status(vid, "approved", profile_id="kid")
    report(app, video="img00000001")
    assert get_state(ha).json()["profiles"][0]["video"]["thumbnail_url"].startswith("https://i.ytimg.com/")
    report(app, video="img00000002")
    assert get_state(ha).json()["profiles"][0]["video"]["thumbnail_url"] is None


def test_closed_while_killed(ha, app, store):
    report(app)
    ps.set_pause(store, 600)
    d = get_state(ha).json()
    p = d["profiles"][0]
    assert p["state"] == "closed" and p["video"] is None and d["killed_until"].endswith("Z")


def test_session_none_after_the_gap(ha, app):
    report(app)
    app.state.players.sessions["kid"].last_playing_at -= 700
    app.state.players.records["kid"].reported_at -= 700
    p = get_state(ha).json()["profiles"][0]
    assert p["state"] == "idle" and p["session_seconds"] is None and p["session_started_at"] is None


def test_nothing_private_in_the_body(ha, app, store):
    report(app)
    text = get_state(ha).text
    for word in ("pin", "avatar", "search", "1234", "approval", "requested"):
        assert word not in text.lower()


def test_today_and_remaining_with_limit_and_timer(ha, app, store):
    cs = ChildStore(store, "kid")
    cs.set_setting("daily_limit_minutes", "10")
    store.record_watch_seconds("vid00000000", 120, profile_id="kid")
    report(app)
    p = get_state(ha).json()["profiles"][0]
    assert p["today_seconds"] == 120 and 475 <= p["remaining_seconds"] <= 480
    ps.set_timer(store, 90, "UTC")
    d = get_state(ha).json()
    assert d["timer"] == "running" and d["timer_ends_at"].endswith("Z")
    assert 85 <= d["profiles"][0]["remaining_seconds"] <= 90      # the tighter of the two
    ps.set_timer(store, 60, now=time.time() - 120)
    d = get_state(ha).json()
    assert d["timer"] == "done" and d["timer_ends_at"] is None and d["profiles"][0]["remaining_seconds"] == 0


def test_category_budgets(ha, app, store):
    cs = ChildStore(store, "kid")
    cs.set_setting("fun_limit_minutes", "20")
    report(app)
    p = get_state(ha).json()["profiles"][0]
    assert p["edu_remaining_seconds"] is None and 1190 <= p["fun_remaining_seconds"] <= 1200
    assert 1190 <= p["remaining_seconds"] <= 1200


def test_bedtime_fields(ha, store, monkeypatch):
    store.set_setting("bedtime", "18:30")

    class _D:
        @staticmethod
        def now(tz=None):
            return datetime(2026, 12, 23, 20, 0, tzinfo=tz or timezone.utc)
    monkeypatch.setattr(bt, "datetime", _D)
    d = get_state(ha).json()
    assert d["bedtime_mode"] is True and d["bedtime_time"] == "18:30"


# --- commands (R4 to R8) ---

def test_pause_and_play_are_queued_for_the_player(ha, app, monkeypatch):
    auto_ack(app, monkeypatch)
    report(app)
    assert cmd(ha, "pause", profile="kid").json()["ok"] is True
    got = app.state.players.take("kid", CLIENT)
    assert got.type == "pause"
    assert cmd(ha, "play").json()["ok"] is True       # one profile: no name needed
    assert app.state.players.take("kid", CLIENT).type == "play"


@pytest.mark.parametrize("name", ["pause", "play", "skip_random"])
def test_player_commands_409_when_idle(ha, name):
    r = cmd(ha, name, profile="kid")
    assert r.status_code == 409 and r.json() == {"ok": False, "reason": "idle"}


@pytest.mark.parametrize("name", ["pause", "play", "skip_random"])
def test_player_commands_409_when_killed(ha, app, store, name):
    report(app)
    ps.set_pause(store, 600)
    r = cmd(ha, name, profile="kid")
    assert r.status_code == 409 and r.json()["reason"] == "killed"


def test_not_delivered_is_504_and_command_dropped(ha, app, monkeypatch):
    monkeypatch.setattr(ha_api, "ACK_WAIT_SEC", 0.1)
    report(app)
    r = cmd(ha, "pause", profile="kid")
    assert r.status_code == 504 and r.json() == {"ok": False, "reason": "not_delivered"}
    assert app.state.players.take("kid", CLIENT) is None


def test_unknown_profile_404_and_missing_profile_422_with_two(ha, app, store):
    assert cmd(ha, "pause", profile="nobody").status_code == 404
    store.create_profile("second", "Second")
    assert cmd(ha, "pause").status_code == 422


def test_unknown_command_is_422(ha):
    assert cmd(ha, "explode").status_code == 422


def test_skip_random_never_picks_the_current_video(ha, app, monkeypatch):
    auto_ack(app, monkeypatch)
    report(app, video="vid00000000")
    seen = set()
    for _ in range(40):
        r = cmd(ha, "skip_random", profile="kid").json()
        assert r["ok"]
        seen.add(r["video_id"])
        got = app.state.players.take("kid", CLIENT)
        assert got.type == "skip" and got.video_id == r["video_id"]
    assert "vid00000000" not in seen and len(seen) > 1


def test_skip_random_nothing_playable(ha, app, store):
    for i in range(1, 4):
        store.update_status(f"vid{i:08d}", "denied", profile_id="kid")
    report(app)
    r = cmd(ha, "skip_random", profile="kid")
    assert r.status_code == 409 and r.json()["reason"] == "nothing_playable"
    assert app.state.players.commands == {}


def test_skip_random_honours_bedtime_mode(ha, app, store, monkeypatch):
    auto_ack(app, monkeypatch)
    store.add_video("bed00000001", "Bedtime Song", "A", channel_id="UCA", duration=60, profile_id="kid")
    store.update_status("bed00000001", "approved", profile_id="kid")
    store.set_setting("bedtime", "18:30")

    class _D:
        @staticmethod
        def now(tz=None):
            return datetime(2026, 12, 23, 20, 0, tzinfo=tz or timezone.utc)
    monkeypatch.setattr(bt, "datetime", _D)
    report(app, video="vid00000000")
    for _ in range(15):
        assert cmd(ha, "skip_random", profile="kid").json()["video_id"] == "bed00000001"
    report(app, video="bed00000001")
    r = cmd(ha, "skip_random", profile="kid")       # the only bedtime video is the current one
    assert r.status_code == 409 and r.json()["reason"] == "nothing_playable"


def test_skip_random_skips_spent_categories(ha, app, store, monkeypatch):
    auto_ack(app, monkeypatch)
    cs = ChildStore(store, "kid")
    store.add_video("edu00000001", "Learn", "E", channel_id="UCE", duration=60, profile_id="kid")
    store.update_status("edu00000001", "approved", profile_id="kid")
    store.set_video_category("edu00000001", "edu", profile_id="kid")
    cs.set_setting("fun_limit_minutes", "1")
    store.record_watch_seconds("vid00000000", 600, profile_id="kid")      # fun budget spent
    report(app, video="vid00000000")
    for _ in range(10):
        assert cmd(ha, "skip_random", profile="kid").json()["video_id"] == "edu00000001"


def test_timer_matches_chat_settings(ha, store):
    r = cmd(ha, "timer", minutes=5).json()
    assert r["ok"] and r["timer_ends_at"].endswith("Z")
    assert 295 <= ps.seconds_to_stop(store) <= 300
    at, until = store.get_setting(ps.TIMER_AT), store.get_setting(ps.TIMER_UNTIL)
    assert at and until and int(until) > int(at)       # same two settings /timer 5m writes
    assert cmd(ha, "timer_cancel").json() == {"ok": True}
    assert ps.timer_state(store)[0] == "none"


def test_kill_matches_chat_settings(ha, store):
    assert cmd(ha, "kill").json()["ok"]
    assert 1790 < ps.paused_until(store) - time.time() <= 1800        # default 30 minutes, as /kill
    assert cmd(ha, "kill", minutes=10).json()["ok"]
    assert ps.paused_until(store) - time.time() <= 600
    assert cmd(ha, "kill_off").json() == {"ok": True}
    assert not ps.paused_until(store)


@pytest.mark.parametrize("name,minutes", [("timer", 0), ("timer", 1441), ("timer", -3), ("kill", 0), ("kill", 1441),
                                         ("bonus_minutes", 0), ("bonus_minutes", 481)])
def test_minutes_out_of_range_422(ha, store, name, minutes):
    assert cmd(ha, name, minutes=minutes, profile="kid").status_code == 422
    assert not ps.paused_until(store) and ps.seconds_to_stop(store) == -1


def test_minutes_required_for_timer_and_bonus(ha):
    assert cmd(ha, "timer").status_code == 422
    assert cmd(ha, "bonus_minutes", profile="kid").status_code == 422


def test_bonus_minutes_same_settings_as_time_add(ha, store):
    cs = ChildStore(store, "kid")
    today = get_today_str("")
    assert cmd(ha, "bonus_minutes", minutes=15, profile="kid").json()["bonus_minutes_today"] == 15
    assert cmd(ha, "bonus_minutes", minutes=5).json()["bonus_minutes_today"] == 20
    assert get_bonus_minutes(cs, today) == 20
    assert cs.get_setting("daily_bonus_date") == today and cs.get_setting("daily_bonus_minutes") == "20"


def test_commands_are_logged_without_the_token(ha, app, caplog, monkeypatch):
    auto_ack(app, monkeypatch)
    caplog.set_level(logging.INFO)
    report(app)
    cmd(ha, "pause", profile="kid")
    cmd(ha, "kill")
    assert "ha command=pause profile=kid" in caplog.text and "ha command=kill profile=-" in caplog.text
    assert TOKEN not in caplog.text


def test_play_cannot_beat_a_spent_limit(ha, app, store, child):
    """HA's play only resumes the player. The heartbeat still reports no time left, and a new video is refused."""
    child.get("/toddler/play/vid00000000", headers={"Accept": "application/json"})
    ChildStore(store, "kid").set_setting("daily_limit_minutes", "1")
    store.record_watch_seconds("vid00000000", 600, profile_id="kid")
    report(app, state="paused")
    hb = child.post("/api/watch-heartbeat", json={"video_id": "vid00000000", "seconds": 5})
    assert hb.json()["remaining"] == 0
    assert child.get("/toddler/play/vid00000001").json() == {"ok": False, "reason": "sleep"}


def test_end_to_end_command_reaches_the_player_through_sync(ha, app, child):
    """HA posts a command; the player's next sync receives it, acks, and HA gets 200."""
    child.post("/api/player/sync", json={"client_id": CLIENT, "video_id": "vid00000000", "state": "playing",
                                         "position_seconds": 5, "duration_seconds": 60})
    result = {}
    t = threading.Thread(target=lambda: result.update(r=cmd(ha, "skip_random", profile="kid")))
    t.start()
    got = None
    for _ in range(100):
        time.sleep(0.05)
        d = child.post("/api/player/sync", json={"client_id": CLIENT, "video_id": "vid00000000", "state": "playing",
                                                 "position_seconds": 6, "duration_seconds": 60}).json()
        if d.get("command"):
            got = d["command"]
            break
    assert got and got["type"] == "skip" and got["video_id"] != "vid00000000"
    child.post("/api/player/sync", json={"client_id": CLIENT, "video_id": "vid00000000", "state": "playing",
                                         "position_seconds": 6, "duration_seconds": 60, "ack": got["id"]})
    t.join(10)
    assert result["r"].status_code == 200 and result["r"].json()["video_id"] == got["video_id"]
