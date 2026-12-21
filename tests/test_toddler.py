"""Tests for the toddler tablet view and its maths + language parent gate."""

import base64
import json
import re

import pytest

from data.video_store import VideoStore
from tests.test_web_integration import AppClient, _create_test_app, _login
from web.shared import limiter
from web import gate
from web.middleware import SecurityHeadersMiddleware
from web.routers.toddler import router as toddler_router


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
    yield s
    s.close()


def _client(store):
    app = _create_test_app(store)
    app.include_router(toddler_router)
    app.add_middleware(SecurityHeadersMiddleware)
    c = AppClient(app)
    _login(c)
    return c


def _csrf(html):
    return re.search(r'name="csrf_token"\s+value="([^"]*)"', html).group(1)


def _cid(html):
    return re.search(r'name="cid"\s+value="([^"]+)"', html).group(1)


def _answer(cid):
    return gate._challenges[cid]["answer"]


def _solve(c, html):
    return c.post("/toddler/gate", data={"csrf_token": _csrf(html), "cid": _cid(html),
                                         "choice": _answer(_cid(html))}, follow_redirects=False)


def _open_gate(c):
    page = c.get("/toddler/gate")
    r1 = _solve(c, page.text)
    assert r1.status_code == 200 and 'class="tprompt' in r1.text      # step 2 shown
    r2 = _solve(c, r1.text)
    assert r2.status_code == 303 and r2.headers["location"] == "/toddler/settings"


# --- default view and lock ---

def test_toddler_profile_defaults_to_toddler_view(store):
    c = _client(store)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/toddler"
    assert c.get("/toddler").status_code == 200


def test_non_toddler_profile_keeps_normal_view(store):
    store.set_toddler_mode("kid", False)
    c = _client(store)
    assert c.get("/", follow_redirects=False).status_code == 200


@pytest.mark.parametrize("path", ["/search", "/history", "/requests", "/activity", "/switch-profile", "/login", "/toddler/settings"])
def test_complex_pages_blocked_while_locked(store, path):
    c = _client(store)
    r = c.get(path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] in ("/toddler", "/toddler/gate")


def test_api_blocked_while_locked(store):
    c = _client(store)
    assert c.post("/api/avatar", json={"icon": "x"}).status_code == 403


def test_toddler_home_has_big_touch_ui_and_no_small_text(store):
    c = _client(store)
    html = c.get("/toddler").text
    assert "toddler.css" in html and "tbtn-gear" in html
    # Nothing to type: the player's scrub bar is the only input.
    assert re.findall(r"<input\b[^>]*>", html) == ['<input type="range" id="tp-seek" min="0" max="1000" step="1" value="0" aria-label="Position">']
    assert "<h1" not in html
    css = (__import__("pathlib").Path(__file__).resolve().parent.parent / "web/static/toddler.css").read_text()
    assert "orientation: landscape" in css and "orientation: portrait" in css
    sizes = [int(x) for x in re.findall(r"font-size:\s*(\d+)px", css)]
    assert sizes and min(sizes) >= 28


# --- gate ---

def test_gate_requires_math_then_language_then_opens(store):
    c = _client(store)
    _open_gate(c)
    assert c.get("/toddler/settings").status_code == 200
    assert c.get("/history", follow_redirects=False).status_code == 200      # normal UI reachable now


def test_lock_button_closes_gate(store):
    c = _client(store)
    _open_gate(c)
    html = c.get("/toddler/settings").text
    c.post("/toddler/lock", data={"csrf_token": _csrf(html)})
    assert c.get("/history", follow_redirects=False).status_code == 303


def test_answer_never_in_html_or_cookie(store):
    c = _client(store)
    html = c.get("/toddler/gate").text
    cid = _cid(html)
    answer = _answer(cid)
    assert "answer" not in html.lower()
    assert not re.search(r'(checked|selected|data-correct|correct)', html)
    cookie = [v for k, v in c.cookies.items() if k == "session"][0]
    payload = json.loads(base64.urlsafe_b64decode(cookie.split(".")[0] + "=="))
    assert "answer" not in json.dumps(payload).lower()
    assert all(not isinstance(v, str) or v != answer for k, v in payload.items() if k.startswith("gate_"))


def test_wrong_answer_restarts_and_challenge_is_single_use(store):
    c = _client(store)
    page = c.get("/toddler/gate")
    cid = _cid(page.text)
    good = _answer(cid)
    wrong = next(o for o in re.findall(r'name="choice" value="([^"]+)"', page.text) if o != good)
    r = c.post("/toddler/gate", data={"csrf_token": _csrf(page.text), "cid": cid, "choice": wrong})
    assert r.status_code == 200 and "twrong" in r.text
    # replaying the old (consumed) challenge id with the right answer fails
    r2 = c.post("/toddler/gate", data={"csrf_token": _csrf(r.text), "cid": cid, "choice": good}, follow_redirects=False)
    assert r2.status_code == 200 and "twrong" in r2.text


def test_rate_limit_locks_out_after_repeated_failures(store):
    c = _client(store)
    page = c.get("/toddler/gate")
    for _ in range(gate.MAX_FAILS):
        r = c.post("/toddler/gate", data={"csrf_token": _csrf(page.text), "cid": "bad", "choice": "x"})
        if r.status_code == 429:
            break
        page = r
    assert r.status_code == 429 and "Retry-After" in r.headers
    # even the right answer is refused while locked out
    assert c.get("/toddler/gate").status_code == 429


def test_bad_csrf_is_rejected(store):
    c = _client(store)
    page = c.get("/toddler/gate")
    r = c.post("/toddler/gate", data={"csrf_token": "nope", "cid": _cid(page.text), "choice": _answer(_cid(page.text))},
               follow_redirects=False)
    assert r.status_code == 303 and "/toddler/settings" not in r.headers["location"]


# --- levels ---

def test_gate_level_default_and_persisted_per_profile(store):
    store.create_profile("kid2", "Kid2")
    assert store.get_profile("kid")["gate_level"] == 1
    store.set_gate_level("kid2", 3)
    assert store.get_profile("kid2")["gate_level"] == 3 and store.get_profile("kid")["gate_level"] == 1


def test_env_raises_level_floor_and_clamps(monkeypatch):
    assert gate.effective_level(1) == 1
    monkeypatch.setenv("BRG_GATE_LEVEL", "4")
    assert gate.effective_level(1) == 4 and gate.effective_level(5) == 5
    monkeypatch.setenv("BRG_GATE_LEVEL", "99")
    assert gate.effective_level(1) == gate.MAX_LEVEL
    monkeypatch.setenv("BRG_GATE_LEVEL", "junk")
    assert gate.effective_level(2) == 2


@pytest.mark.parametrize("level", range(1, gate.MAX_LEVEL + 1))
def test_generated_problems_are_valid(level):
    for _ in range(100):
        m = gate.make_math(level)
        expect = {"+": m["a"] + m["b"], "-": m["a"] - m["b"], "\u00d7": m["a"] * m["b"]}[m["op"]]
        assert m["answer"] == str(expect) and m["answer"] in m["options"]
        assert len(set(m["options"])) == len(m["options"]) and expect >= 0
        l = gate.make_lang(level)
        assert l["answer"] in l["options"] and len(set(l["options"])) == len(l["options"])


def test_level_1_is_single_digit_addition_and_word_to_picture():
    for _ in range(100):
        m = gate.make_math(1)
        assert m["op"] == "+" and 1 <= m["a"] <= 9 and 1 <= m["b"] <= 9
        assert gate.make_lang(1)["kind"] == "word_to_picture"


def test_settings_page_shows_level(store, monkeypatch):
    store.set_gate_level("kid", 2)
    c = _client(store)
    _open_gate(c)
    assert "2 / 5" in c.get("/toddler/settings").text


# --- player and home grid ---

def _add_videos(store, n=6, channels=("A", "B")):
    ids = []
    for i in range(n):
        vid = f"tod{i:08d}"
        store.add_video(vid, f"Video {i}", channels[i % len(channels)],
                        thumbnail_url=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                        duration=120, profile_id="kid")
        store.update_status(vid, "approved", profile_id="kid")
        ids.append(vid)
    return ids


def test_home_lists_all_videos_as_cards(store):
    ids = _add_videos(store, n=12)
    html = _client(store).get("/toddler").text
    assert html.count('class="tcard') == 12
    assert all(f"/watch/{vid}" in html for vid in ids)
    assert html.count('loading="lazy"') == 4          # the first 8 load straight away
    assert "?page=" not in html


def test_watch_link_opens_in_toddler_player(store):
    ids = _add_videos(store)
    c = _client(store)
    r = c.get(f"/watch/{ids[0]}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/toddler?v={ids[0]}"
    html = c.get(f"/toddler?v={ids[0]}").text
    cfg = json.loads(re.search(r'id="tp-config"[^>]*>(.*?)</script>', html, re.S).group(1))
    assert cfg["startVideo"] == ids[0] and cfg["embedHost"].startswith("https://")
    assert 'id="tplayer"' in html and "toddler-player.js" in html
    bad = c.get("/toddler?v=bad").text
    assert json.loads(re.search(r'id="tp-config"[^>]*>(.*?)</script>', bad, re.S).group(1))["startVideo"] == ""


def test_play_endpoint_starts_watch_and_returns_suggestions(store):
    ids = _add_videos(store)
    c = _client(store)
    r = c.get(f"/toddler/play/{ids[0]}")
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] and d["video_id"] == ids[0] and d["remaining_sec"] == -1
    shown = [s["video_id"] for s in d["suggestions"]]
    assert len(shown) == 4 and ids[0] not in shown and len(set(shown)) == 4
    # The heartbeat now counts this video, and only this one.
    assert c.post("/api/watch-heartbeat", json={"video_id": ids[0], "seconds": 10}).status_code == 200
    assert c.post("/api/watch-heartbeat", json={"video_id": ids[1], "seconds": 10}).status_code == 400


def test_play_endpoint_refuses_unknown_and_unapproved(store):
    ids = _add_videos(store)
    store.update_status(ids[1], "denied", profile_id="kid")
    c = _client(store)
    assert c.get("/toddler/play/nosuchvide0").status_code == 404
    assert c.get(f"/toddler/play/{ids[1]}").status_code == 404
    assert c.get("/toddler/play/bad").status_code == 404


def test_play_endpoint_out_of_time(store):
    from data.child_store import ChildStore
    ids = _add_videos(store)
    ChildStore(store, "kid").set_setting("daily_limit_minutes", "1")
    store.record_watch_seconds(ids[1], 90, profile_id="kid")
    c = _client(store)
    r = c.get(f"/toddler/play/{ids[0]}")
    assert r.status_code == 403 and r.json() == {"ok": False, "reason": "sleep"}
    html = c.get(f"/toddler?v={ids[0]}").text
    assert 'class="tsleep"' in html and 'id="tplayer"' not in html


def test_play_endpoint_reports_budget_left(store):
    from data.child_store import ChildStore
    ids = _add_videos(store)
    ChildStore(store, "kid").set_setting("daily_limit_minutes", "10")
    store.record_watch_seconds(ids[1], 60, profile_id="kid")
    assert _client(store).get(f"/toddler/play/{ids[0]}").json()["remaining_sec"] == 540


def test_parent_with_open_gate_gets_regular_player(store):
    ids = _add_videos(store)
    c = _client(store)
    _open_gate(c)
    html = c.get(f"/watch/{ids[0]}").text
    assert 'id="tplayer"' not in html and 'id="ytplayer"' in html


def test_spent_category_is_hidden_from_home(store):
    from data.child_store import ChildStore
    ids = _add_videos(store, n=4)
    cs = ChildStore(store, "kid")
    for i, vid in enumerate(ids):
        store.set_video_category(vid, "edu" if i % 2 else "fun", profile_id="kid")
    cs.set_setting("fun_limit_minutes", "1")
    cs.set_setting("edu_limit_minutes", "30")
    store.record_watch_seconds(ids[0], 90, profile_id="kid")      # fun budget used up
    html = _client(store).get("/toddler").text
    assert f"/watch/{ids[1]}" in html and f"/watch/{ids[3]}" in html
    assert f"/watch/{ids[0]}" not in html and f"/watch/{ids[2]}" not in html


def test_pick_suggestions_prefers_same_channel_and_skips_current():
    from web.routers.toddler import pick_suggestions
    cur = {"video_id": "cur", "channel_name": "A"}
    videos = [cur] + [{"video_id": f"a{i}", "channel_name": "A"} for i in range(3)] \
        + [{"video_id": f"b{i}", "channel_name": "B"} for i in range(5)]
    for _ in range(20):
        picks = pick_suggestions(videos, cur)
        ids = [v["video_id"] for v in picks]
        assert len(ids) == 4 and "cur" not in ids and len(set(ids)) == 4
        assert sum(i.startswith("a") for i in ids) == 2
    few = pick_suggestions([cur, {"video_id": "a0", "channel_name": "A"}], cur)
    assert [v["video_id"] for v in few] == ["a0"]


# --- channels ---

def _with_channels(c, channels: dict[str, tuple[str, list[str]]]):
    """Fill the profile's channel cache: key -> (display name, video ids)."""
    from web.cache import get_profile_cache, invalidate_catalog_cache
    cache = get_profile_cache(c.app.state, "kid")
    cache["channels"] = {
        key: [{"video_id": vid, "title": vid, "channel_name": name, "channel_id": key,
               "thumbnail_url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", "duration": 100}
              for vid in vids]
        for key, (name, vids) in channels.items()
    }
    cache["id_to_name"] = {key: name for key, (name, _) in channels.items()}
    invalidate_catalog_cache(c.app.state)


def test_home_has_channels_button(store):
    html = _client(store).get("/toddler").text
    assert 'id="tb-channels"' in html and 'id="tview"' in html


def test_channels_lists_each_channel_with_thumbnails(store):
    c = _client(store)
    _with_channels(c, {"UCb": ("Bluey Songs", [f"b{i:010d}" for i in range(6)]),
                       "UCa": ("art club", ["a0000000001"]),
                       "UCe": ("Empty", [])})
    d = c.get("/toddler/channels").json()
    assert [ch["name"] for ch in d["channels"]] == ["art club", "Bluey Songs"]      # sorted, empty one left out
    bluey = d["channels"][1]
    assert bluey["key"] == "UCb" and len(bluey["thumbs"]) == 4
    assert all(t.startswith("https://i.ytimg.com/") for t in bluey["thumbs"])


def test_channel_returns_its_videos_and_rejects_unknown_keys(store):
    c = _client(store)
    _with_channels(c, {"UCb": ("Bluey Songs", ["b0000000001", "b0000000002"]),
                       "UCa": ("art club", ["a0000000001"])})
    vids = [v["video_id"] for v in c.get("/toddler/channel", params={"c": "UCb"}).json()["videos"]]
    assert sorted(vids) == ["b0000000001", "b0000000002"]
    assert c.get("/toddler/channel", params={"c": "UCnope"}).status_code == 404
    assert c.get("/toddler/channel").status_code == 404


def test_channel_views_respect_bedtime(store):
    from data.child_store import ChildStore
    c = _client(store)
    _with_channels(c, {"UCb": ("Bluey Songs", ["b0000000001"])})
    ChildStore(store, "kid").set_setting("daily_limit_minutes", "1")
    store.record_watch_seconds("b0000000001", 90, profile_id="kid")
    assert c.get("/toddler/channels").json() == {"sleep": True}
    assert c.get("/toddler/channel", params={"c": "UCb"}).json() == {"sleep": True}
    assert 'id="tb-channels"' not in c.get("/toddler").text


def test_channel_endpoints_need_a_toddler_profile(store):
    store.set_toddler_mode("kid", False)
    c = _client(store)
    assert c.get("/toddler/channels").status_code == 404
    assert c.get("/toddler/channel", params={"c": "x"}).status_code == 404
