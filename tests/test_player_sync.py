"""POST /api/player/sync: the child's player reports state and receives commands."""

import pytest

from data import playback_stop as ps
from data.video_store import VideoStore
from tests.test_toddler import _fill
from tests.test_web_integration import AppClient, _create_test_app, _login
from web import gate
from web.middleware import SecurityHeadersMiddleware
from web.routers.player_sync import router as sync_router
from web.routers.toddler import router as toddler_router
from web.shared import limiter

CLIENT = "clientAAAA"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("BRG_GATE_LEVEL", raising=False)
    gate.reset_state()
    limiter.enabled = False
    yield
    limiter.enabled = True


@pytest.fixture
def store(tmp_path):
    s = VideoStore(db_path=str(tmp_path / "t.db"))
    s.create_profile("kid", "Kid", pin="1234")
    s.set_toddler_mode("kid", True)
    _fill(s, 3, pending=1)
    yield s
    s.close()


@pytest.fixture
def client(store):
    app = _create_test_app(store)
    app.include_router(toddler_router)
    app.include_router(sync_router)
    app.add_middleware(SecurityHeadersMiddleware)
    c = AppClient(app)
    _login(c)
    return c


def _sync(c, video="vid00000000", state="playing", client_id=CLIENT, **extra):
    body = {"client_id": client_id, "video_id": video, "state": state, "position_seconds": 12,
            "duration_seconds": 999}
    body.update(extra)
    return c.post("/api/player/sync", json=body)


def test_report_is_stored_with_database_duration(client):
    r = _sync(client)
    assert r.status_code == 200 and r.json() == {}
    rec = client.app.state.players.records["kid"]
    assert rec.video_id == "vid00000000" and rec.position == 12
    assert rec.duration == 60       # the stored value, not the client's 999


@pytest.mark.parametrize("video", ["pen00000000", "zzzzzzzzzzz", "bad id!", ""])
def test_unapproved_or_unknown_video_is_ignored(client, video):
    assert _sync(client, video=video).json() == {}
    assert "kid" not in client.app.state.players.records


def test_title_is_never_taken_from_the_request(client):
    r = _sync(client, title="Evil title", channel="Evil")
    assert r.status_code == 200
    rec = client.app.state.players.records["kid"]
    assert not hasattr(rec, "title")


def test_invalid_body_is_rejected(client):
    assert _sync(client, client_id="x").status_code == 422
    assert _sync(client, state="exploding").status_code == 422
    assert _sync(client, position_seconds=-1).status_code == 422


def test_stopped_clears_the_record_for_the_owner_only(client):
    _sync(client)
    _sync(client, video="", state="stopped", client_id="otherClient1")
    assert "kid" in client.app.state.players.records
    _sync(client, video="", state="stopped")
    assert "kid" not in client.app.state.players.records


def test_command_is_returned_once_to_the_newest_reporter(client):
    _sync(client)
    reg = client.app.state.players
    cmd = reg.queue("kid", "skip", "vid00000001")
    got = _sync(client, client_id="otherClient1").json()["command"]      # a second tab now owns the profile
    assert got == {"id": cmd.id, "type": "skip", "video_id": "vid00000001"}
    assert _sync(client, client_id="otherClient1").json() == {}
    assert _sync(client).json() == {}


def test_ack_sets_delivered(client):
    _sync(client)
    reg = client.app.state.players
    cmd = reg.queue("kid", "pause")
    got = _sync(client).json()["command"]
    assert not cmd.delivered.is_set()
    _sync(client, ack=got["id"])
    assert cmd.delivered.is_set()


def test_rate_limit(client):
    limiter.enabled = True
    limiter.reset()
    codes = [_sync(client).status_code for _ in range(45)]
    assert codes[:40] == [200] * 40 and 429 in codes[40:]
    limiter.reset()


def test_locked_toddler_session_may_call_it(client, store):
    assert gate.is_toddler_locked is not None
    r = _sync(client)
    assert r.status_code == 200 and client.get("/watch/vid00000000", follow_redirects=False).status_code == 303
    assert _sync(client).status_code == 200


def test_needs_a_session(store):
    app = _create_test_app(store)
    app.include_router(sync_router)
    c = AppClient(app)
    assert _sync(c).status_code == 401


def test_forbidden_while_kill_is_on(client, store):
    ps.set_pause(store, 600)
    assert _sync(client).status_code == 403
    assert "kid" not in client.app.state.players.records


def test_pages_load_the_sync_script_and_the_service_worker_never_caches_it(client, store):
    page = client.get("/toddler").text
    assert page.index("/static/player-sync.js?v=") < page.index("/static/toddler-player.js?v=")
    sw = client.get("/service-worker.js").text
    assert 'url.pathname === "/static/player-sync.js"' in sw
    assert "player-sync.js" not in sw.split("STATIC_ASSETS")[1].split("];")[0]
    store.set_toddler_mode("kid", False)
    assert "/static/player-sync.js?v=" in client.get("/watch/vid00000000").text
