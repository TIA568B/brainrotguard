"""/top: most watched channels and videos over a period, per child."""

import asyncio
from types import SimpleNamespace

import pytest

from bot.core import BrainRotGuardBot
from config import AppConfig, Config
from data.video_store import VideoStore

ADMIN = "-100123456"


@pytest.fixture
def store(tmp_path):
    s = VideoStore(db_path=str(tmp_path / "t.db"))
    s.create_profile("default", "Default")
    yield s
    s.close()


def _watch(store, vid, title, channel, cid, seconds, when="datetime('now')"):
    if not store.get_video(vid):
        store.add_video(vid, title, channel, channel_id=cid, duration=600)
    store.conn.execute(f"INSERT INTO watch_log (video_id, duration, watched_at, profile_id) VALUES (?, ?, {when}, 'default')",
                       (vid, seconds))
    store.conn.commit()


def _run(store, *args, user=ADMIN):
    bot = BrainRotGuardBot(admin_chat_id=ADMIN, video_store=store, config=Config(app=AppConfig(locale="en")))
    replies = []

    async def reply_text(text, **_kw):
        replies.append(text)
    msg = SimpleNamespace(reply_text=reply_text)
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=user), effective_user=SimpleNamespace(id=user),
                             effective_message=msg, message=msg, callback_query=None)
    asyncio.run(bot._cmd_top(update, SimpleNamespace(args=list(args))))
    return replies


def test_store_ranks_channels_and_videos(store):
    _watch(store, "a0000000001", "Alpha", "Bluey", "UCb", 600)
    _watch(store, "a0000000002", "Beta", "Bluey", "UCb", 300)
    _watch(store, "a0000000003", "Gamma", "Numberblocks", "UCn", 840)
    _watch(store, "a0000000003", "Gamma", "Numberblocks", "UCn", 120)
    channels, videos, total = store.get_top_watched("2000-01-01", "2100-01-01")
    assert round(total) == 31
    assert [(c["name"], round(c["minutes"]), c["videos"]) for c in channels] == [("Numberblocks", 16, 1), ("Bluey", 15, 2)]
    assert [v["video_id"] for v in videos] == ["a0000000003", "a0000000001", "a0000000002"]


def test_top_command_lists_the_period(store):
    _watch(store, "a0000000001", "Alpha *song*", "Bluey", "UCb", 3900)
    _watch(store, "a0000000002", "Old one", "Old Channel", "UCo", 3000, when="datetime('now', '-20 days')")
    text = _run(store)[0]
    assert "Most watched, the last 7 days" in text
    assert "1. **Bluey** · 1 h 5 min · 1 video" in text
    assert "1. Alpha \\*song\\*" in text and "1 h 5 min watched in total" in text
    assert "Old one" not in text
    assert "Old one" in _run(store, "30")[0]
    assert "Most watched, today" in _run(store, "today")[0]


def test_top_command_empty_bad_arg_and_admin_only(store):
    assert "Nothing watched yet" in _run(store)[0]
    assert _run(store, "soon")[0].startswith("Use /top")
    assert not any("Most watched" in r for r in _run(store, user="999"))


def test_top_is_registered():
    assert BrainRotGuardBot._COMMANDS["top"] == "_cmd_top"
