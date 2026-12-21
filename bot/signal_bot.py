"""Signal backend for parent approvals and admin commands, via signal-cli's JSON-RPC HTTP daemon.

The Telegram bot's handlers are reused unchanged: this module gives them the small part of the
python-telegram-bot surface they use (reply_text, send_message, callback queries, edits) and maps
it onto Signal text messages.

- Inline buttons become numbered reply codes: "A 12" approves request #12, "D 12" denies, "12 4"
  presses button 4 of message #12. Codes are single use and expire.
- Input is accepted ONLY from allow-listed admin numbers (BRG_SIGNAL_ADMIN), and only in:
  the approvals group (BRG_SIGNAL_GROUP_ID), a direct message to the KidSafe number, or a
  "Note to Self" when signal-cli is linked to an admin's own account. A stranger added to the group,
  every other group, and every other sender are dropped without being read or logged.
- With a group configured, notifications go to the group so every admin can approve.
- Replays are dropped (duplicate or stale timestamps) and each sender is rate limited.

Env: BRG_SIGNAL_URL (default http://signal-cli:8080), BRG_SIGNAL_ACCOUNT (E.164 number of the
signal-cli account), BRG_SIGNAL_ADMIN (comma list of E.164 admin numbers; defaults to the account),
BRG_SIGNAL_GROUP_ID (optional base64 group id: approvals go there; set by prod/signal_make_group.sh).
"""

import asyncio
import collections
import itertools
import json
import logging
import os
import re
import time
from types import SimpleNamespace
from typing import Optional

import httpx
from telegram import InlineKeyboardMarkup

from bot.telegram_bot import BrainRotGuardBot

logger = logging.getLogger(__name__)

E164 = re.compile(r"^\+[1-9]\d{6,14}$")
GROUP_ID = re.compile(r"^[A-Za-z0-9+/=_-]{16,100}$")
MAX_TEXT_IN = 500          # longer inbound messages are cut
MAX_TEXT_OUT = 6000
MAX_AGE_S = 600            # older envelopes (e.g. SSE replays after a restart) are ignored
RATE_PER_MIN = 20
CODE_TTL_S = 86400
MAX_CODES = 300
_ALIASES = {"approve_fun": "A", "approve": "A", "approve_edu": "E", "deny": "D",
            "revoke": "R", "blockchan": "B", "autoapprove": "Y"}
_CODE_LETTER = re.compile(r"^\s*([A-Za-z])\s*#?(\d{1,6})\s*$")
_CODE_NUM = re.compile(r"^\s*#?(\d{1,6})[\s.](\d{1,2})\s*$")


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def signal_config_from_env(env=os.environ) -> Optional[dict]:
    """Return {"url", "account", "admins"} or None when Signal is not configured or invalid."""
    account = env.get("BRG_SIGNAL_ACCOUNT", "").strip()
    if not account:
        return None
    if not E164.match(account):
        logger.warning("BRG_SIGNAL_ACCOUNT is not an E.164 number: Signal backend disabled")
        return None
    admins = [a.strip() for a in (env.get("BRG_SIGNAL_ADMIN", "") or account).split(",") if a.strip()]
    bad = [a for a in admins if not E164.match(a)]
    if bad or not admins:
        logger.warning("BRG_SIGNAL_ADMIN has %d invalid number(s): Signal backend disabled", len(bad))
        return None
    url = env.get("BRG_SIGNAL_URL", "http://signal-cli:8080").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        logger.warning("BRG_SIGNAL_URL must be http(s): Signal backend disabled")
        return None
    group = env.get("BRG_SIGNAL_GROUP_ID", "").strip()
    if group and not GROUP_ID.match(group):
        logger.warning("BRG_SIGNAL_GROUP_ID is not a base64 group id: Signal backend disabled")
        return None
    return {"url": url, "account": account, "admins": admins, "group": group}


def group_chat(group_id: str) -> str:
    """Internal chat id for a Signal group (phone numbers start with '+', groups with 'group:')."""
    return f"group:{group_id}"


# ---------------------------------------------------------------------------
# Text rendering
# ---------------------------------------------------------------------------

def _find_unescaped(text: str, ch: str, start: int) -> int:
    i = start
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == ch:
            return i
        i += 1
    return -1


def md2_to_plain(text: str) -> str:
    """Telegram MarkdownV2 -> plain text: drop formatting marks, keep escaped literals, show links."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            out.append(text[i + 1])
            i += 2
            continue
        if c in "*_~`|":
            i += 1
            continue
        if c == "[":
            j = _find_unescaped(text, "]", i + 1)
            if j != -1 and j + 1 < n and text[j + 1] == "(":
                k = _find_unescaped(text, ")", j + 2)
                if k != -1:
                    label = md2_to_plain(text[i + 1:j])
                    url = re.sub(r"\\(.)", r"\1", text[j + 2:k])
                    out.append(label if label == url else f"{label}: {url}")
                    i = k + 1
                    continue
        out.append(c)
        i += 1
    return "".join(out)


class ReplyCodes:
    """Numbered, single-use reply codes standing in for inline keyboard buttons."""

    def __init__(self, ttl: int = CODE_TTL_S, max_refs: int = MAX_CODES):
        self.ttl, self.max_refs = ttl, max_refs
        self._refs: "collections.OrderedDict[int, dict]" = collections.OrderedDict()
        self._seq = itertools.count(1)

    def register(self, chat: str, markup) -> tuple[int, str]:
        """Return (ref, text block). ref is 0 when the markup has no actionable button."""
        actions, links = [], []
        for row in getattr(markup, "inline_keyboard", ()) or ():
            for b in row:
                if getattr(b, "url", None):
                    links.append(f"{b.text.strip()}: {b.url}")
                elif b.callback_data and b.callback_data != "noop" and b.text.strip():
                    actions.append((b.text.strip(), b.callback_data))
        if not actions:
            return 0, "\n".join(links)
        ref = next(self._seq)
        self._refs[ref] = {"chat": chat, "actions": actions, "t": time.time()}
        while len(self._refs) > self.max_refs:
            self._refs.popitem(last=False)
        used, lines = set(), [f"#{ref} reply with:"]
        for idx, (label, data) in enumerate(actions, 1):
            letter = _ALIASES.get(data.split(":", 1)[0])
            if letter and letter not in used:
                used.add(letter)
                lines.append(f"  {letter} {ref} = {label}")
            else:
                lines.append(f"  {ref} {idx} = {label}")
        return ref, "\n".join(links + lines)

    @staticmethod
    def looks_like_code(text: str) -> bool:
        return bool(_CODE_LETTER.match(text) or _CODE_NUM.match(text))

    def resolve(self, chat: str, text: str) -> Optional[str]:
        """callback_data for a reply code, or None. A used or expired code is gone."""
        m = _CODE_LETTER.match(text)
        n = _CODE_NUM.match(text) if not m else None
        if not (m or n):
            return None
        ref = int((m or n).group(2) if m else n.group(1))
        rec = self._refs.get(ref)
        if not rec or rec["chat"] != chat:
            return None
        if time.time() - rec["t"] > self.ttl:
            del self._refs[ref]
            return None
        data = None
        if m:
            letter = m.group(1).upper()
            for _label, d in rec["actions"]:
                if _ALIASES.get(d.split(":", 1)[0]) == letter:
                    data = d
                    break
        else:
            idx = int(n.group(2))
            if 1 <= idx <= len(rec["actions"]):
                data = rec["actions"][idx - 1][1]
        if data is not None:
            del self._refs[ref]      # single use
        return data


# ---------------------------------------------------------------------------
# Inbound filter, replay and rate limits
# ---------------------------------------------------------------------------

def _group_id(msg: dict) -> Optional[str]:
    g = msg.get("groupInfo") or msg.get("groupV2") or {}
    return (g.get("groupId") or g.get("id")) if isinstance(g, dict) else None


def extract_admin_text(event: dict, account: str, admins: list[str],
                       group: str = "") -> Optional[tuple[str, str, str, int]]:
    """(chat, sender, text, timestamp_ms) for an allowed message, else None. Never logs content.

    Allowed: an admin writing in the configured group; an admin's direct message; an admin's own
    Note to Self when the account is linked to them. Everything else is None."""
    obj = event
    if isinstance(obj.get("params"), dict):
        obj = obj["params"]
    if isinstance(obj.get("result"), dict):
        obj = obj["result"]
    if obj.get("account") and obj["account"] != account:
        return None
    env = obj.get("envelope")
    if not isinstance(env, dict):
        return None
    src = env.get("sourceNumber") or env.get("source")
    if src not in admins:
        return None                      # sender allow-list first: a stranger in the group is dropped here
    dm = env.get("dataMessage")
    if isinstance(dm, dict):
        gid = _group_id(dm)
        if gid is not None:
            if not group or gid != group:
                return None              # any other group
            chat = group_chat(group)
        else:
            chat = src
        text, ts = dm.get("message"), dm.get("timestamp") or env.get("timestamp")
    else:
        sent = (env.get("syncMessage") or {}).get("sentMessage")
        if not isinstance(sent, dict) or src != account:
            return None
        gid = _group_id(sent)
        dest = sent.get("destinationNumber") or sent.get("destination")
        if gid is not None:
            if not group or gid != group:
                return None
            chat = group_chat(group)     # account owner (an admin) wrote in the group from their phone
        elif dest == account:
            chat = account               # Note to Self
        else:
            return None                  # the owner's chats with other people are never read
        text, ts = sent.get("message"), sent.get("timestamp") or env.get("timestamp")
    if not isinstance(text, str) or not text.strip():
        return None
    return chat, src, text.strip()[:MAX_TEXT_IN], int(ts or 0)


class InboundGuard:
    """Drops replays (seen or stale timestamps) and rate limits each sender."""

    def __init__(self, max_age: int = MAX_AGE_S, per_min: int = RATE_PER_MIN):
        self.max_age, self.per_min = max_age, per_min
        self._seen: collections.deque = collections.deque(maxlen=2000)
        self._seen_set: set = set()
        self._hits: dict[str, collections.deque] = {}

    def allow(self, chat: str, ts_ms: int, now: Optional[float] = None) -> bool:
        """chat is the rate-limit key: callers pass the sender number."""
        now = time.time() if now is None else now
        key = (chat, ts_ms)
        if not ts_ms or key in self._seen_set or abs(now - ts_ms / 1000) > self.max_age:
            return False
        if len(self._seen) == self._seen.maxlen:
            self._seen_set.discard(self._seen[0])
        self._seen.append(key)
        self._seen_set.add(key)
        hits = self._hits.setdefault(chat, collections.deque())
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= self.per_min:
            return False
        hits.append(now)
        return True


# ---------------------------------------------------------------------------
# JSON-RPC transport and the python-telegram-bot shaped adapter
# ---------------------------------------------------------------------------

class SignalTransport:
    def __init__(self, url: str, account: str, client: Optional[httpx.AsyncClient] = None):
        self.url, self.account = url, account
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(20.0, read=None))
        self.codes = ReplyCodes()
        self._ids = itertools.count(1)
        self._msg_ids = itertools.count(1)

    async def rpc(self, method: str, params: dict) -> dict:
        body = {"jsonrpc": "2.0", "id": next(self._ids), "method": method,
                "params": {**params, "account": self.account}}
        r = await self.client.post(f"{self.url}/api/v1/rpc", json=body, timeout=20.0)
        r.raise_for_status()
        data = r.json()
        if data.get("error"):
            raise RuntimeError(f"signal-cli {method} error {data['error'].get('code')}")
        return data.get("result") or {}

    async def send(self, chat: str, text: str, parse_mode=None, reply_markup=None) -> "SigMessage":
        body = md2_to_plain(text or "") if parse_mode == "MarkdownV2" else (text or "")
        if isinstance(reply_markup, InlineKeyboardMarkup):
            _ref, block = self.codes.register(chat, reply_markup)
            if block:
                body = f"{body}\n\n{block}" if body else block
        body = body[:MAX_TEXT_OUT]
        if body.strip():
            target = {"groupId": chat[6:]} if chat.startswith("group:") else {"recipient": [chat]}
            await self.rpc("send", {**target, "message": body})
        return SigMessage(self, chat, body, next(self._msg_ids))

    async def events(self, last_id: list):
        """Yield parsed SSE events forever-ish; last_id[0] keeps the resume point."""
        headers = {"Accept": "text/event-stream"}
        if last_id[0]:
            headers["Last-Event-ID"] = last_id[0]
        async with self.client.stream("GET", f"{self.url}/api/v1/events", headers=headers,
                                      timeout=httpx.Timeout(20.0, read=None)) as r:
            r.raise_for_status()
            data, eid = [], None
            async for line in r.aiter_lines():
                if line.startswith("id:"):
                    eid = line[3:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].lstrip())
                elif line == "" and data:
                    if eid:
                        last_id[0] = eid
                    try:
                        yield json.loads("\n".join(data))
                    except ValueError:
                        pass
                    data, eid = [], None


class SigMessage:
    def __init__(self, transport: SignalTransport, chat: str, text: str = "", message_id: int = 0,
                 sender: str = ""):
        self._t, self.chat_id, self.text, self.message_id = transport, chat, text, message_id
        self.chat = SimpleNamespace(id=chat)
        self.sender = sender or chat

    async def reply_text(self, text: str = "", parse_mode=None, reply_markup=None, **_kw):
        return await self._t.send(self.chat_id, text, parse_mode, reply_markup)


class SigQuery:
    def __init__(self, transport: SignalTransport, data: str, message: SigMessage):
        self._t, self.data, self.message = transport, data, message

    async def answer(self, text=None, **_kw):
        if text:
            await self._t.send(self.message.chat_id, text)

    async def edit_message_text(self, text: str = "", parse_mode=None, reply_markup=None, **_kw):
        return await self._t.send(self.message.chat_id, text, parse_mode, reply_markup)

    async def edit_message_caption(self, caption: str = "", parse_mode=None, reply_markup=None, **_kw):
        return await self._t.send(self.message.chat_id, caption, parse_mode, reply_markup)

    async def edit_message_reply_markup(self, reply_markup=None, **_kw):
        if reply_markup is not None:
            return await self._t.send(self.message.chat_id, "", None, reply_markup)


class SigBotAPI:
    """Stands in for telegram.Bot: only the calls the handlers make."""

    def __init__(self, transport: SignalTransport):
        self._t = transport

    async def send_message(self, chat_id, text: str = "", parse_mode=None, reply_markup=None, **_kw):
        return await self._t.send(str(chat_id), text, parse_mode, reply_markup)

    async def send_photo(self, chat_id, photo=None, caption: str = "", parse_mode=None, reply_markup=None, **_kw):
        # shortcut: thumbnails are not attached (the YouTube link is in the text), add attachments if wanted
        return await self._t.send(str(chat_id), caption, parse_mode, reply_markup)


def _update(message: SigMessage, query: Optional[SigQuery] = None):
    user = SimpleNamespace(id=message.sender)
    return SimpleNamespace(effective_message=message, effective_chat=message.chat, effective_user=user,
                           message=None if query else message, callback_query=query)


class SignalBot(BrainRotGuardBot):
    """Same commands and approval flow as the Telegram bot, over Signal."""

    def __init__(self, signal_cfg: dict, video_store, config=None, starter_channels_path=None,
                 client: Optional[httpx.AsyncClient] = None):
        self.signal_group = signal_cfg.get("group", "")
        target = group_chat(self.signal_group) if self.signal_group else signal_cfg["admins"][0]
        super().__init__(bot_token="", admin_chat_id=target, video_store=video_store,
                         config=config, starter_channels_path=starter_channels_path)
        self.signal_admins = list(signal_cfg["admins"])
        self.transport = SignalTransport(signal_cfg["url"], signal_cfg["account"], client=client)
        self.guard = InboundGuard()
        self._task = None

    def _check_admin(self, update) -> bool:
        """The sender must be allow-listed AND the chat must be the group or that sender's own chat."""
        chat, user = str(update.effective_chat.id), str(update.effective_user.id)
        if user not in self.signal_admins:
            return False
        return chat == user or (bool(self.signal_group) and chat == group_chat(self.signal_group))

    async def start(self) -> None:
        self._app = SimpleNamespace(bot=SigBotAPI(self.transport))
        self._task = asyncio.create_task(self._event_loop())
        logger.info("Signal bot started (%d admin number(s))", len(self.signal_admins))
        try:
            await self._send_setup_hub_if_first_run()
        except Exception as e:
            logger.warning("Signal first-run message failed: %s", type(e).__name__)
        self._update_check_task = asyncio.create_task(self._version_check_loop())
        self._start_update_result_loop()

    async def stop(self) -> None:
        for task in (self._task, self._update_check_task, self._update_result_task):
            if task:
                task.cancel()
        await self.transport.client.aclose()

    async def _event_loop(self) -> None:
        last_id, delay = [None], 2
        while True:
            try:
                async for ev in self.transport.events(last_id):
                    delay = 2
                    await self.handle_event(ev)
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.warning("Signal event stream: %s; reconnecting in %ss", type(e).__name__, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def handle_event(self, event: dict) -> None:
        got = extract_admin_text(event, self.transport.account, self.signal_admins, self.signal_group)
        if not got:
            return
        chat, sender, text, ts = got
        if not self.guard.allow(sender, ts):
            return
        try:
            await self.dispatch(chat, text, sender=sender)
        except Exception:
            logger.exception("Signal command failed")

    async def dispatch(self, chat: str, text: str, sender: str = "") -> None:
        msg = SigMessage(self.transport, chat, text, sender=sender or chat)
        ctx = SimpleNamespace(args=text.split()[1:], bot=self._app.bot if self._app else None)
        if text.startswith("/"):
            cmd = text.split()[0][1:].split("@")[0].lower()
            if re.fullmatch(r"revoke_[a-z0-9_]{11}", cmd, re.I):
                msg.text = text.split()[0]
                await self._cmd_revoke(_update(msg), ctx)
                return
            method = self._COMMANDS.get(cmd)
            if method:
                await getattr(self, method)(_update(msg), ctx)
            else:
                await msg.reply_text(self.tr("Unknown command. Send /help"))
            return
        if ReplyCodes.looks_like_code(text):
            data = self.transport.codes.resolve(chat, text)
            if data is None:
                await msg.reply_text("That code is used, expired or unknown. Send /pending for a fresh list.")
                return
            query = SigQuery(self.transport, data, msg)
            await self._handle_callback(_update(msg, query), ctx)
            return
        if chat in self._pending_wizard:
            await self._handle_wizard_reply(_update(msg), ctx)
        # Any other text (e.g. a personal Note to Self) is ignored.
