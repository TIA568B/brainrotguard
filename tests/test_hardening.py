"""Tests for audit fixes 1-5: hashed PINs, https-only cookie flag, non-root image, localhost bind, strict CSP."""

import re
import sqlite3
from pathlib import Path

import pytest
import yaml

from data.pinhash import hash_pin, is_hashed, verify_pin
from data.video_store import VideoStore
from tests.test_web_integration import AppClient, _create_test_app, _login
from web.shared import limiter
from utils import env_flag
from web.middleware import SecurityHeadersMiddleware, build_csp

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _no_limiter():
    limiter.enabled = False
    yield
    limiter.enabled = True


# --- 1. PIN hashing ---

def test_hash_pin_roundtrip_and_salt():
    h1, h2 = hash_pin("1234"), hash_pin("1234")
    assert h1 != h2 and is_hashed(h1)
    assert verify_pin("1234", h1) and not verify_pin("1235", h1)
    assert "1234" not in h1


def test_empty_pin_means_no_pin():
    assert hash_pin("") == ""
    assert not verify_pin("", "")


def test_create_and_update_store_hash_only(tmp_path):
    db = tmp_path / "a.db"
    s = VideoStore(db_path=str(db))
    s.create_profile("a", "A", pin="4321")
    raw = sqlite3.connect(db).execute("SELECT pin FROM profiles WHERE id='a'").fetchone()[0]
    assert is_hashed(raw) and "4321" not in raw
    s.update_profile("a", pin="8765")
    raw = sqlite3.connect(db).execute("SELECT pin FROM profiles WHERE id='a'").fetchone()[0]
    assert is_hashed(raw) and s.verify_profile_pin("a", "8765") and not s.verify_profile_pin("a", "4321")
    s.update_profile("a", pin="")
    assert s.get_profile("a")["pin"] == ""
    s.close()


def test_legacy_plaintext_pin_migrates_on_first_login(tmp_path):
    db = tmp_path / "b.db"
    s = VideoStore(db_path=str(db))
    s.create_profile("old", "Old")
    s.conn.execute("UPDATE profiles SET pin='5555' WHERE id='old'")   # as written by an old version
    s.conn.commit()
    assert not s.verify_profile_pin("old", "0000")
    assert s.get_profile("old")["pin"] == "5555"                       # failed login does not migrate
    app = _create_test_app(s, pin="5555")
    c = AppClient(app)
    _login(c, "5555")
    assert c.get("/", follow_redirects=False).status_code == 200
    assert is_hashed(s.get_profile("old")["pin"])
    s.close()


# --- 2. https-only cookie flag ---

def test_env_flag(monkeypatch):
    monkeypatch.delenv("BRG_HTTPS_ONLY", raising=False)
    assert env_flag("BRG_HTTPS_ONLY", True) is True
    for off in ("0", "false", "NO", "off"):
        monkeypatch.setenv("BRG_HTTPS_ONLY", off)
        assert env_flag("BRG_HTTPS_ONLY", True) is False
    monkeypatch.setenv("BRG_HTTPS_ONLY", "1")
    assert env_flag("BRG_HTTPS_ONLY", True) is True


def test_main_wires_https_only_flag():
    src = (ROOT / "main.py").read_text()
    assert 'https_only=env_flag("BRG_HTTPS_ONLY", True)' in src


# --- 3 + 4. image and compose ---

def test_dockerfile_runs_non_root_without_gosu():
    df = (ROOT / "Dockerfile").read_text()
    assert re.search(r"^USER\s+999", df, re.M)
    assert "gosu" not in df and not (ROOT / "entrypoint.sh").exists()


def test_compose_binds_localhost_and_non_root():
    svc = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]["brainrotguard"]
    assert svc["ports"] == ["127.0.0.1:8080:8080"]
    assert str(svc["user"]).startswith("999")


# --- 5. CSP ---

def _csp_app(tmp_path):
    s = VideoStore(db_path=str(tmp_path / "c.db"))
    s.create_profile("default", "Kid", pin="1234")
    app = _create_test_app(s)
    app.add_middleware(SecurityHeadersMiddleware)
    return s, AppClient(app)


def test_csp_header_strict(tmp_path):
    s, c = _csp_app(tmp_path)
    csp = c.get("/login").headers["content-security-policy"]
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    assert "frame-ancestors 'none'" in csp and "form-action 'self'" in csp
    assert "ko-fi" not in csp
    s.close()


def test_csp_nonce_matches_every_inline_script(tmp_path):
    s, c = _csp_app(tmp_path)
    _login(c)
    resp = c.get("/")
    nonce = re.search(r"'nonce-([^']+)'", resp.headers["content-security-policy"]).group(1)
    tags = re.findall(r"<script\b[^>]*>", resp.text)
    inline = [t for t in tags if "src=" not in t]
    assert inline and all(f'nonce="{nonce}"' in t for t in inline)
    nonce2 = re.search(r"'nonce-([^']+)'", c.get("/").headers["content-security-policy"]).group(1)
    assert nonce != nonce2
    s.close()


def test_build_csp_has_nonce():
    assert "'nonce-abc'" in build_csp("abc")


def test_templates_have_no_inline_handlers_styles_or_kofi():
    for f in (ROOT / "web" / "templates").glob("*.html"):
        text = f.read_text()
        assert not re.search(r'\sstyle="', text), f.name
        assert not re.search(r'\son[a-z]+="', text), f.name
        assert "ko-fi" not in text, f.name
        for tag in re.findall(r"<script\b[^>]*>", text):
            assert "nonce=" in tag or "src=" in tag, (f.name, tag)
        assert "<style" not in text, f.name


def test_proxy_headers_trusted_only_from_proxy():
    src = (ROOT / "main.py").read_text()
    assert "proxy_headers=True" in src and 'BRG_FORWARDED_ALLOW_IPS", "127.0.0.1"' in src
    svc = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert any("BRG_FORWARDED_ALLOW_IPS=172.30.0.1" == e for e in svc["services"]["brainrotguard"]["environment"])
    assert svc["networks"]["brainrotguard"]["ipam"]["config"][0]["gateway"] == "172.30.0.1"
