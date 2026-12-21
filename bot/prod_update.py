"""/update: ask the host to run prod/update.sh, and report the result back to the admin chat.

The bot runs inside the app container, which has no Docker and is itself replaced by an update,
so it cannot run the update itself. It drops a request file in a folder shared with the host
(BRG_UPDATE_DIR). prod/update_runner.sh on the host, run every minute, picks the request up,
runs update.sh and writes update.result there. This loop sends that result to the chat,
including after the restart the update causes.
"""

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Optional

from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

REQUEST = "update.request"
RUNNING = "update.running"
RESULT = "update.result"
RESULT_POLL_SEC = 20
_MAX_LOG_CHARS = 1500

_HEADLINES = {
    "ok": "Update finished: the app is up to date and healthy.",
    "gate": "Update stopped: the security scans found critical or high findings. Nothing was deployed.",
    "rolled_back": "Update failed: the new version was not healthy, so the previous version is running again.",
    "failed": "Update failed.",
}


def update_dir() -> Optional[Path]:
    """The folder shared with the host, or None when chat updates are not set up."""
    value = os.environ.get("BRG_UPDATE_DIR", "").strip()
    return Path(value) if value else None


def format_result(data: dict) -> str:
    """The chat message for one result file the host runner wrote."""
    status = str(data.get("status") or "failed")
    lines = [_HEADLINES.get(status, _HEADLINES["failed"])]
    if status != "ok" and data.get("exit_code") is not None:
        lines.append(f"Exit code {data['exit_code']}.")
    if data.get("started") and data.get("finished"):
        lines.append(f"Started {data['started']}, finished {data['finished']}.")
    log = str(data.get("log_tail") or "").strip()
    if log:
        lines += ["", "Last lines of the log:", log[-_MAX_LOG_CHARS:]]
    if data.get("log_file"):
        lines += ["", f"Full log on the server: {data['log_file']}"]
    return "\n".join(lines)


class UpdateMixin:
    """The /update command and the loop that reports results."""

    async def _cmd_update(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self._require_admin(update):
            return
        reply = update.effective_message.reply_text
        folder = update_dir()
        if not folder or not folder.is_dir():
            await reply(self.tr("Updates from chat are not set up on this server. See PROD_RUNBOOK.md, section Update."))
            return
        if (folder / RUNNING).exists():
            await reply(self.tr("An update is already running. I'll send the result here when it finishes."))
            return
        if (folder / REQUEST).exists():
            await reply(self.tr("An update is already queued. It starts within a minute."))
            return
        try:
            tmp = folder / f".{REQUEST}.tmp"
            tmp.write_text(time.strftime("%Y-%m-%dT%H:%M:%S%z") + "\n")
            tmp.replace(folder / REQUEST)
        except OSError as e:
            logger.error("Could not queue update: %s", type(e).__name__)
            await reply(self.tr("Could not queue the update: the request folder is not writable."))
            return
        logger.info("Update requested from chat")
        await reply(self.tr(
            "Update queued. It starts within a minute and takes a few minutes. "
            "The app restarts during it, so the site and this chat may not answer for a moment. "
            "I'll send the result here."))

    def _start_update_result_loop(self) -> None:
        if update_dir():
            self._update_result_task = asyncio.create_task(self._update_result_loop())

    async def _update_result_loop(self) -> None:
        while True:
            try:
                await self._send_update_result()
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.warning("Update result check failed: %s", type(e).__name__)
            await asyncio.sleep(RESULT_POLL_SEC)

    async def _send_update_result(self) -> bool:
        """Send and remove the host's result file, if there is one. Returns True when one was sent."""
        folder = update_dir()
        path = folder / RESULT if folder else None
        if not path or not path.is_file():
            return False
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {"status": "failed", "log_tail": "The result file could not be read."}
        await self._app.bot.send_message(chat_id=self.admin_chat_target, text=format_result(data))
        path.unlink(missing_ok=True)
        return True
