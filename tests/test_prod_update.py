"""/update: the bot queues a request for the host, and reports the result the host writes."""

import asyncio
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

from bot.prod_update import REQUEST, RESULT, RUNNING, format_result
from bot.telegram_bot import BrainRotGuardBot
from config import AppConfig, Config
from data.video_store import VideoStore

ADMIN = "-100123456"
REPO = Path(__file__).resolve().parent.parent


class _Msg:
    def __init__(self):
        self.replies = []

    async def reply_text(self, text, **_kw):
        self.replies.append(text)


class _SendBot:
    def __init__(self):
        self.calls = []

    async def send_message(self, **kw):
        self.calls.append(kw)


def _bot(tmp_path):
    store = VideoStore(str(tmp_path / "videos.db"))
    store.create_profile("default", "Default")
    bot = BrainRotGuardBot(bot_token="token", admin_chat_id=ADMIN, video_store=store,
                           config=Config(app=AppConfig(locale="en")))
    bot._app = SimpleNamespace(bot=_SendBot())
    return bot


def _send(bot, chat=ADMIN, user=ADMIN):
    msg = _Msg()
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=chat), effective_user=SimpleNamespace(id=user),
                             effective_message=msg, message=msg, callback_query=None)
    asyncio.run(bot._cmd_update(update, SimpleNamespace(args=[])))
    return msg.replies


def test_update_is_a_registered_command():
    assert BrainRotGuardBot._COMMANDS["update"] == "_cmd_update"


def test_update_queues_one_request(tmp_path, monkeypatch):
    folder = tmp_path / "requests"
    folder.mkdir()
    monkeypatch.setenv("BRG_UPDATE_DIR", str(folder))
    bot = _bot(tmp_path)
    assert "queued" in _send(bot)[0]
    assert (folder / REQUEST).is_file()
    assert "already queued" in _send(bot)[0]
    (folder / REQUEST).rename(folder / RUNNING)
    assert "already running" in _send(bot)[0]


def test_update_needs_admin(tmp_path, monkeypatch):
    folder = tmp_path / "requests"
    folder.mkdir()
    monkeypatch.setenv("BRG_UPDATE_DIR", str(folder))
    replies = _send(_bot(tmp_path), chat="555", user="555")
    assert replies == ["This bot is for the parent/admin only."]
    assert not (folder / REQUEST).exists()


def test_update_not_set_up(tmp_path, monkeypatch):
    monkeypatch.delenv("BRG_UPDATE_DIR", raising=False)
    assert "not set up" in _send(_bot(tmp_path))[0]
    monkeypatch.setenv("BRG_UPDATE_DIR", str(tmp_path / "missing"))
    assert "not set up" in _send(_bot(tmp_path))[0]


def test_update_folder_not_writable(tmp_path, monkeypatch):
    folder = tmp_path / "requests"
    folder.mkdir()
    folder.chmod(0o500)
    monkeypatch.setenv("BRG_UPDATE_DIR", str(folder))
    try:
        if os.access(folder, os.W_OK):      # root ignores the mode bits
            return
        assert "not writable" in _send(_bot(tmp_path))[0]
    finally:
        folder.chmod(0o700)


def test_result_is_sent_once_and_removed(tmp_path, monkeypatch):
    folder = tmp_path / "requests"
    folder.mkdir()
    monkeypatch.setenv("BRG_UPDATE_DIR", str(folder))
    (folder / RESULT).write_text(json.dumps({"status": "gate", "exit_code": 1, "log_tail": "gate counts: 2"}))
    bot = _bot(tmp_path)
    assert asyncio.run(bot._send_update_result()) is True
    assert asyncio.run(bot._send_update_result()) is False
    (call,) = bot._app.bot.calls
    assert call["chat_id"] == bot.admin_chat_target
    assert call["text"].startswith("Update stopped: the security scans")
    assert "gate counts: 2" in call["text"]
    assert not (folder / RESULT).exists()


def test_format_result():
    assert format_result({"status": "ok", "exit_code": 0}).startswith("Update finished")
    text = format_result({"status": "rolled_back", "exit_code": 1, "log_file": "/x/update.log"})
    assert "previous version is running again" in text and "Exit code 1." in text and "/x/update.log" in text
    assert format_result({"status": "weird"}).startswith("Update failed.")
    assert len(format_result({"status": "failed", "log_tail": "x" * 10000})) < 2000


def _runner_copy(tmp_path, update_script: str) -> Path:
    """A copy of prod/ with a stand-in update.sh, so the real runner script can run here."""
    prod = tmp_path / "prod"
    prod.mkdir()
    for name in ("update_runner.sh", "lib.sh"):
        (prod / name).write_text((REPO / "prod" / name).read_text())
    (prod / "update.sh").write_text("#!/usr/bin/env bash\n" + update_script)
    for name in ("update_runner.sh", "update.sh"):
        (prod / name).chmod(0o755)
    (prod / "requests").mkdir()
    return prod


def _run_runner(prod):
    subprocess.run([str(prod / "update_runner.sh")], check=True, timeout=30)


def test_runner_does_nothing_without_a_request(tmp_path):
    prod = _runner_copy(tmp_path, "touch \"$(dirname \"$0\")/ran\"\n")
    _run_runner(prod)
    assert not (prod / "ran").exists()
    assert not (prod / "requests" / RESULT).exists()


def test_runner_runs_update_and_writes_the_result(tmp_path):
    prod = _runner_copy(tmp_path, 'echo "gate counts (critical+high): {}"\necho "update ok"\n')
    (prod / "requests" / REQUEST).write_text("now\n")
    _run_runner(prod)
    data = json.loads((prod / "requests" / RESULT).read_text())
    assert data["status"] == "ok" and data["exit_code"] == 0
    assert data["log_tail"].endswith("update ok")
    assert Path(data["log_file"]).is_file()
    assert not (prod / "requests" / REQUEST).exists()
    assert not (prod / "requests" / RUNNING).exists()


def test_runner_reports_gate_failure_and_clears_a_stale_marker(tmp_path):
    prod = _runner_copy(tmp_path, 'echo "GATE FAILED: critical/high findings. Not deploying."\nexit 1\n')
    (prod / "requests" / RUNNING).write_text("")        # left by a run that never finished
    _run_runner(prod)
    assert not (prod / "requests" / RUNNING).exists()
    (prod / "requests" / REQUEST).write_text("now\n")
    _run_runner(prod)
    data = json.loads((prod / "requests" / RESULT).read_text())
    assert data["status"] == "gate" and data["exit_code"] == 1
