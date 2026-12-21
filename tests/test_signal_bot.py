"""Signal backend: rendering, inbound filtering, reply codes, and an end-to-end run against a fake
signal-cli JSON-RPC HTTP server (POST /api/v1/rpc, GET /api/v1/events as SSE)."""

import asyncio
import json
import re
import time

import httpx
import pytest
from aiohttp import web
from bot.ui import Button, Keyboard

from bot.signal_bot import (InboundGuard, ReplyCodes, SignalBot, extract_admin_text, group_chat,
                            signal_config_from_env)
from bot.textfmt import render
from data.pinhash import is_hashed
from data.video_store import VideoStore

ACC = "+447700900001"      # linked account (owner)
ADMIN2 = "+447700900002"   # second admin, direct messages
STRANGER = "+447700900666"
GROUP = "R3JvdXBJZEZvcktpZFNhZmVBcHByb3ZhbHM="
OTHER_GROUP = "T3RoZXJHcm91cElkTm90T3Vyc0F0QWxsMTI="


def in_group(src, text, gid=GROUP, ts=None):
    return dm(src, text, ts=ts, groupInfo={"groupId": gid, "type": "DELIVER"})


def now_ms():
    return int(time.time() * 1000)


def dm(src, text, ts=None, **extra):
    return {"envelope": {"sourceNumber": src, "timestamp": ts or now_ms(),
                         "dataMessage": {"message": text, "timestamp": ts or now_ms(), **extra}},
            "account": ACC}


def note_to_self(text, dest=ACC, ts=None):
    return {"envelope": {"sourceNumber": ACC, "timestamp": ts or now_ms(),
                         "syncMessage": {"sentMessage": {"destinationNumber": dest, "message": text,
                                                         "timestamp": ts or now_ms()}}},
            "account": ACC}


# --- pure parts ---

def test_markdown_becomes_signal_styles():
    assert render("**Title:** My_video (1)!") == ("Title: My_video (1)!", ["0:6:BOLD"])
    assert render(r"[Watch](https://www.youtube.com/watch?v=abc\_d)")[0] == "Watch: https://www.youtube.com/watch?v=abc_d"
    assert render("5* rating, snake_case_song") == ("5* rating, snake_case_song", [])
    assert render("_note_ `/help`") == ("note /help", ["0:4:ITALIC", "5:5:MONOSPACE"])
    assert render("**B\u00e9 \U0001F600** x") == ("B\u00e9 \U0001F600 x", ["0:5:BOLD"])   # UTF-16 units


def test_config_from_env():
    assert signal_config_from_env({}) is None
    assert signal_config_from_env({"BRG_SIGNAL_ACCOUNT": "07700"}) is None
    assert signal_config_from_env({"BRG_SIGNAL_ACCOUNT": ACC, "BRG_SIGNAL_ADMIN": "nope"}) is None
    cfg = signal_config_from_env({"BRG_SIGNAL_ACCOUNT": ACC})
    assert cfg["admins"] == [ACC] and cfg["url"] == "http://signal-cli:8080"
    cfg = signal_config_from_env({"BRG_SIGNAL_ACCOUNT": ACC, "BRG_SIGNAL_ADMIN": f"{ACC}, {ADMIN2}"})
    assert cfg["admins"] == [ACC, ADMIN2]


def test_inbound_filter_allow_list():
    admins = [ACC, ADMIN2]
    assert extract_admin_text(dm(ADMIN2, "/help"), ACC, admins)[:3] == (ADMIN2, ADMIN2, "/help")
    assert extract_admin_text(note_to_self("/help"), ACC, admins)[:3] == (ACC, ACC, "/help")
    assert extract_admin_text(dm(STRANGER, "/child pin Kid 1"), ACC, admins) is None
    assert extract_admin_text(dm(ADMIN2, "/help", groupInfo={"groupId": "x"}), ACC, admins) is None
    assert extract_admin_text(dm(ADMIN2, "/help", groupV2={"id": "x"}), ACC, admins) is None
    # the owner's messages to other people are never read
    assert extract_admin_text(note_to_self("hi mum", dest=STRANGER), ACC, admins) is None
    # owner not on the allow list -> Note to Self ignored too
    assert extract_admin_text(note_to_self("/help"), ACC, [ADMIN2]) is None
    other_acc = dm(ADMIN2, "/help"); other_acc["account"] = "+447700900999"
    assert extract_admin_text(other_acc, ACC, admins) is None
    assert extract_admin_text({"envelope": {"sourceNumber": ADMIN2, "receiptMessage": {}}}, ACC, admins) is None


def test_group_filter():
    admins = [ADMIN2, ACC]
    assert extract_admin_text(in_group(ADMIN2, "A 1"), ACC, admins, GROUP)[:3] == \
        (group_chat(GROUP), ADMIN2, "A 1")
    assert extract_admin_text(in_group(STRANGER, "A 1"), ACC, admins, GROUP) is None
    assert extract_admin_text(in_group(ADMIN2, "A 1", gid=OTHER_GROUP), ACC, admins, GROUP) is None
    assert extract_admin_text(in_group(ADMIN2, "A 1"), ACC, admins, "") is None   # no group set
    cfg = signal_config_from_env({"BRG_SIGNAL_ACCOUNT": "+447700900010", "BRG_SIGNAL_ADMIN": ADMIN2,
                                  "BRG_SIGNAL_GROUP_ID": GROUP})
    assert cfg["group"] == GROUP
    assert signal_config_from_env({"BRG_SIGNAL_ACCOUNT": "+447700900010", "BRG_SIGNAL_GROUP_ID": "bad id!"}) is None


def test_guard_replay_stale_and_rate():
    g = InboundGuard(per_min=3)
    t = now_ms()
    assert g.allow(ACC, t) and not g.allow(ACC, t)              # duplicate
    assert not g.allow(ACC, t - 3600 * 1000)                    # stale
    assert g.allow(ACC, t + 1) and g.allow(ACC, t + 2)
    assert not g.allow(ACC, t + 3)                              # 4th in a minute


def _markup():
    return Keyboard([
        [Button("Watch", url="https://www.youtube.com/watch?v=x")],
        [Button("Approve Edu", callback_data="approve_edu:kid:x"),
         Button("Approve Fun", callback_data="approve_fun:kid:x")],
        [Button("Deny", callback_data="deny:kid:x")],
        [Button("Allow channel (Edu)", callback_data="allowchan_edu:kid:x"),
         Button(" ", callback_data="noop")],
    ])


def test_reply_codes():
    c = ReplyCodes()
    ref, block, styles = c.register(ACC, _markup())
    assert f"A {ref}   Approve Fun" in block and f"D {ref}   Deny" in block and f"E {ref}   Approve Edu" in block
    assert f"{ref} 4   Allow channel (Edu)" in block and "Watch: https://" in block
    start, length, style = styles[0].split(":")
    assert style == "BOLD" and block.encode("utf-16-le")[int(start) * 2:(int(start) + int(length)) * 2].decode("utf-16-le") == f"E {ref}"
    _, block2, _ = c.register(ACC, _markup(), body="see https://www.youtube.com/watch?v=x")
    assert "Watch:" not in block2                                # the link is already in the text
    assert c.resolve(STRANGER, f"A {ref}") is None              # other chat
    assert c.resolve(ACC, f"a {ref}") == "approve_fun:kid:x"
    assert c.resolve(ACC, f"D {ref}") is None                   # single use: whole message spent
    ref2, _, _ = c.register(ACC, _markup())
    assert c.resolve(ACC, f"{ref2} 4") == "allowchan_edu:kid:x"
    ref3, _, _ = c.register(ACC, _markup())
    c._refs[ref3]["t"] -= 10 ** 6
    assert c.resolve(ACC, f"D {ref3}") is None                  # expired


# --- end to end against a fake signal-cli daemon ---

class FakeSignal:
    def __init__(self, account=ACC):
        self.account = account
        self.sent = []
        self.queue: asyncio.Queue = asyncio.Queue()
        self.ids = 0
        self.ts = now_ms()
        self.calls = []
        self.fail_polls = False

    async def rpc(self, request):
        body = await request.json()
        assert body["jsonrpc"] == "2.0" and body["params"]["account"] == self.account
        self.ts += 1
        if body["method"] == "send":
            self.sent.append({**body["params"], "_ts": self.ts})
        else:
            self.calls.append({**body, "_ts": self.ts})
        if body["method"] == "sendPollCreate" and self.fail_polls:
            return web.json_response({"jsonrpc": "2.0", "id": body["id"], "error": {"code": -1, "message": "no"}})
        return web.json_response({"jsonrpc": "2.0", "id": body["id"], "result": {"timestamp": self.ts}})

    async def events(self, request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        while request.transport and not request.transport.is_closing():
            try:
                ev = await asyncio.wait_for(self.queue.get(), 0.2)
            except asyncio.TimeoutError:
                continue
            self.ids += 1
            await resp.write(f"id:{self.ids}\nevent:receive\ndata:{json.dumps(ev)}\n\n".encode())


@pytest.fixture
def store(tmp_path):
    s = VideoStore(db_path=str(tmp_path / "s.db"))
    s.create_profile("kid", "Kid")
    yield s
    s.close()


async def _wait(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        await asyncio.sleep(0.02)
    return False


def test_end_to_end_with_fake_daemon(store):
    async def run():
        fake = FakeSignal()
        app = web.Application()
        app.router.add_post("/api/v1/rpc", fake.rpc)
        app.router.add_get("/api/v1/events", fake.events)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        cfg = {"url": f"http://127.0.0.1:{port}", "account": ACC, "admins": [ACC, ADMIN2], "polls": False}
        bot = SignalBot(cfg, video_store=store)
        await bot.start()
        try:
            fake.sent.clear()
            # 1. approval request goes out with reply codes (polls are off here)
            store.add_video(video_id="abcdefghijk", title="Fish song", channel_name="Ch",
                            thumbnail_url=None, duration=60, profile_id="kid")
            await bot.notify_new_request(store.get_video("abcdefghijk", "kid"), profile_id="kid")
            msg = fake.sent[-1]["message"]
            assert fake.sent[-1]["recipient"] == [ADMIN2] or fake.sent[-1]["recipient"] == [ACC]
            ref = int(re.search(r"^A (\d+)   ", msg, re.M).group(1))
            assert "Fish song" in msg and f"D {ref}   " in msg and "\\" not in msg and "**" not in msg
            assert msg.startswith("New video request\n\nFish song\nCh \u00b7 1:00\nhttps://www.youtube.com/watch?v=abcdefghijk")
            assert "Watch on YouTube:" not in msg                       # the link appears once
            assert f"{len('New video request') + 2}:9:BOLD" in fake.sent[-1]["textStyle"]   # the title is bold
            request_ts = fake.sent[-1]["_ts"]
            # 2. a stranger's reply and a group reply change nothing
            await fake.queue.put(dm(STRANGER, f"A {ref}"))
            await fake.queue.put(dm(ADMIN2, f"A {ref}", groupInfo={"groupId": "g"}))
            await asyncio.sleep(0.3)
            assert store.get_video("abcdefghijk", "kid")["status"] == "pending"
            # 3. the admin approves from Note to Self
            await fake.queue.put(note_to_self(f"A {ref}"))
            assert await _wait(lambda: store.get_video("abcdefghijk", "kid")["status"] == "approved")
            # the request message itself is edited to show the outcome and the next buttons
            assert await _wait(lambda: any(m.get("editTimestamp") == request_ts for m in fake.sent))
            edit = next(m for m in fake.sent if m.get("editTimestamp") == request_ts)
            assert "Fish song" in edit["message"] and "Revoke: /revoke_abcdefghijk" in edit["message"]
            assert "Reply with a code" not in edit["message"]            # no follow-up choices
            # 4. replaying the same code does nothing more and says so
            n = len(fake.sent)
            await fake.queue.put(note_to_self(f"D {ref}"))
            assert await _wait(lambda: len(fake.sent) > n)
            assert "expired" in fake.sent[-1]["message"]
            assert store.get_video("abcdefghijk", "kid")["status"] == "approved"
            # 5. profile commands
            await fake.queue.put(dm(ADMIN2, "/child toddler Kid on"))
            assert await _wait(lambda: store.get_profile("kid")["toddler_mode"] == 1)
            await fake.queue.put(dm(ADMIN2, "/child gate Kid 3"))
            assert await _wait(lambda: store.get_profile("kid")["gate_level"] == 3)
            await fake.queue.put(dm(ADMIN2, "/child pin Kid 4321"))
            assert await _wait(lambda: is_hashed(store.get_profile("kid")["pin"]))
            assert store.verify_profile_pin("kid", "4321")
            # 6. a stranger cannot change the PIN
            await fake.queue.put(dm(STRANGER, "/child pin Kid 0000"))
            await asyncio.sleep(0.3)
            assert store.verify_profile_pin("kid", "4321")
            # 7. a personal Note to Self that is not a command gets no reply
            n = len(fake.sent)
            await fake.queue.put(note_to_self("buy milk"))
            await asyncio.sleep(0.3)
            assert len(fake.sent) == n
            # 8. /help answers in plain text
            await fake.queue.put(dm(ADMIN2, "/help"))
            assert await _wait(lambda: len(fake.sent) > n)
            assert "/child" in fake.sent[-1]["message"]
        finally:
            await bot.stop()
            await runner.cleanup()

    asyncio.run(run())


def test_app_runs_with_no_backend(monkeypatch, tmp_path):
    import main as main_mod
    for k in ("BRG_SIGNAL_ACCOUNT", "BRG_SIGNAL_ADMIN"):
        monkeypatch.delenv(k, raising=False)
    from config import Config
    g = main_mod.BrainRotGuard(Config())
    g.video_store = VideoStore(db_path=str(tmp_path / "n.db"))
    monkeypatch.setenv("BRG_NOTIFY_BACKEND", "signal")
    assert g._make_bot() is None
    monkeypatch.setenv("BRG_NOTIFY_BACKEND", "telegram")      # removed: no chat backend
    assert g._make_bot() is None
    monkeypatch.setenv("BRG_NOTIFY_BACKEND", "none")
    assert g._make_bot() is None
    monkeypatch.setenv("BRG_NOTIFY_BACKEND", "signal")
    monkeypatch.setenv("BRG_SIGNAL_ACCOUNT", ACC)
    assert type(g._make_bot()).__name__ == "SignalBot"
    g.video_store.close()


def test_group_end_to_end_with_fake_daemon(store):
    """Approvals go to the group; an allow-listed member approves; a stranger in the group and
    another group are ignored; a DM from an allow-listed admin still works."""
    KIDSAFE, YOU, PARTNER = "+447700900010", "+447700900011", "+447700900012"

    async def run():
        fake = FakeSignal(account=KIDSAFE)
        app = web.Application()
        app.router.add_post("/api/v1/rpc", fake.rpc)
        app.router.add_get("/api/v1/events", fake.events)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        cfg = {"url": f"http://127.0.0.1:{port}", "account": KIDSAFE, "admins": [YOU, PARTNER], "group": GROUP,
               "polls": False}
        bot = SignalBot(cfg, video_store=store)
        await bot.start()

        def ev(src, text, gid=GROUP):
            e = in_group(src, text, gid=gid) if gid else dm(src, text)
            e["account"] = KIDSAFE
            return e
        try:
            for vid in ("aaaaaaaaaaa", "bbbbbbbbbbb"):
                store.add_video(video_id=vid, title=f"Song {vid[0]}", channel_name="Ch", duration=60, profile_id="kid")
            await bot.notify_new_request(store.get_video("aaaaaaaaaaa", "kid"), profile_id="kid")
            sent = fake.sent[-1]
            assert sent.get("groupId") == GROUP and "recipient" not in sent
            ref = int(re.search(r"^A (\d+)   ", sent["message"], re.M).group(1))
            # stranger in the group, and an allow-listed admin in another group: ignored
            await fake.queue.put(ev(STRANGER, f"A {ref}"))
            await fake.queue.put(ev(PARTNER, f"A {ref}", gid=OTHER_GROUP))
            await fake.queue.put(ev(STRANGER, "/child pin Kid 0000"))
            await asyncio.sleep(0.3)
            assert store.get_video("aaaaaaaaaaa", "kid")["status"] == "pending"
            assert not store.get_profile("kid")["pin"]
            # allow-listed partner approves in the group
            await fake.queue.put(ev(PARTNER, f"A {ref}"))
            assert await _wait(lambda: store.get_video("aaaaaaaaaaa", "kid")["status"] == "approved")
            # the code is spent for the other parent too
            n = len(fake.sent)
            await fake.queue.put(ev(YOU, f"D {ref}"))
            assert await _wait(lambda: len(fake.sent) > n)
            assert "expired" in fake.sent[-1]["message"] and fake.sent[-1]["groupId"] == GROUP
            # second request denied by the other parent
            await bot.notify_new_request(store.get_video("bbbbbbbbbbb", "kid"), profile_id="kid")
            ref2 = int(re.search(r"^A (\d+)   ", fake.sent[-1]["message"], re.M).group(1))
            await fake.queue.put(ev(YOU, f"D {ref2}"))
            assert await _wait(lambda: store.get_video("bbbbbbbbbbb", "kid")["status"] == "denied")
            # commands from the group work; DM from an admin works and answers in the DM
            await fake.queue.put(ev(YOU, "/child gate Kid 2"))
            assert await _wait(lambda: store.get_profile("kid")["gate_level"] == 2)
            n = len(fake.sent)
            await fake.queue.put(ev(PARTNER, "/help", gid=None))
            assert await _wait(lambda: len(fake.sent) > n)
            assert fake.sent[-1].get("recipient") == [PARTNER]
        finally:
            await bot.stop()
            await runner.cleanup()

    asyncio.run(run())


# --- Signal message features: picture, edits, profile name ---

class _RecordingTransport:
    """SignalTransport with rpc recorded instead of sent."""

    def __new__(cls):
        from bot.signal_bot import SignalTransport
        t = SignalTransport("http://signal-cli:8080", ACC, client=httpx.AsyncClient())
        t.calls, t._next = [], [1000]

        async def rpc(method, params):
            t._next[0] += 1
            t.calls.append((method, params))
            return {"timestamp": t._next[0]}
        t.rpc = rpc
        return t


def test_send_photo_attaches_the_picture():
    from io import BytesIO
    from bot.signal_bot import SigBotAPI
    t = _RecordingTransport()
    jpeg = b"\xff\xd8\xff\xe0" + b"x" * 100
    asyncio.run(SigBotAPI(t).send_photo(ACC, photo=BytesIO(jpeg), caption="**Fish**", parse_mode="markdown"))
    method, params = t.calls[-1]
    assert method == "send" and params["message"] == "Fish" and params["textStyle"] == ["0:4:BOLD"]
    assert params["attachments"][0].startswith("data:image/jpeg;filename=thumbnail.jpg;base64,")
    asyncio.run(SigBotAPI(t).send_photo(ACC, photo=BytesIO(b"x" * 3_000_000), caption="big"))
    assert "attachments" not in t.calls[-1][1]                  # too big: text only


def test_edits_target_the_original_message_within_limits():
    from bot.signal_bot import MAX_EDITS, SigMessage, SigQuery
    t = _RecordingTransport()

    async def run():
        msg = await t.send(ACC, "**Fish song**", "markdown", _markup())
        q = SigQuery(t, "approve_fun:kid:x", SigMessage(t, ACC), msg.timestamp)
        await q.edit_message_reply_markup(reply_markup=Keyboard([[Button("Revoke", callback_data="revoke:kid:x")]]))
        params = t.calls[-1][1]
        assert params["editTimestamp"] == msg.timestamp
        assert params["message"].startswith("Fish song\n\nReply with a code:")   # original text kept
        assert "attachments" not in params
        for _ in range(MAX_EDITS):
            await q.edit_message_text("x")
        assert "editTimestamp" not in t.calls[-1][1]            # past the edit limit: a new message
        other = await t.send(ADMIN2, "hi")
        q2 = SigQuery(t, "deny:kid:x", SigMessage(t, ACC), other.timestamp)
        await q2.edit_message_text("y")
        assert "editTimestamp" not in t.calls[-1][1]            # never edits a message in another chat
    asyncio.run(run())


def test_profile_name_is_set_once(store):
    async def run():
        bot = SignalBot({"url": "http://signal-cli:8080", "account": ACC, "admins": [ACC], "name": "ApprovalBot"},
                        video_store=store)
        bot.transport = _RecordingTransport()
        await bot._set_profile_name()
        await bot._set_profile_name()
        calls = [c for c in bot.transport.calls if c[0] == "updateProfile"]
        assert len(calls) == 1 and calls[0][1]["givenName"] == "ApprovalBot"
    asyncio.run(run())
    assert signal_config_from_env({"BRG_SIGNAL_ACCOUNT": ACC})["name"] == "ApprovalBot"


# --- choices as Signal polls ---

def poll_vote(src, poll_ts, index, account=ACC, gid=None, sync=False):
    vote = {"authorNumber": account, "targetSentTimestamp": poll_ts, "optionIndexes": [index], "voteCount": 1}
    if sync:
        e = note_to_self("", dest=account)
        e["envelope"]["sourceNumber"] = account
        e["envelope"]["syncMessage"]["sentMessage"].pop("message")
        e["envelope"]["syncMessage"]["sentMessage"]["pollVote"] = vote
        if gid:
            e["envelope"]["syncMessage"]["sentMessage"]["groupInfo"] = {"groupId": gid}
            e["envelope"]["syncMessage"]["sentMessage"].pop("destinationNumber")
    else:
        e = dm(src, None, pollVote=vote, **({"groupInfo": {"groupId": gid, "type": "DELIVER"}} if gid else {}))
        e["envelope"]["dataMessage"].pop("message")
    e["account"] = account
    return e


async def _fake_bot(store, **cfg_extra):
    fake = FakeSignal(account=cfg_extra.get("account", ACC))
    app = web.Application()
    app.router.add_post("/api/v1/rpc", fake.rpc)
    app.router.add_get("/api/v1/events", fake.events)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    cfg = {"url": f"http://127.0.0.1:{port}", "account": ACC, "admins": [ACC, ADMIN2], **cfg_extra}
    bot = SignalBot(cfg, video_store=store)
    await bot.start()
    return fake, bot, runner


def test_extract_admin_vote():
    from bot.signal_bot import extract_admin_vote
    assert extract_admin_vote(poll_vote(ADMIN2, 55, 1), ACC, [ACC, ADMIN2])[:4] == (ADMIN2, ADMIN2, 55, 1)
    assert extract_admin_vote(poll_vote(STRANGER, 55, 1), ACC, [ACC, ADMIN2]) is None
    assert extract_admin_vote(poll_vote(ADMIN2, 55, 1, gid=OTHER_GROUP), ACC, [ACC, ADMIN2], GROUP) is None
    assert extract_admin_vote(poll_vote(ACC, 55, 2, sync=True), ACC, [ACC])[:4] == (ACC, ACC, 55, 2)
    other_author = poll_vote(ADMIN2, 55, 1)
    other_author["envelope"]["dataMessage"]["pollVote"]["authorNumber"] = STRANGER
    assert extract_admin_vote(other_author, ACC, [ACC, ADMIN2]) is None          # someone else's poll
    cleared = poll_vote(ADMIN2, 55, 1)
    cleared["envelope"]["dataMessage"]["pollVote"]["optionIndexes"] = []
    assert extract_admin_vote(cleared, ACC, [ACC, ADMIN2]) is None               # a vote taken back
    assert extract_admin_text(poll_vote(ADMIN2, 55, 1), ACC, [ACC, ADMIN2]) is None


def test_request_comes_with_a_poll_and_a_vote_decides(store):
    async def run():
        fake, bot, runner = await _fake_bot(store, admins=[ADMIN2, ACC])     # requests go to ADMIN2
        try:
            store.add_video(video_id="abcdefghijk", title="Fish song", channel_name="Ch", duration=60, profile_id="kid")
            await bot.notify_new_request(store.get_video("abcdefghijk", "kid"), profile_id="kid")
            msg = fake.sent[-1]
            assert msg["recipient"] == [ADMIN2]
            assert "Reply with a code" not in msg["message"] and msg["message"].endswith("watch?v=abcdefghijk")
            poll = [c for c in fake.calls if c["method"] == "sendPollCreate"][-1]
            p = poll["params"]
            assert p["question"] == "Fish song" and p["noMulti"] is True and p["recipient"] == msg["recipient"]
            assert p["option"] == ["Approve as Educational", "Approve as Fun", "Deny",
                                   "Allow the whole channel as Educational", "Allow the whole channel as Fun",
                                   "Block the channel"]
            # a stranger's vote changes nothing
            await fake.queue.put(poll_vote(STRANGER, poll["_ts"], 1))
            await asyncio.sleep(0.3)
            assert store.get_video("abcdefghijk", "kid")["status"] == "pending"
            # the admin votes "Approve as Fun"
            await fake.queue.put(poll_vote(ADMIN2, poll["_ts"], 1))
            assert await _wait(lambda: store.get_video("abcdefghijk", "kid")["status"] == "approved")
            assert store.get_video("abcdefghijk", "kid")["category"] == "fun"
            # the poll is closed and the request edited, with commands and no follow-up poll
            assert await _wait(lambda: any(c["method"] == "sendPollTerminate"
                                           and c["params"]["pollTimestamp"] == poll["_ts"] for c in fake.calls))
            assert await _wait(lambda: any(m.get("editTimestamp") == msg["_ts"] for m in fake.sent))
            edit = next(m for m in fake.sent if m.get("editTimestamp") == msg["_ts"])
            assert edit["message"].startswith("Approved as Fun\n\nFish song")
            assert edit["message"].endswith("Revoke: /revoke_abcdefghijk\nMove to Educational: /edu_abcdefghijk")
            assert [c for c in fake.calls if c["method"] == "sendPollCreate"][-1] is poll
            # the commands in it work
            await fake.queue.put(dm(ADMIN2, "/edu_abcdefghijk"))
            assert await _wait(lambda: store.get_video("abcdefghijk", "kid")["category"] == "edu")
            assert await _wait(lambda: fake.sent[-1]["message"] == "Moved to Educational: Fish song")
            await fake.queue.put(dm(ADMIN2, "/revoke_abcdefghijk"))
            assert await _wait(lambda: store.get_video("abcdefghijk", "kid")["status"] == "denied")
            await fake.queue.put(dm(ADMIN2, "/fun_abcdefghijk"))
            assert await _wait(lambda: "not approved" in fake.sent[-1]["message"])
            # a later vote on the closed poll ("Approve as Educational") does nothing
            await fake.queue.put(poll_vote(ADMIN2, poll["_ts"], 0))
            await asyncio.sleep(0.3)
            assert store.get_video("abcdefghijk", "kid")["status"] == "denied"
        finally:
            await bot.stop()
            await runner.cleanup()
    asyncio.run(run())


def test_group_poll_and_vote_from_the_linked_phone(store):
    async def run():
        fake, bot, runner = await _fake_bot(store, group=GROUP)
        try:
            store.add_video(video_id="aaaaaaaaaaa", title="Song a", channel_name="Ch", duration=60, profile_id="kid")
            await bot.notify_new_request(store.get_video("aaaaaaaaaaa", "kid"), profile_id="kid")
            poll = [c for c in fake.calls if c["method"] == "sendPollCreate"][-1]
            assert poll["params"]["groupId"] == GROUP
            await fake.queue.put(poll_vote(ADMIN2, poll["_ts"], 2, gid=OTHER_GROUP))     # another group
            await asyncio.sleep(0.3)
            assert store.get_video("aaaaaaaaaaa", "kid")["status"] == "pending"
            await fake.queue.put(poll_vote(ACC, poll["_ts"], 2, gid=GROUP, sync=True))   # Deny, from the owner's phone
            assert await _wait(lambda: store.get_video("aaaaaaaaaaa", "kid")["status"] == "denied")
        finally:
            await bot.stop()
            await runner.cleanup()
    asyncio.run(run())


def test_codes_are_sent_when_the_poll_fails(store):
    async def run():
        fake, bot, runner = await _fake_bot(store, admins=[ADMIN2, ACC])
        fake.fail_polls = True
        try:
            store.add_video(video_id="abcdefghijk", title="Fish song", channel_name="Ch", duration=60, profile_id="kid")
            await bot.notify_new_request(store.get_video("abcdefghijk", "kid"), profile_id="kid")
            assert "Reply with a code" in fake.sent[-1]["message"]
            ref = int(re.search(r"^D (\d+)   ", fake.sent[-1]["message"], re.M).group(1))
            await fake.queue.put(dm(ADMIN2, f"D {ref}"))
            assert await _wait(lambda: store.get_video("abcdefghijk", "kid")["status"] == "denied")
        finally:
            await bot.stop()
            await runner.cleanup()
    asyncio.run(run())


def test_polls_can_be_turned_off():
    assert signal_config_from_env({"BRG_SIGNAL_ACCOUNT": ACC})["polls"] is True
    assert signal_config_from_env({"BRG_SIGNAL_ACCOUNT": ACC, "BRG_SIGNAL_POLLS": "0"})["polls"] is False


# --- admins listed by Signal UUID (a member who hides their number has no sourceNumber) ---

HIDDEN = "11111111-2222-4333-8444-555555555555"      # fake ACI of an admin who hides their number
OTHER_UUID = "99999999-8888-4777-8666-555555555555"


def uuid_ev(uuid, text, gid=GROUP, account=ACC, **extra):
    e = in_group(None, text, gid=gid) if gid else dm(None, text)
    e["envelope"].pop("sourceNumber")
    e["envelope"].update({"sourceUuid": uuid, "source": uuid})
    e["envelope"]["dataMessage"].update(extra)
    e["account"] = account
    return e


def test_config_accepts_uuid_admins():
    base = {"BRG_SIGNAL_ACCOUNT": ACC}
    assert signal_config_from_env({**base, "BRG_SIGNAL_ADMIN": f"{ADMIN2}, {HIDDEN}"})["admins"] == [ADMIN2, HIDDEN]
    assert signal_config_from_env({**base, "BRG_SIGNAL_ADMIN": f"{ADMIN2},{HIDDEN[:-1]}"}) is None
    assert signal_config_from_env({**base, "BRG_SIGNAL_ADMIN": f"{ADMIN2},bob"}) is None
    assert signal_config_from_env({**base, "BRG_SIGNAL_ADMIN": " , "}) is None


def test_inbound_filter_uuid_admin():
    admins = [ADMIN2, HIDDEN]
    got = extract_admin_text(uuid_ev(HIDDEN, "/help"), ACC, admins, GROUP)
    assert got[:3] == (group_chat(GROUP), HIDDEN, "/help")
    assert extract_admin_text(uuid_ev(OTHER_UUID, "/help"), ACC, admins, GROUP) is None
    assert extract_admin_text(uuid_ev(HIDDEN, "/help", gid=OTHER_GROUP), ACC, admins, GROUP) is None
    # a number admin whose event also carries a UUID that is not listed still matches on the number
    e = in_group(ADMIN2, "/help"); e["envelope"]["sourceUuid"] = OTHER_UUID
    assert extract_admin_text(e, ACC, admins, GROUP)[1] == ADMIN2


def test_uuid_admin_votes_and_commands_end_to_end(store):
    async def run():
        fake = FakeSignal(account=ACC)
        app = web.Application()
        app.router.add_post("/api/v1/rpc", fake.rpc)
        app.router.add_get("/api/v1/events", fake.events)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        cfg = {"url": f"http://127.0.0.1:{port}", "account": ACC, "admins": [ADMIN2, HIDDEN], "group": GROUP,
               "polls": True}
        bot = SignalBot(cfg, video_store=store)
        await bot.start()
        try:
            for vid in ("aaaaaaaaaaa", "bbbbbbbbbbb"):
                store.add_video(video_id=vid, title=f"Song {vid[0]}", channel_name="Ch", duration=60, profile_id="kid")
            await bot.notify_new_request(store.get_video("aaaaaaaaaaa", "kid"), profile_id="kid")
            poll = next(c for c in reversed(fake.calls) if c["method"] == "sendPollCreate")
            poll_ts = poll["_ts"]

            def vote(uuid, ts=None):
                e = uuid_ev(uuid, "", pollVote={"authorNumber": ACC, "targetSentTimestamp": poll_ts,
                                                "optionIndexes": [0], "voteCount": 1})
                e["envelope"]["dataMessage"].pop("message")
                return e
            await fake.queue.put(vote(OTHER_UUID))                 # not on the list: dropped
            await asyncio.sleep(0.3)
            assert store.get_video("aaaaaaaaaaa", "kid")["status"] == "pending"
            await fake.queue.put(vote(HIDDEN))                     # listed UUID: counts
            assert await _wait(lambda: store.get_video("aaaaaaaaaaa", "kid")["status"] != "pending")
            await fake.queue.put(uuid_ev(OTHER_UUID, "/child gate Kid 4"))
            await asyncio.sleep(0.3)
            assert store.get_profile("kid")["gate_level"] != 4
            await fake.queue.put(uuid_ev(HIDDEN, "/child gate Kid 2"))
            assert await _wait(lambda: store.get_profile("kid")["gate_level"] == 2)
        finally:
            await bot.stop()
            await runner.cleanup()

    asyncio.run(run())
