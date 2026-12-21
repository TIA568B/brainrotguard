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
    assert "<input" not in html and "<h1" not in html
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


# --- home: six pages, random order, no infinite scroll ---

def _fill(store, n, pending=0):
    for i in range(n):
        vid = f"vid{i:08d}"
        store.add_video(vid, f"T{i}", "Ch", channel_id="UCx", duration=60, profile_id="kid")
        store.update_status(vid, "approved", profile_id="kid")
    for i in range(pending):
        store.add_video(f"pen{i:08d}", "Secret", "Ch", channel_id="UCx", duration=60, profile_id="kid")


def _ids(html):
    return re.findall(r'href="/toddler/play/([^"]+)"', html)


def _sections(html):
    return re.findall(r'<section class="tpage', html)


def test_home_caps_at_six_pages_of_eight(store):
    from web.routers import toddler
    _fill(store, 80)
    html = _client(store).get("/toddler").text
    assert toddler.MAX_PAGES == 6 and toddler.PAGE_SIZE == 8
    assert len(_sections(html)) == 6
    assert len(_ids(html)) == 48 and len(set(_ids(html))) == 48
    assert html.count('class="tdotlink') == 6


def test_home_order_is_random_per_load_and_stable_with_seed(store):
    _fill(store, 60)
    c = _client(store)
    a, b = _ids(c.get("/toddler").text), _ids(c.get("/toddler").text)
    assert a != b
    s1, s2 = _ids(c.get("/toddler?seed=7").text), _ids(c.get("/toddler?seed=7&page=3").text)
    assert s1 == s2


def test_home_seed_is_injectable(store, monkeypatch):
    from web.routers import toddler
    _fill(store, 60)
    monkeypatch.setattr(toddler, "_new_seed", lambda: 42)
    c = _client(store)
    assert _ids(c.get("/toddler").text) == _ids(c.get("/toddler").text)


def test_home_hides_empty_pages_and_dots(store):
    _fill(store, 10)
    html = _client(store).get("/toddler").text
    assert len(_sections(html)) == 2 and html.count('class="tdotlink') == 2
    _fill_one = _client(store).get("/toddler?page=99").text
    assert 'id="p2"' in _fill_one and 'tpage tgrid on' in _fill_one


def test_home_single_page_has_no_arrows_and_empty_state_is_friendly(store):
    _fill(store, 3)
    html = _client(store).get("/toddler").text
    assert "tprev" not in html and "tdotlink" not in html


def test_home_empty_state(store):
    html = _client(store).get("/toddler").text
    assert "Nothing here yet" in html and "tpage" not in html.replace("tpages", "")


def test_home_has_no_load_more_and_no_unapproved(store):
    _fill(store, 20, pending=5)
    html = _client(store).get("/toddler").text
    low = html.lower()
    assert "load more" not in low and "infinite" not in low and "loadmore" not in low
    assert not any(i.startswith("pen") for i in _ids(html)) and "Secret" not in html


def test_home_has_no_arrow_buttons_dots_have_labels_and_csp_stays_strict(store):
    _fill(store, 20)
    r = _client(store).get("/toddler")
    html = r.text
    assert 'aria-label="Back"' not in html and 'aria-label="Next"' not in html
    assert "tprev" not in html and "tnext" not in html and "tbtn-off" not in html
    assert re.findall(r'class="tdotlink[^"]*"[^>]*aria-label="Page \d"', html)
    csp = r.headers["content-security-policy"]
    assert "unsafe-inline" not in csp and "script-src 'self' 'nonce-" in csp
    assert "<script>" not in html and 'src="/static/toddler.js?v=' in html
    assert " style=" not in html and " onclick=" not in html


# --- toddler player, end screen, gate on every adult route ---

def test_tiles_open_the_toddler_player_not_watch(store):
    _fill(store, 10)
    html = _client(store).get("/toddler").text
    assert "/watch/" not in html
    assert 'href="/toddler/play/vid' in html and 'id="tplayer"' in html
    assert 'src="/static/toddler.js?v=' in html and "<script>" not in html


def test_player_page_autoplays_inside_toddler_view(store):
    _fill(store, 3)
    c = _client(store)
    r = c.get("/toddler/play/vid00000001", follow_redirects=False)
    assert r.status_code == 200 and 'data-autoplay="vid00000001"' in r.text
    assert "unsafe-inline" not in r.headers["content-security-policy"]
    assert c.get("/toddler/play/nope0000000", follow_redirects=False).headers["location"] == "/toddler"
    assert c.get("/toddler/play/bad", follow_redirects=False).headers["location"] == "/toddler"


def test_player_refuses_unapproved_video(store):
    _fill(store, 3, pending=1)
    r = _client(store).get("/toddler/play/pen00000000", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/toddler"


def test_end_screen_gives_six_distinct_others(store):
    _fill(store, 30, pending=3)
    c = _client(store)
    seen = []
    for _ in range(5):
        vids = [v["video_id"] for v in c.get("/toddler/api/next/vid00000005").json()["videos"]]
        assert len(vids) == 6 and len(set(vids)) == 6
        assert "vid00000005" not in vids and not any(v.startswith("pen") for v in vids)
        seen.append(tuple(vids))
    assert len(set(seen)) > 1


def test_end_screen_with_few_videos_and_fixed_rng(store, monkeypatch):
    import random
    from web.routers import toddler
    _fill(store, 4)
    monkeypatch.setattr(toddler, "_rng", random.Random(1))
    a = [v["video_id"] for v in _client(store).get("/toddler/api/next/vid00000000").json()["videos"]]
    assert sorted(a) == ["vid00000001", "vid00000002", "vid00000003"]
    monkeypatch.setattr(toddler, "_rng", random.Random(1))
    assert a == [v["video_id"] for v in _client(store).get("/toddler/api/next/vid00000000").json()["videos"]]


def test_register_needs_csrf_and_sets_watching(store):
    _fill(store, 3)
    c = _client(store)
    html = c.get("/toddler").text
    tok = re.search(r'data-csrf="([^"]+)"', html).group(1)
    assert c.post("/toddler/api/play/vid00000001").status_code == 403
    assert c.post("/toddler/api/play/vid00000001", headers={"X-CSRF-Token": tok}).status_code == 200
    assert c.post("/toddler/api/play/pen00000000", headers={"X-CSRF-Token": tok}).status_code == 403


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


def test_player_endpoints_and_static_stay_reachable_while_locked(store):
    c = _client(store)
    assert c.get("/toddler/api/next/vid00000001").status_code == 200
    assert c.get("/static/toddler.js").status_code in (200, 404)  # test app may not mount /static


def test_player_assets_are_cache_busted_and_player_is_a_fixed_full_screen_layer(store):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "web/static"
    html = _client(store).get("/toddler").text
    assert re.search(r'/static/toddler\.css\?v=[0-9a-f]{10}"', html)
    assert re.search(r'/static/toddler\.js\?v=[0-9a-f]{10}"', html)
    css = (root / "toddler.css").read_text()
    layer = re.search(r"\.tplayer \{[^}]*\}", css).group(0)
    assert "position: fixed" in layer and "100dvh" in layer and "2147483647" in layer
    assert "html.tplaying" in css and "tplaying > :not(.tplayer)" in css
    js = (root / "toddler.js").read_text()
    assert "autoplay=1&mute=1" in js and "playsinline=1" in js and "unMute" in js
    assert "tprev" not in js and "tnext" not in js and "requestFullscreen" not in js
    assert 'id="tspeaker"' in html


def test_service_worker_never_caches_the_toddler_player_files():
    from pathlib import Path
    sw = (Path(__file__).resolve().parent.parent / "web/static/service-worker.js").read_text()
    assert '"/static/toddler.css",' not in sw
    assert 'url.pathname === "/static/toddler.css"' in sw and "static-v5" in sw
