"""Home-screen app (PWA): manifest, icons, service worker, offline page, standalone safety on toddler pages."""

import json
import re
import struct

import pytest

from tests.test_toddler import _client, _open_gate, _clean, store  # noqa: F401  (fixtures)
from web.shared import static_dir


def _png_size(name):
    data = (static_dir / name).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_manifest_served_and_valid(store):
    c = _client(store)
    r = c.get("/manifest.webmanifest")
    assert r.status_code == 200 and "application/manifest+json" in r.headers["content-type"]
    m = json.loads(r.text)
    assert m["name"] == "KidSafe" and m["short_name"] == "KidSafe"
    assert m["start_url"].startswith("/toddler?") and m["scope"] == "/"
    assert m["display"] == "standalone" and m["display_override"] == ["fullscreen", "standalone"]
    assert m["orientation"] == "any"
    assert m["theme_color"] == m["background_color"] == "#000000"
    purposes = {(i["sizes"], i.get("purpose")) for i in m["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= purposes


def test_manifest_icons_exist_with_right_size(store):
    c = _client(store)
    for icon in json.loads(c.get("/manifest.webmanifest").text)["icons"]:
        w, h = map(int, icon["sizes"].split("x"))
        assert icon["src"].startswith("/static/")
        assert _png_size(icon["src"][len("/static/"):]) == (w, h)
        assert c.get(icon["src"]).status_code == 200
    assert _png_size("apple-touch-icon.png") == (180, 180)


def test_manifest_works_without_login(store):
    from tests.test_web_integration import AppClient, _create_test_app
    c = AppClient(_create_test_app(store))
    assert c.get("/manifest.webmanifest", follow_redirects=False).status_code == 200


@pytest.mark.parametrize("path", ["/toddler", "/toddler/gate"])
def test_toddler_pages_have_pwa_tags_and_registration(store, path):
    h = _client(store).get(path).text
    assert 'rel="manifest" href="/manifest.webmanifest"' in h
    assert 'rel="apple-touch-icon" href="/static/apple-touch-icon.png"' in h
    assert 'name="apple-mobile-web-app-capable" content="yes"' in h
    assert 'name="apple-mobile-web-app-status-bar-style" content="black-translucent"' in h
    assert 'name="apple-mobile-web-app-title" content="KidSafe"' in h
    assert "viewport-fit=cover" in h
    assert '<script src="/static/pwa.js"></script>' in h


def test_register_script_and_normal_pages(store):
    js = (static_dir / "pwa.js").read_text()
    assert 'register("/service-worker.js"' in js and 'scope: "/"' in js
    c = _client(store)
    store.set_toddler_mode("kid", False)
    h = c.get("/").text
    assert "viewport-fit=cover" in h and 'content="KidSafe"' in h
    assert "serviceWorker.register" in h


def test_service_worker_scope_and_rules(store):
    c = _client(store)
    r = c.get("/service-worker.js")
    assert r.headers["service-worker-allowed"] == "/"
    sw = r.text
    assert "/static/offline.html" in sw
    # toddler files and APIs are never cached; navigations are network-first
    assert 'url.pathname === "/static/toddler.css" || url.pathname === "/static/toddler.js"' in sw
    assert '"/static/toddler.css"' not in sw.split("STATIC_ASSETS")[1].split("];")[0]
    assert not re.search(r'startsWith\("/(api|toddler)', sw)
    assert "/api/" not in sw.split("STATIC_ASSETS")[1].split("];")[0]
    assert "handleNavigation" in sw


def test_offline_page_is_picture_only():
    html = (static_dir / "offline.html").read_text()
    assert "/static/offline.png" in html
    assert "<a " not in html and "target=" not in html
    assert _png_size("offline.png") == (512, 512)
    assert (static_dir / "offline.css").exists() and (static_dir / "offline.js").exists()
    assert "style=" not in html and "<style" not in html


def test_toddler_pages_have_way_home_and_no_new_windows(store):
    c = _client(store)
    pages = {"/toddler/gate": c.get("/toddler/gate").text}
    _open_gate(c)
    pages["/toddler/settings"] = c.get("/toddler/settings").text
    store_vid = None  # play page needs an approved video; the player partial is also on /toddler
    pages["/toddler"] = c.get("/toddler").text
    for path, h in pages.items():
        assert "target=" not in h, path
        assert "window.open" not in h, path
        if path != "/toddler":
            assert 'href="/toddler"' in h, path
    assert 'id="thome"' in pages["/toddler"] and 'href="/toddler"' in pages["/toddler"]
    js = (static_dir / "toddler.js").read_text()
    assert "window.open" not in js and "_blank" not in js


def test_csp_allows_manifest_and_worker(store):
    from web.middleware import build_csp
    csp = build_csp("n")
    assert "manifest-src 'self'" in csp and "worker-src 'self'" in csp
