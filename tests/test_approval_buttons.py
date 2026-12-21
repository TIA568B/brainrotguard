"""Approval keyboards: plain-text labels, and the right buttons after each action."""

import asyncio
import re

from bot.core import BrainRotGuardBot
from config import AppConfig, Config
from data.video_store import VideoStore

VID = "dQw4w9WgXcQ"
# Emoji, pictographs, dingbats, arrows and the emoji variation selector.
_DECORATION = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2190-\u21FF\u2B00-\u2BFF\uFE0F]")


class _Query:
    def __init__(self):
        self.answers, self.markups = [], []

    async def answer(self, text=""):
        self.answers.append(text)

    async def edit_message_caption(self, **kw):
        self.markups.append(kw.get("reply_markup"))

    async def edit_message_text(self, **kw):
        self.markups.append(kw.get("reply_markup"))

    async def edit_message_reply_markup(self, reply_markup=None):
        self.markups.append(reply_markup)


class _SendBot:
    def __init__(self):
        self.calls = []

    async def send_message(self, **kw):
        self.calls.append(kw)


def _make_bot(tmp_path):
    store = VideoStore(str(tmp_path / "videos.db"))
    store.create_profile("default", "Default")
    bot = BrainRotGuardBot(admin_chat_id="-100123456", video_store=store,
                           config=Config(app=AppConfig(locale="en")))
    return bot, store


def _labels(markup):
    return [b.text for row in markup.inline_keyboard for b in row]


def _run(coro):
    async def _go():
        await coro
        await asyncio.sleep(0)
    asyncio.run(_go())


def test_request_buttons_are_plain_text(tmp_path):
    bot, store = _make_bot(tmp_path)
    try:
        # A second child who already has the video approved adds the Auto-approve button.
        store.create_profile("kid2", "Kid Two")
        store.add_video(VID, "Title", "Channel", profile_id="kid2")
        store.update_status(VID, "approved", profile_id="kid2")
        sender = _SendBot()
        bot._app = type("App", (), {"bot": sender})()

        _run(bot.notify_new_request({"video_id": VID, "title": "Title", "channel_name": "Channel",
                                     "duration": 60, "thumbnail_url": None}, profile_id="default"))

        labels = _labels(sender.calls[0]["reply_markup"])
        assert labels == ["Watch on YouTube", "Approve, as for Kid Two", "Approve as Educational", "Approve as Fun",
                          "Deny", "Allow the whole channel as Educational", "Allow the whole channel as Fun",
                          "Block the channel"]
        assert not [l for l in labels if _DECORATION.search(l)]
    finally:
        store.close()


def test_approve_leaves_revoke_and_move(tmp_path):
    bot, store = _make_bot(tmp_path)
    try:
        store.add_video(VID, "Title", "Channel", profile_id="default")
        q = _Query()
        _run(bot._cb_video_action(q, "approve_edu", "default", VID))
        assert _labels(q.markups[-1]) == ["Revoke", "Move to Fun"]

        _run(bot._cb_video_action(q, "setcat_fun", "default", VID))
        assert _labels(q.markups[-1]) == ["Revoke", "Move to Educational"]
        assert q.answers[-1] == "Moved to Fun"
        assert store.get_video(VID, "default")["category"] == "fun"
    finally:
        store.close()


def test_channel_allow_counts_as_approved(tmp_path):
    bot, store = _make_bot(tmp_path)
    try:
        store.add_video(VID, "Title", "Channel", profile_id="default")
        q = _Query()
        _run(bot._cb_video_action(q, "allowchan_fun", "default", VID))
        assert _labels(q.markups[-1]) == ["Revoke", "Move to Educational"]
    finally:
        store.close()


def test_deny_leaves_no_buttons(tmp_path):
    bot, store = _make_bot(tmp_path)
    try:
        store.add_video(VID, "Title", "Channel", profile_id="default")
        q = _Query()
        _run(bot._cb_video_action(q, "deny", "default", VID))
        assert q.markups[-1] is None
    finally:
        store.close()


def test_no_emoji_in_bot_text():
    """Every string passed to tr() in the bot is free of emoji, check marks and arrows."""
    import ast
    import pathlib

    found = []
    for path in pathlib.Path(__file__).resolve().parent.parent.joinpath("bot").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "tr" and node.args
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                    and (_DECORATION.search(node.args[0].value) or "\u2713" in node.args[0].value)):
                found.append(f"{path.name}:{node.lineno}: {node.args[0].value[:60]!r}")
    assert not found, "\n".join(found)
