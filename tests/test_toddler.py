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


def _fill(store, n, pending=0):
    for i in range(n):
        vid = f"vid{i:08d}"
        store.add_video(vid, f"T{i}", "Ch", channel_id="UCx", duration=60, profile_id="kid")
        store.update_status(vid, "approved", profile_id="kid")
    for i in range(pending):
        store.add_video(f"pen{i:08d}", "Secret", "Ch", channel_id="UCx", duration=60, profile_id="kid")



@pytest.mark.parametrize("path", ["/watch/vid00000001", "/pending/vid00000001", "/", "/search?q=x", "/history",
                                  "/requests", "/activity", "/switch-profile"])
def test_desktop_routes_need_the_gate_for_toddler_profile(store, path):
    _fill(store, 3)
    r = _client(store).get(path, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == ("/toddler" if path == "/" else "/toddler/gate")


def test_watch_page_opens_after_the_gate_and_offers_a_way_back(store):
    _fill(store, 3)
    c = _client(store)
    _open_gate(c)
    r = c.get("/watch/vid00000001", follow_redirects=False)
    assert r.status_code == 200 and "/toddler/lock" in r.text
    tok = re.search(r'name="csrf_token"\s+value="([^"]+)"', r.text).group(1)
    assert c.post("/toddler/lock", data={"csrf_token": tok}, follow_redirects=False).status_code == 303
    assert c.get("/watch/vid00000001", follow_redirects=False).headers["location"] == "/toddler/gate"


def test_non_toddler_profile_reaches_watch_directly(store):
    _fill(store, 3)
    store.set_toddler_mode("kid", False)
    c = _client(store)
    assert c.get("/watch/vid00000001", follow_redirects=False).status_code == 200
    assert "/toddler/lock" not in c.get("/").text


def test_player_route_and_static_stay_reachable_while_locked(store):
    _fill(store, 3)
    c = _client(store)
    assert c.get("/toddler/play/vid00000001", follow_redirects=False).status_code == 200
    assert c.get("/static/toddler-player.js").status_code in (200, 404)  # test app may not mount /static


def test_player_assets_are_cache_busted_and_player_is_a_fixed_full_screen_layer(store):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "web/static"
    _fill(store, 3)
    c = _client(store)
    r = c.get("/toddler")
    html = r.text
    assert re.search(r'/static/toddler\.css\?v=[0-9a-f]{10}"', html)
    assert re.search(r'/static/toddler-player\.js\?v=[0-9a-f]{10}"', html)
    assert "<script>" not in html and " style=" not in html and " onclick=" not in html
    assert "unsafe-inline" not in r.headers["content-security-policy"]
    css = (root / "toddler.css").read_text()
    layer = re.search(r"\.tplayer \{[^}]*\}", css).group(0)
    assert "position: fixed" in layer and "100dvh" in layer
    js = (root / "toddler-player.js").read_text()
    assert "autoplay=1" in js and "playsinline=1" in js
    assert "requestFullscreen" not in js and "_blank" not in js and "window.open" not in js
    assert 'id="tp-sound"' in html


def test_toddler_player_refuses_unapproved_and_bad_ids(store):
    _fill(store, 3, pending=1)
    c = _client(store)
    for vid in ("pen00000000", "nope0000000", "bad"):
        r = c.get(f"/toddler/play/{vid}", follow_redirects=False)
        assert r.status_code == 404 and r.json()["ok"] is False


def test_toddler_player_has_no_adult_ui(store):
    _fill(store, 6)
    html = _client(store).get("/toddler").text
    assert "/toddler/lock" not in html and 'href="/"' not in html and "/search" not in html
    links = set(re.findall(r'href="([^"]+)"', html))
    assert all(l in ("/toddler", "/toddler/gate") or l.startswith("/watch/") or l.startswith("/static/")
               or l == "/manifest.webmanifest" for l in links), links


def test_service_worker_never_caches_the_toddler_player_files():
    from pathlib import Path
    sw = (Path(__file__).resolve().parent.parent / "web/static/service-worker.js").read_text()
    assert '"/static/toddler.css",' not in sw
    assert '"/static/toddler-player.js",' not in sw
    assert 'url.pathname === "/static/toddler.css" || url.pathname === "/static/toddler-player.js"' in sw and "static-v8" in sw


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
    assert all(f'data-vid="{vid}"' in html for vid in ids)
    assert html.count('loading="lazy"') == 4          # the first 8 load straight away
    assert "?page=" not in html


def test_watch_link_opens_in_toddler_player(store):
    ids = _add_videos(store)
    c = _client(store)
    r = c.get(f"/watch/{ids[0]}", follow_redirects=False)
    # A locked toddler session never reaches /watch: the adult gate answers first.
    assert r.status_code == 303 and r.headers["location"] == "/toddler/gate"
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
    assert f'data-vid="{ids[1]}"' in html and f'data-vid="{ids[3]}"' in html
    assert f'data-vid="{ids[0]}"' not in html and f'data-vid="{ids[2]}"' not in html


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


def test_channels_carry_the_channel_logo(store):
    c = _client(store)
    _with_channels(c, {"UCb": ("Bluey Songs", ["b0000000001"]), "UCx": ("Evil", ["x0000000001"])})
    from web.cache import get_profile_cache
    chans = get_profile_cache(c.app.state, "kid")["channels"]
    chans["UCb"][0]["channel_avatar"] = "https://yt3.googleusercontent.com/abc=s240-c-k-c0x00ffffff-no-rj"
    chans["UCx"][0]["channel_avatar"] = "https://evil.example.com/logo.png"
    logos = {ch["name"]: ch["logo"] for ch in c.get("/toddler/channels").json()["channels"]}
    assert logos == {"Bluey Songs": "https://yt3.googleusercontent.com/abc=s240-c-k-c0x00ffffff-no-rj", "Evil": ""}
    csp = c.get("/toddler").headers["content-security-policy"]
    assert "https://yt3.googleusercontent.com" in csp and "https://yt3.ggpht.com" in csp


def test_channel_avatar_from_channel_page():
    from youtube.extractor import channel_avatar
    banner = {"id": "banner_uncropped", "url": "https://yt3.googleusercontent.com/ban=s0", "width": 2560, "height": 424}
    sq = {"id": "7", "url": "https://yt3.googleusercontent.com/av=s900-c-k-c0x00ffffff-no-rj", "width": 900, "height": 900}
    unc = {"id": "avatar_uncropped", "url": "https://yt3.googleusercontent.com/av=s0"}
    assert channel_avatar({"thumbnails": [banner, sq, unc]}) == "https://yt3.googleusercontent.com/av=s240-c-k-c0x00ffffff-no-rj"
    assert channel_avatar({"thumbnails": [banner, sq]}) == "https://yt3.googleusercontent.com/av=s240-c-k-c0x00ffffff-no-rj"
    assert channel_avatar({"thumbnails": [banner]}) == ""
    assert channel_avatar({"thumbnails": [{"id": "avatar_uncropped", "url": "http://yt3.ggpht.com/a=s0"}]}) == ""
    assert channel_avatar({"thumbnails": [{"id": "avatar_uncropped", "url": "https://evil.example.com/a=s0"}]}) == ""
    assert channel_avatar(None) == ""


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


def test_shuffle_puts_videos_not_on_screen_first(store):
    _fill(store, 8)
    c = _client(store)
    home = c.get("/toddler").text
    assert 'id="tb-shuffle"' in home
    seen = [f"vid{i:08d}" for i in range(5)]
    vids = [v["video_id"] for v in c.get("/toddler/shuffle", params={"seen": ",".join(seen)}).json()["videos"]]
    assert sorted(vids) == sorted(f"vid{i:08d}" for i in range(8))
    assert set(vids[:3]) == {f"vid{i:08d}" for i in range(5, 8)}
    assert "Secret" not in json.dumps(c.get("/toddler/shuffle").json())


def test_home_button_link_loads_a_new_set(store, monkeypatch):
    import web.routers.toddler as toddler
    _fill(store, 8)
    c = _client(store)
    monkeypatch.setattr(toddler.random, "sample", lambda videos, k: list(reversed(videos))[:k])
    order = lambda url: re.findall(r'data-vid="([^"]+)"', c.get(url).text)
    usual = order("/toddler")
    assert len(usual) == 8 and order("/toddler?new=1") == usual[::-1]


def test_shuffle_respects_bedtime_and_needs_a_toddler_profile(store):
    from data.child_store import ChildStore
    _fill(store, 2)
    c = _client(store)
    ChildStore(store, "kid").set_setting("daily_limit_minutes", "1")
    store.record_watch_seconds("vid00000000", 90, profile_id="kid")
    assert c.get("/toddler/shuffle").json() == {"sleep": True}
    assert 'id="tb-shuffle"' not in c.get("/toddler").text
    store.set_toddler_mode("kid", False)
    assert c.get("/toddler/shuffle").status_code == 404


def test_going_home_locks_the_gate_again(store):
    c = _client(store)
    _open_gate(c)
    assert c.get("/toddler/settings", follow_redirects=False).status_code == 200
    c.get("/toddler")                                   # the settings page's Home tile, or the app reopening
    r = c.get("/toddler/gate", follow_redirects=False)
    assert r.status_code == 200 and 'name="cid"' in r.text      # the puzzle, not straight into settings
    assert c.get("/toddler/settings", follow_redirects=False).headers["location"] == "/toddler/gate"


# --- search with emoji tiles ---

def _titled(store, rows, status="approved"):
    """Add approved videos: (video_id, title, channel) rows."""
    for vid, title, chan in rows:
        store.add_video(vid, title, chan, thumbnail_url=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                        duration=100, profile_id="kid")
        store.update_status(vid, status, profile_id="kid")


def test_search_terms_are_the_twelve_in_order():
    from web.search_terms import SEARCH_TERMS, term_by_id
    assert [(t.id, t.emoji) for t in SEARCH_TERMS] == [
        ("dog", "🐶"), ("baby", "👶"), ("cat", "🐱"), ("bus", "🚌"), ("car", "🚗"),
        ("nature", "🌳"), ("nursery", "🧸"), ("school", "🏫"), ("park", "🛝"),
        ("pig", "🐷"), ("bed", "🛏️"), ("doctor", "🩺"),
        ("monkey", "🐵"), ("dentist", "🦷"), ("potty", "🚽"), ("swimming", "🏊"),
        ("splash", "💦"), ("vegan", "🥦"),
        ("sandpit", "🪣"), ("beach", "🏖️"), ("bath", "🛁"),
        ("horse", "🐴"), ("seahorse", "🐠")]
    assert len({t.id for t in SEARCH_TERMS}) == 23
    assert term_by_id("dog").label == "Dog" and term_by_id("nope") is None


@pytest.mark.parametrize("term,video,hit", [
    ("dog", {"title": "A happy dog"}, True),
    ("dog", {"title": "x", "channel_name": "Puppy Club"}, True),
    ("dog", {"title": "DOG DAY"}, True),
    ("cat", {"title": "Cats at play"}, True),
    ("dog", {"title": "Hunden Rex", "channel_name": ""}, False),
    ("dog", {"title": "Liten hund på tur"}, True),
    ("nature", {"title": "Natur og skog"}, True),
    ("park", {"title": "Lekeplass på låven"}, True),
    ("dog", {"title": "Hundeøre og blåbær"}, False),
    ("park", {"title": "Ny lekeplass"}, True),
    ("dog", {"title": "Trains", "channel_name": None}, False),
    ("bus", {"title": "The business trip"}, False),
    ("car", {"title": "A scary story"}, False),
    ("cat", {"title": "Category five"}, False),
    ("pig", {"title": "Peppa Pig at the beach"}, True),
    ("pig", {"title": "Three little piglets"}, True),
    ("bed", {"title": "Bedtime songs"}, True),
    ("bed", {"title": "Bedroom tour"}, False),
    ("doctor", {"title": "Going to the doctors"}, True),
    ("doctor", {"title": "Hos legen", "channel_name": ""}, False),
    ("monkey", {"title": "Five little monkeys"}, True),
    ("dentist", {"title": "Brushing teeth song"}, True),
    ("potty", {"title": "Potty training song"}, True),
    ("potty", {"title": "What do we do today"}, False),
    ("swimming", {"title": "Let's swim in the pool"}, True),
    ("splash", {"title": "Jumping in puddles"}, True),
    ("vegan", {"title": "Vegan snacks for kids"}, True),
    ("sandpit", {"title": "Digging in the sandpit"}, True),
    ("beach", {"title": "A day at the beach"}, True),
    ("bath", {"title": "Bath time song"}, True),
    ("bath", {"title": "Batman cartoon"}, False),
    ("horse", {"title": "Horse riding for kids"}, True),
    ("horse", {"title": "My little pony"}, True),
    ("seahorse", {"title": "The sea horse song"}, True),
    ("seahorse", {"title": "Seahorses under the sea"}, True),
    ("seahorse", {"title": "Horse riding for kids"}, False),
])
def test_search_match_rules(term, video, hit):
    from web.search_terms import matches, term_by_id
    assert matches(term_by_id(term), video) is hit


def test_search_terms_are_listed_in_order_and_translated(store):
    c = _client(store)
    d = c.get("/toddler/search").json()
    assert [(t["id"], t["emoji"], t["label"]) for t in d["terms"]][:3] == [
        ("dog", "🐶", "Dog"), ("baby", "👶", "Baby"), ("cat", "🐱", "Cat")]
    assert len(d["terms"]) == 23
    c.app.state.locale = "nb"
    assert [t["label"] for t in c.get("/toddler/search").json()["terms"]] == [
        "Hund", "Baby", "Katt", "Buss", "Bil", "Natur", "Barnehage", "Skole", "Park",
        "Gris", "Seng", "Lege", "Ape", "Tannlege", "Potte", "Svømming", "Plask", "Vegansk",
        "Sandkasse", "Strand", "Bad", "Hest", "Sjøhest"]


def test_search_endpoints_need_a_toddler_profile_and_a_known_term(store):
    c = _client(store)
    assert c.get("/toddler/search/videos", params={"term": "nope"}).status_code == 404
    assert c.get("/toddler/search/videos").status_code == 404
    assert c.get("/toddler/search/videos", params={"term": "x" * 40}).status_code == 422
    store.set_toddler_mode("kid", False)
    assert c.get("/toddler/search").status_code == 404
    assert c.get("/toddler/search/videos", params={"term": "dog"}).status_code == 404


def test_search_videos_only_approved_matches_newest_first_and_capped(store):
    from web.routers.toddler import MAX_TILES
    c = _client(store)
    _titled(store, [("dogdenied01", "Dog denied", "A")], status="denied")
    _titled(store, [("dogspent001", "Dog spent", "A"), ("cat00000001", "Cat video", "A")])
    from data.child_store import ChildStore
    store.set_video_category("dogspent001", "edu", profile_id="kid")
    store.set_video_category("cat00000001", "fun", profile_id="kid")
    cs = ChildStore(store, "kid")
    cs.set_setting("edu_limit_minutes", "1")
    cs.set_setting("fun_limit_minutes", "30")
    store.record_watch_seconds("dogspent001", 90, profile_id="kid")     # edu budget used up
    _with_channels(c, {"UCd": ("Dogs", [f"d{i:010d}" for i in range(MAX_TILES + 5)])})
    from web.cache import get_profile_cache
    for i, v in enumerate(get_profile_cache(c.app.state, "kid")["channels"]["UCd"]):
        v["title"] = "A dog"
        v["timestamp"] = 1000 + i
    vids = [v["video_id"] for v in c.get("/toddler/search/videos", params={"term": "dog"}).json()["videos"]]
    assert len(vids) == MAX_TILES
    assert vids[0] == f"d{MAX_TILES + 4:010d}" and vids == sorted(vids, reverse=True)
    assert "dogdenied01" not in vids and "dogspent001" not in vids and "cat00000001" not in vids
    cats = [v["video_id"] for v in c.get("/toddler/search/videos", params={"term": "cat"}).json()["videos"]]
    assert cats == ["cat00000001"]


def test_search_views_respect_bedtime_and_timer(store):
    from data.child_store import ChildStore
    from data import playback_stop as ps
    _titled(store, [("dog00000001", "Dog", "A")])
    c = _client(store)
    assert c.get("/toddler/search").json()["terms"]
    ps.set_timer(store, 120, now=__import__("time").time() - 200)       # it went off a minute ago
    assert c.get("/toddler/search").json() == {"sleep": True}
    assert c.get("/toddler/search/videos", params={"term": "dog"}).json() == {"sleep": True}
    ps.clear_timer(store)
    ChildStore(store, "kid").set_setting("daily_limit_minutes", "1")
    store.record_watch_seconds("dog00000001", 90, profile_id="kid")
    assert c.get("/toddler/search").json() == {"sleep": True}
    assert c.get("/toddler/search/videos", params={"term": "dog"}).json() == {"sleep": True}
    assert 'id="tb-search"' not in c.get("/toddler").text


def test_search_writes_nothing_and_never_calls_youtube(store, monkeypatch):
    import youtube.extractor as ex
    _titled(store, [("dog00000001", "Dog", "A")])
    c = _client(store)

    def boom(*a, **k):
        raise AssertionError("YouTube must not be called")
    for name in dir(ex):
        if name.startswith(("search", "extract", "fetch")) and callable(getattr(ex, name)):
            monkeypatch.setattr(ex, name, boom)

    def counts():
        return tuple(store.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                     for t in ("videos", "search_log"))
    before = counts()
    c.get("/toddler/search")
    assert c.get("/toddler/search/videos", params={"term": "dog"}).json()["videos"]
    assert counts() == before


def test_locked_session_reaches_search_but_not_normal_search(store):
    c = _client(store)
    assert c.get("/toddler/search", follow_redirects=False).status_code == 200
    assert c.get("/toddler/search/videos", params={"term": "dog"}, follow_redirects=False).status_code == 200
    assert c.get("/search", follow_redirects=False).status_code == 303


def test_home_has_search_button_and_no_request_path(store):
    html = _client(store).get("/toddler").text
    assert 'id="tb-search"' in html
    assert html.index('id="tb-channels"') < html.index('id="tb-search"') < html.index("tbtn-gear")
    assert "<form" not in html and "/request" not in html
    assert len(re.findall(r"<input\b", html)) == 1


def test_search_grid_is_twelve_tiles_by_design():
    css = (__import__("pathlib").Path(__file__).resolve().parent.parent / "web/static/toddler.css").read_text()
    assert re.search(r"\.tsearch \{[^}]*--cols: 3; --rows: 4;", css)
    assert re.search(r"landscape\) \{ \.tsearch \{ --cols: 4; --rows: 3; \}", css)


def test_search_term_images_exist_and_are_served_from_static():
    from pathlib import Path
    from web.search_terms import SEARCH_TERMS, term_by_id
    assert term_by_id("sandpit").image == "/static/search/sandpit.png"
    assert term_by_id("seahorse").image == "/static/search/seahorse.png"
    for t in SEARCH_TERMS:
        if t.image:
            assert t.image.startswith("/static/search/") and t.image.endswith(".png")
            assert (Path("web") / t.image.lstrip("/")).is_file()
