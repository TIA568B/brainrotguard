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
