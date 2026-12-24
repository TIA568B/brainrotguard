"""Bedtime mode: keyword matcher, window, every toddler endpoint, search AND, and /bedtime."""

import re
from datetime import datetime, timezone

import pytest

from data import bedtime as bt
from tests.test_playback_stop import _bot, _run, _web, store  # noqa: F401  (store is a fixture)
from tests.test_web_integration import _reset_limiter  # noqa: F401  (autouse: no rate limit across web tests)
from web.bedtime_terms import is_bedtime_video
from web.cache import invalidate_catalog_cache


# --- matcher ---

@pytest.mark.parametrize("title", [
    "Bedtime Stories", "Get ready for BED", "Wind down for Sleep", "Sleepy time song", "Bed  time routine",
    "Lullabies for babies", "Good night moon", "Vuggevise for de minste", "God natt, bjørn", "Sleeping beauty",
])
def test_matches(title):
    assert is_bedtime_video({"title": title})


@pytest.mark.parametrize("title", [
    "Bonfire Night Fireworks", "Bedroom tour", "Embedded systems", "Calm at the Restaurant", "Sovereign",
    "Rhubarb and custard", "",
])
def test_no_false_hits(title):
    assert not is_bedtime_video({"title": title})


def test_description_counts():
    assert is_bedtime_video({"title": "Song", "description": "A lullaby for little ones"})


# --- window ---

class _Mem:
    def __init__(self, **kv):
        self.kv = dict(kv)

    def get_setting(self, k, d=""):
        return self.kv.get(k, d)

    def set_setting(self, k, v):
        self.kv[k] = v


def _at(h, m):
    return datetime(2026, 12, 23, h, m, tzinfo=timezone.utc)


@pytest.mark.parametrize("h,m,expected", [
    (18, 29, False), (18, 30, True), (23, 59, True), (0, 0, True), (5, 59, True), (6, 0, False), (12, 0, False),
])
def test_window_default_morning(h, m, expected):
    assert bt.is_bedtime(_Mem(bedtime="18:30"), "", "", now=_at(h, m)) is expected


def test_window_ends_at_schedule_start():
    s = _Mem(bedtime="18:30")
    assert bt.is_bedtime(s, "07:30", "", now=_at(7, 0))
    assert not bt.is_bedtime(s, "07:30", "", now=_at(7, 30))


def test_off_and_default_and_garbage(monkeypatch):
    assert not bt.is_bedtime(_Mem(bedtime="off"), "", "", now=_at(22, 0))
    monkeypatch.setattr(bt, "DEFAULT_BEDTIME", "18:30")
    assert bt.is_bedtime(_Mem(), "", "", now=_at(22, 0))
    assert bt.is_bedtime(_Mem(bedtime="junk"), "", "", now=_at(22, 0))


def test_window_before_midnight_bedtime_after_morning_is_empty():
    assert not bt.in_window(600, "06:00", "06:00")
    assert bt.in_window(100, "01:00", "02:00") and not bt.in_window(200, "01:00", "02:00")


@pytest.mark.parametrize("text,out", [("6:30", "06:30"), ("18:30", "18:30"), ("24:00", None), ("18:60", None),
                                      ("soon", None), ("1830", None)])
def test_parse_hhmm(text, out):
    assert bt.parse_hhmm(text) == out


# --- web ---

def _freeze(monkeypatch, h, m):
    class _D:
        @staticmethod
        def now(tz=None):
            return datetime(2026, 12, 23, h, m, tzinfo=tz or timezone.utc)
    monkeypatch.setattr(bt, "datetime", _D)


def _videos(store):
    rows = [("bed00000001", "Bedtime Song", "A"), ("slp00000002", "Sleepy Lullaby", "A"),
            ("day00000003", "Trucks Dig", "B"), ("day00000004", "Dog Park", "B"),
            ("bed00000005", "Bed time with the dog", "B")]
    for vid, title, ch in rows:
        store.add_video(vid, title, ch, channel_id="UC" + ch, duration=60, profile_id="kid",
                        thumbnail_url=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
        store.update_status(vid, "approved", profile_id="kid")


def _ids(cards):
    return {c["video_id"] for c in cards}


def test_every_toddler_endpoint_filters_at_bedtime(store, monkeypatch):
    _videos(store)
    c = _web(store)
    store.set_setting("bedtime", "18:30")
    _freeze(monkeypatch, 12, 0)
    day = c.get("/toddler").text
    assert 'data-vid="day00000003"' in day
    _freeze(monkeypatch, 19, 0)
    home = c.get("/toddler").text
    assert re.findall(r'data-vid="([^"]+)"', home).__len__() == 3
    assert 'data-vid="day00000003"' not in home and 'data-vid="bed00000001"' in home
    assert _ids(c.get("/toddler/shuffle").json()["videos"]) == {"bed00000001", "slp00000002", "bed00000005"}
    for ch in c.get("/toddler/channels").json()["channels"]:
        got = _ids(c.get("/toddler/channel", params={"c": ch["key"]}).json()["videos"])
        assert got <= {"bed00000001", "slp00000002", "bed00000005"}
    assert c.get("/toddler/play/day00000003").status_code == 404
    ok = c.get("/toddler/play/bed00000001").json()
    assert ok["ok"] and {s["video_id"] for s in ok["suggestions"]} <= {"slp00000002", "bed00000005"}
    # search: the tile's matches AND the bedtime words ("dog" tile: only the bedtime dog video)
    assert _ids(c.get("/toddler/search/videos", params={"term": "dog"}).json()["videos"]) == {"bed00000005"}
    assert _ids(c.get("/toddler/search/videos", params={"term": "bed"}).json()["videos"]) >= {"bed00000001"}


def test_open_page_is_told_when_bedtime_starts_and_ends(store, monkeypatch):
    _videos(store)
    c = _web(store)
    store.set_setting("bedtime", "18:30")
    _freeze(monkeypatch, 18, 29)
    assert '"bedtime": false' in c.get("/toddler").text
    assert c.get("/toddler/now").json() == {"bedtime": False}
    _freeze(monkeypatch, 18, 30)
    assert c.get("/toddler/now").json() == {"bedtime": True}
    assert '"bedtime": true' in c.get("/toddler").text
    _freeze(monkeypatch, 6, 0)
    assert c.get("/toddler/now").json() == {"bedtime": False}
    for vid in ("bed00000001", "slp00000002", "bed00000005"):
        store.update_status(vid, "denied", profile_id="kid")
    invalidate_catalog_cache(c.app.state)
    _freeze(monkeypatch, 19, 0)
    assert c.get("/toddler/now").json() == {"sleep": True}
    store.set_toddler_mode("kid", False)
    assert c.get("/toddler/now").status_code == 404


def test_nothing_matching_shows_sleep(store, monkeypatch):
    store.add_video("day00000003", "Trucks Dig", "B", channel_id="UCB", duration=60, profile_id="kid")
    store.update_status("day00000003", "approved", profile_id="kid")
    c = _web(store)
    store.set_setting("bedtime", "18:30")
    _freeze(monkeypatch, 22, 0)
    assert c.get("/toddler/shuffle").json() == {"sleep": True}
    assert c.get("/toddler/play/day00000003").json()["reason"] == "sleep"


def test_off_shows_everything(store, monkeypatch):
    _videos(store)
    c = _web(store)
    store.set_setting("bedtime", "off")
    _freeze(monkeypatch, 22, 0)
    assert len(c.get("/toddler/shuffle").json()["videos"]) == 5


# --- command ---

def test_bedtime_command(store):
    bot = _bot(store)
    assert "Bedtime mode is off" in _run(bot, "bedtime")[0]     # tests turn the default off
    r = _run(bot, "bedtime", "7:15")[0]
    assert "Bedtime is 07:15" in r and "now" in r
    assert store.get_setting("bedtime") == "07:15"
    assert "Use a 24-hour time" in _run(bot, "bedtime", "late")[0]
    assert store.get_setting("bedtime") == "07:15"
    assert "off" in _run(bot, "bedtime", "off")[0]
    assert store.get_setting("bedtime") == "off"
    assert "Bedtime mode is off" in _run(bot, "bedtime")[0]


def test_bedtime_command_admin_only(store):
    bot = _bot(store)
    _run(bot, "bedtime", "20:00", user="999")
    assert store.get_setting("bedtime", "") == ""
