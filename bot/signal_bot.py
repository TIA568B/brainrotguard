"""Signal backend for parent approvals and admin commands, via signal-cli's JSON-RPC HTTP daemon.

The handlers in bot/core.py and its mixins call a small chat surface (reply_text, send_message,
send_photo, button presses, edits); this module maps it onto Signal messages:
- The bot's light markdown becomes Signal text styles (bold, italic, monospace); see bot/textfmt.py.
- A photo is sent as an image attachment with the text as its caption.
- An edit of a message the bot sent is a Signal edit of that message (within 24 hours, at most
  10 times); otherwise a new message is sent.

- Inline buttons become numbered reply codes: "A 12" approves request #12, "D 12" denies, "12 4"
  presses button 4 of message #12. Codes are single use and expire.
- Input is accepted ONLY from allow-listed admins (BRG_SIGNAL_ADMIN: numbers or UUIDs), and only in:
  the approvals group (BRG_SIGNAL_GROUP_ID), a direct message to the Watch number, or a
  "Note to Self" when signal-cli is linked to an admin's own account. A stranger added to the group,
  every other group, and every other sender are dropped without being read or logged.
- With a group configured, notifications go to the group so every admin can approve.
- Replays are dropped (duplicate or stale timestamps) and each sender is rate limited.

Env: BRG_SIGNAL_URL (default http://signal-cli:8080), BRG_SIGNAL_ACCOUNT (E.164 number of the
signal-cli account), BRG_SIGNAL_ADMIN (comma list of E.164 admin numbers or Signal UUIDs; defaults to the account),
BRG_SIGNAL_GROUP_ID (optional base64 group id: approvals go there; set by prod/signal_make_group.sh),
BRG_SIGNAL_NAME (the profile name people see; default ApprovalBot, empty to leave the profile alone).
"""

import asyncio
import base64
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
from bot.textfmt import clip, render
from bot.ui import MARKDOWN, Keyboard

from bot.core import BrainRotGuardBot

logger = logging.getLogger(__name__)

E164 = re.compile(r"^\+[1-9]\d{6,14}$")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)   # Signal ACI
GROUP_ID = re.compile(r"^[A-Za-z0-9+/=_-]{16,100}$")
MAX_TEXT_IN = 500          # longer inbound messages are cut
MAX_TEXT_OUT = 6000
MAX_AGE_S = 600            # older envelopes (e.g. SSE replays after a restart) are ignored
RATE_PER_MIN = 20
CODE_TTL_S = 86400
EDIT_WINDOW_S = 23 * 3600   # Signal accepts edits for 24 hours
MAX_EDITS = 10             # and at most 10 edits of one message
MAX_PHOTO_BYTES = 2_000_000
DEFAULT_PROFILE_NAME = "ApprovalBot"
POLL_MIN_OPTIONS, POLL_MAX_OPTIONS = 2, 10   # Signal's limits; other menus keep reply codes
POLL_TEXT_MAX = 100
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
    bad = [a for a in admins if not (E164.match(a) or UUID.match(a))]
    if bad or not admins:
        logger.warning("BRG_SIGNAL_ADMIN has %d invalid entry(ies): Signal backend disabled", len(bad))
        return None
    url = env.get("BRG_SIGNAL_URL", "http://signal-cli:8080").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        logger.warning("BRG_SIGNAL_URL must be http(s): Signal backend disabled")
        return None
    group = env.get("BRG_SIGNAL_GROUP_ID", "").strip()
    if group and not GROUP_ID.match(group):
        logger.warning("BRG_SIGNAL_GROUP_ID is not a base64 group id: Signal backend disabled")
        return None
    name = env.get("BRG_SIGNAL_NAME", DEFAULT_PROFILE_NAME).strip()[:26]
    polls = env.get("BRG_SIGNAL_POLLS", "1").strip().lower() not in ("0", "false", "off", "no")
    return {"url": url, "account": account, "admins": admins, "group": group, "name": name, "polls": polls}


def group_chat(group_id: str) -> str:
    """Internal chat id for a Signal group (phone numbers start with '+', groups with 'group:')."""
    return f"group:{group_id}"


# ---------------------------------------------------------------------------
# Text rendering
# ---------------------------------------------------------------------------

def _u16(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


class ReplyCodes:
    """Numbered, single-use reply codes standing in for inline keyboard buttons."""

    def __init__(self, ttl: int = CODE_TTL_S, max_refs: int = MAX_CODES):
        self.ttl, self.max_refs = ttl, max_refs
        self._refs: "collections.OrderedDict[int, dict]" = collections.OrderedDict()
        self._polls: "collections.OrderedDict[int, int]" = collections.OrderedDict()   # poll ts -> ref
        self._seq = itertools.count(1)

    def register(self, chat: str, markup, body: str = "") -> tuple[int, str, list[str]]:
        """Return (ref, text block, styles within the block). ref is 0 when no button is actionable.

        Link buttons whose URL is already in body are left out."""
        actions, links = [], []
        for row in getattr(markup, "inline_keyboard", ()) or ():
            for b in row:
                if getattr(b, "url", None):
                    if b.url not in body:
                        links.append(f"{b.text.strip()}: {b.url}")
                elif b.callback_data and b.callback_data != "noop" and b.text.strip():
                    actions.append((b.text.strip(), b.callback_data))
        if not actions:
            return 0, "\n".join(links), []
        ref = next(self._seq)
        self._refs[ref] = {"chat": chat, "actions": actions, "t": time.time(), "ts": 0}
        while len(self._refs) > self.max_refs:
            self._refs.popitem(last=False)
        lines = links + ([""] if links else []) + ["Reply with a code:"]
        styles, used = [], set()
        for idx, (label, data) in enumerate(actions, 1):
            letter = _ALIASES.get(data.split(":", 1)[0])
            if letter and letter not in used:
                used.add(letter)
                code = f"{letter} {ref}"
            else:
                code = f"{ref} {idx}"
            start = _u16("\n".join(lines) + "\n")
            lines.append(f"{code}   {label}")
            styles.append(f"{start}:{_u16(code)}:BOLD")
        return ref, "\n".join(lines), styles

    @staticmethod
    def link_lines(markup, body: str = "") -> str:
        """The link buttons of markup as text lines, leaving out URLs already in body."""
        return "\n".join(f"{b.text.strip()}: {b.url}"
                         for row in getattr(markup, "inline_keyboard", ()) or () for b in row
                         if getattr(b, "url", None) and b.url not in body)

    def actions(self, ref: int) -> list[tuple[str, str]]:
        rec = self._refs.get(ref)
        return list(rec["actions"]) if rec else []

    def set_poll(self, ref: int, poll_ts: int) -> None:
        """Remember the poll that offers ref's choices."""
        if ref in self._refs:
            self._refs[ref]["poll"] = poll_ts
            self._polls[poll_ts] = ref
            while len(self._polls) > self.max_refs:
                self._polls.popitem(last=False)

    def resolve_vote(self, chat: str, poll_ts: int, index: int) -> tuple[Optional[str], int]:
        """(callback_data or None, timestamp of the message the poll belongs to) for a vote.
        Single use, like a code: the first vote decides."""
        ref = self._polls.pop(poll_ts, None)
        rec = self._refs.get(ref) if ref else None
        if not rec or rec["chat"] != chat or time.time() - rec["t"] > self.ttl:
            return None, 0
        if not 0 <= index < len(rec["actions"]):
            self._polls[poll_ts] = ref
            return None, 0
        del self._refs[ref]
        return rec["actions"][index][1], rec.get("ts", 0)

    def has_poll(self, poll_ts: int) -> bool:
        return poll_ts in self._polls

    def set_message(self, ref: int, ts: int) -> None:
        """Remember which sent message (its Signal timestamp) carries the codes of ref."""
        if ref in self._refs:
            self._refs[ref]["ts"] = ts

    @staticmethod
    def looks_like_code(text: str) -> bool:
        return bool(_CODE_LETTER.match(text) or _CODE_NUM.match(text))

    def resolve(self, chat: str, text: str) -> Optional[str]:
        """callback_data for a reply code, or None. A used or expired code is gone."""
        return self.resolve_with_ts(chat, text)[0]

    def resolve_with_ts(self, chat: str, text: str) -> tuple[Optional[str], int]:
        """(callback_data or None, timestamp of the message that showed the code, 0 if unknown)."""
        m = _CODE_LETTER.match(text)
        n = _CODE_NUM.match(text) if not m else None
        if not (m or n):
            return None, 0
        ref = int((m or n).group(2) if m else n.group(1))
        rec = self._refs.get(ref)
        if not rec or rec["chat"] != chat:
            return None, 0
        if time.time() - rec["t"] > self.ttl:
            del self._refs[ref]
            return None, 0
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
        return data, rec.get("ts", 0)


# ---------------------------------------------------------------------------
# Inbound filter, replay and rate limits
# ---------------------------------------------------------------------------

def _group_id(msg: dict) -> Optional[str]:
    g = msg.get("groupInfo") or msg.get("groupV2") or {}
    return (g.get("groupId") or g.get("id")) if isinstance(g, dict) else None


def extract_admin_message(event: dict, account: str, admins: list[str],
                          group: str = "") -> Optional[tuple[str, str, dict, int]]:
    """(chat, sender, message dict, timestamp_ms) for an allowed message, else None. Never logs content.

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
    ids = [i for i in (env.get("sourceUuid"), env.get("sourceNumber"), env.get("source")) if i]
    # A sender who hides their number has only a UUID, so any of the ids may be the allow-listed one.
    # The matched allow-list entry (UUID first) is the one stable sender id.
    src = next((i for i in ids if i in admins), None)
    if src is None:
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
        msg, ts = dm, dm.get("timestamp") or env.get("timestamp")
    else:
        sent = (env.get("syncMessage") or {}).get("sentMessage")
        if not isinstance(sent, dict) or account not in ids:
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
        msg, ts = sent, sent.get("timestamp") or env.get("timestamp")
    return chat, src, msg, int(ts or 0)


def extract_admin_text(event: dict, account: str, admins: list[str],
                       group: str = "") -> Optional[tuple[str, str, str, int]]:
    """(chat, sender, text, timestamp_ms) for an allowed text message, else None."""
    got = extract_admin_message(event, account, admins, group)
    if not got:
        return None
    chat, src, msg, ts = got
    text = msg.get("message")
    if not isinstance(text, str) or not text.strip():
        return None
    return chat, src, text.strip()[:MAX_TEXT_IN], ts


def extract_admin_vote(event: dict, account: str, admins: list[str],
                       group: str = "") -> Optional[tuple[str, str, int, int, int]]:
    """(chat, voter, poll timestamp, option index, timestamp_ms) for an allowed vote on one of
    the bot's polls, else None. A vote that clears a choice (no option) is None."""
    got = extract_admin_message(event, account, admins, group)
    if not got:
        return None
    chat, src, msg, ts = got
    vote = msg.get("pollVote")
    if not isinstance(vote, dict):
        return None
    author = vote.get("authorNumber") or vote.get("author")
    if author and author != account:
        return None                      # a poll someone else made
    options = vote.get("optionIndexes") or []
    try:
        poll_ts, index = int(vote.get("targetSentTimestamp") or 0), int(options[0])
    except (TypeError, ValueError, IndexError):
        return None
    if not poll_ts or index < 0:
        return None
    return chat, src, poll_ts, index, ts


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
# JSON-RPC transport and the chat surface the handlers use
# ---------------------------------------------------------------------------

class SignalTransport:
    def __init__(self, url: str, account: str, client: Optional[httpx.AsyncClient] = None, polls: bool = True):
        self.url, self.account = url, account
        self.polls = polls          # offer choices as a Signal poll (else as reply codes)
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(20.0, read=None))
        self.codes = ReplyCodes()
        self._sent: "collections.OrderedDict[int, dict]" = collections.OrderedDict()  # ts -> sent message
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

    async def send(self, chat: str, text: str, parse_mode=None, reply_markup=None,
                   attachment: Optional[str] = None, edit_ts: int = 0) -> "SigMessage":
        """Send (or, with edit_ts, edit) a message. attachment is a data: URI."""
        if parse_mode == MARKDOWN:
            body, styles = render(text or "")
        else:
            body, styles = text or "", []
        if isinstance(reply_markup, Keyboard):
            ref, block, block_styles = self.codes.register(chat, reply_markup, body)
        else:
            ref, block, block_styles = 0, "", []
        choices = self.codes.actions(ref) if ref else []
        use_poll = self.polls and POLL_MIN_OPTIONS <= len(choices) <= POLL_MAX_OPTIONS
        codes_block, codes_styles = block, block_styles      # sent instead if the poll fails
        if use_poll:
            block, block_styles = ReplyCodes.link_lines(reply_markup, body), []
        if block:
            offset = _u16(body + "\n\n") if body else 0
            body = f"{body}\n\n{block}" if body else block
            for st in block_styles:
                start, length, name = st.split(":")
                styles.append(f"{int(start) + offset}:{length}:{name}")
        body, styles = clip(body, styles, MAX_TEXT_OUT)
        sent = self._sent.get(edit_ts) if edit_ts else None
        if sent and (sent["chat"] != chat or sent["edits"] >= MAX_EDITS
                     or time.time() - sent["t"] > EDIT_WINDOW_S):
            sent = None
        ts = 0
        if body.strip() or attachment:
            target = {"groupId": chat[6:]} if chat.startswith("group:") else {"recipient": [chat]}
            params = {**target, "message": body}
            if styles:
                params["textStyle"] = styles
            if attachment and not sent:
                params["attachments"] = [attachment]
            if sent:
                params["editTimestamp"] = edit_ts
            result = await self.rpc("send", params)
            ts = edit_ts if sent else int(result.get("timestamp") or 0)
            if sent:
                sent["edits"] += 1
                sent["text"], sent["mode"] = text or "", parse_mode
            elif ts:
                self._sent[ts] = {"chat": chat, "t": time.time(), "edits": 0, "text": text or "", "mode": parse_mode}
                while len(self._sent) > MAX_CODES:
                    self._sent.popitem(last=False)
            if ref and ts:
                self.codes.set_message(ref, ts)
        if use_poll:
            question = (getattr(reply_markup, "question", "") or next(
                (line for line in body.splitlines() if line.strip()), "") or "Choose one")
            try:
                result = await self.rpc("sendPollCreate", {
                    **self._target(chat), "question": question[:POLL_TEXT_MAX], "noMulti": True,
                    "option": [label[:POLL_TEXT_MAX] for label, _data in choices]})
                poll_ts = int(result.get("timestamp") or 0)
                if not poll_ts:
                    raise RuntimeError("no poll timestamp")
                self.codes.set_poll(ref, poll_ts)
            except Exception as e:
                logger.warning("Signal poll not sent (%s): sending reply codes", type(e).__name__)
                await self.rpc("send", {**self._target(chat), "message": codes_block,
                                        **({"textStyle": codes_styles} if codes_styles else {})})
        return SigMessage(self, chat, body, next(self._msg_ids), timestamp=ts)

    @staticmethod
    def _target(chat: str) -> dict:
        return {"groupId": chat[6:]} if chat.startswith("group:") else {"recipient": [chat]}

    async def close_poll(self, chat: str, poll_ts: int) -> None:
        """End a poll, so it shows as closed and takes no more votes."""
        try:
            await self.rpc("sendPollTerminate", {**self._target(chat), "pollTimestamp": poll_ts})
        except Exception as e:
            logger.warning("Signal poll not closed: %s", type(e).__name__)

    def original_text(self, ts: int) -> Optional[tuple[str, Optional[str]]]:
        """(text, parse_mode) of a message the bot sent, without its reply codes; None if unknown."""
        rec = self._sent.get(ts) if ts else None
        return (rec["text"], rec["mode"]) if rec else None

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
                 sender: str = "", timestamp: int = 0):
        self._t, self.chat_id, self.text, self.message_id = transport, chat, text, message_id
        self.chat = SimpleNamespace(id=chat)
        self.sender = sender or chat
        self.timestamp = timestamp      # Signal timestamp of a message the bot sent (0: not one)

    async def reply_text(self, text: str = "", parse_mode=None, reply_markup=None, **_kw):
        return await self._t.send(self.chat_id, text, parse_mode, reply_markup)


class SigQuery:
    """A reply code standing in for a button press on the message with Signal timestamp target_ts."""

    def __init__(self, transport: SignalTransport, data: str, message: SigMessage, target_ts: int = 0):
        self._t, self.data, self.message, self.target_ts = transport, data, message, target_ts
        self._text = ""         # last text this query put on the message, for markup-only edits
        self._mode = None

    async def answer(self, text=None, **_kw):
        if text:
            await self._t.send(self.message.chat_id, text)

    async def edit_message_text(self, text: str = "", parse_mode=None, reply_markup=None, **_kw):
        self._text, self._mode = text, parse_mode
        msg = await self._t.send(self.message.chat_id, text, parse_mode, reply_markup, edit_ts=self.target_ts)
        self.target_ts = msg.timestamp or self.target_ts
        return msg

    async def edit_message_caption(self, caption: str = "", parse_mode=None, reply_markup=None, **_kw):
        return await self.edit_message_text(caption, parse_mode, reply_markup)

    async def edit_message_reply_markup(self, reply_markup=None, **_kw):
        """New buttons for the message. Signal edits replace the whole text, so the original text
        is kept when it is known, and the new codes are sent on their own otherwise."""
        if reply_markup is None:
            return None
        original = self._t.original_text(self.target_ts)
        if self._text or original is not None:
            text, mode = (self._text, self._mode) if self._text else original
            return await self.edit_message_text(text, mode, reply_markup)
        return await self._t.send(self.message.chat_id, "", None, reply_markup)


class SigBotAPI:
    """The bot calls the handlers make: send_message and send_photo."""

    def __init__(self, transport: SignalTransport):
        self._t = transport

    async def send_message(self, chat_id, text: str = "", parse_mode=None, reply_markup=None, **_kw):
        return await self._t.send(str(chat_id), text, parse_mode, reply_markup)

    async def send_photo(self, chat_id, photo=None, caption: str = "", parse_mode=None, reply_markup=None, **_kw):
        """Send the picture as an attachment with the caption as its text (JPEG bytes or a file object)."""
        data = photo.getvalue() if hasattr(photo, "getvalue") else photo
        attachment = None
        if isinstance(data, (bytes, bytearray)) and 0 < len(data) <= MAX_PHOTO_BYTES:
            kind = "png" if bytes(data[:8]) == b"\x89PNG\r\n\x1a\n" else "jpeg"
            attachment = (f"data:image/{kind};filename=thumbnail.{'png' if kind == 'png' else 'jpg'};base64,"
                          + base64.b64encode(bytes(data)).decode("ascii"))
        return await self._t.send(str(chat_id), caption, parse_mode, reply_markup, attachment=attachment)


def _update(message: SigMessage, query: Optional[SigQuery] = None):
    user = SimpleNamespace(id=message.sender)
    return SimpleNamespace(effective_message=message, effective_chat=message.chat, effective_user=user,
                           message=None if query else message, callback_query=query)


class SignalBot(BrainRotGuardBot):
    """The approval bot over Signal: the commands and approval flow of bot/core.py."""

    def __init__(self, signal_cfg: dict, video_store, config=None, starter_channels_path=None,
                 client: Optional[httpx.AsyncClient] = None):
        self.signal_group = signal_cfg.get("group", "")
        target = group_chat(self.signal_group) if self.signal_group else signal_cfg["admins"][0]
        super().__init__(admin_chat_id=target, video_store=video_store,
                         config=config, starter_channels_path=starter_channels_path)
        self.signal_admins = list(signal_cfg["admins"])
        self.profile_name = signal_cfg.get("name", DEFAULT_PROFILE_NAME)
        self.transport = SignalTransport(signal_cfg["url"], signal_cfg["account"], client=client,
                                         polls=signal_cfg.get("polls", True))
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
        await self._set_profile_name()
        try:
            await self._send_setup_hub_if_first_run()
        except Exception as e:
            logger.warning("Signal first-run message failed: %s", type(e).__name__)
        self._update_check_task = asyncio.create_task(self._version_check_loop())
        self._start_update_result_loop()

    async def _set_profile_name(self) -> None:
        """Give the Signal account a profile name, so chats show it instead of "Unknown"."""
        name = self.profile_name
        if not name or self.video_store.get_setting("signal_profile_name") == name:
            return
        try:
            await self.transport.rpc("updateProfile", {"givenName": name, "familyName": "",
                                                       "about": "Approves videos for the kids' tablet"})
            self.video_store.set_setting("signal_profile_name", name)
            logger.info("Signal profile name set")
        except Exception as e:
            logger.warning("Signal profile name not set: %s", type(e).__name__)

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
        vote = extract_admin_vote(event, self.transport.account, self.signal_admins, self.signal_group)
        if vote:
            chat, sender, poll_ts, index, ts = vote
            if self.guard.allow(sender, ts):
                try:
                    await self.dispatch_vote(chat, sender, poll_ts, index)
                except Exception:
                    logger.exception("Signal poll vote failed")
            return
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

    async def dispatch_vote(self, chat: str, sender: str, poll_ts: int, index: int) -> None:
        """A vote on one of the bot's polls: the same as pressing that button. The poll is then closed."""
        data, target_ts = self.transport.codes.resolve_vote(chat, poll_ts, index)
        if data is None:
            if not self.transport.codes.has_poll(poll_ts):
                await self.transport.close_poll(chat, poll_ts)
            return
        await self.transport.close_poll(chat, poll_ts)
        msg = SigMessage(self.transport, chat, "", sender=sender)
        ctx = SimpleNamespace(args=[], bot=self._app.bot if self._app else None)
        await self._handle_callback(_update(msg, SigQuery(self.transport, data, msg, target_ts)), ctx)

    async def dispatch(self, chat: str, text: str, sender: str = "") -> None:
        msg = SigMessage(self.transport, chat, text, sender=sender or chat)
        ctx = SimpleNamespace(args=text.split()[1:], bot=self._app.bot if self._app else None)
        if text.startswith("/"):
            cmd = text.split()[0][1:].split("@")[0].lower()
            m = re.fullmatch(r"(revoke|edu|fun)_[a-z0-9_]{11}", cmd, re.I)
            if m:
                msg.text = text.split()[0]          # keeps the video id's letter case
                handler = self._cmd_revoke if m.group(1) == "revoke" else self._cmd_setcat
                await handler(_update(msg), ctx)
                return
            method = self._COMMANDS.get(cmd)
            if method:
                await getattr(self, method)(_update(msg), ctx)
            else:
                await msg.reply_text(self.tr("Unknown command. Send /help"))
            return
        if ReplyCodes.looks_like_code(text):
            data, target_ts = self.transport.codes.resolve_with_ts(chat, text)
            if data is None:
                await msg.reply_text("That code is used, expired or unknown. Send /pending for a fresh list.")
                return
            query = SigQuery(self.transport, data, msg, target_ts)
            await self._handle_callback(_update(msg, query), ctx)
            return
        if chat in self._pending_wizard:
            await self._handle_wizard_reply(_update(msg), ctx)
        # Any other text (e.g. a personal Note to Self) is ignored.
