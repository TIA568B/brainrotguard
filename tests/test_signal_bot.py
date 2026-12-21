"""Signal backend: rendering, inbound filtering, reply codes, and an end-to-end run against a fake
signal-cli JSON-RPC HTTP server (POST /api/v1/rpc, GET /api/v1/events as SSE)."""

import asyncio
import json
import re
import time

import httpx
import pytest
from aiohttp import web
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from bot.signal_bot import (InboundGuard, ReplyCodes, SignalBot, extract_admin_text, group_chat,
                            md2_to_plain, signal_config_from_env)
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

def test_md2_to_plain():
    assert md2_to_plain(r"*Title:* My\_video \(1\)\!") == "Title: My_video (1)!"
    assert md2_to_plain(r"[Watch](https://www.youtube.com/watch?v=abc\_d)") == "Watch: https://www.youtube.com/watch?v=abc_d"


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
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Watch", url="https://www.youtube.com/watch?v=x")],
        [InlineKeyboardButton("Approve Edu", callback_data="approve_edu:kid:x"),
         InlineKeyboardButton("Approve Fun", callback_data="approve_fun:kid:x")],
        [InlineKeyboardButton("Deny", callback_data="deny:kid:x")],
        [InlineKeyboardButton("Allow channel (Edu)", callback_data="allowchan_edu:kid:x"),
         InlineKeyboardButton(" ", callback_data="noop")],
    ])


def test_reply_codes():
    c = ReplyCodes()
    ref, block = c.register(ACC, _markup())
    assert f"A {ref} = Approve Fun" in block and f"D {ref} = Deny" in block and f"E {ref} = Approve Edu" in block
    assert f"{ref} 4 = Allow channel (Edu)" in block and "Watch: https://" in block
    assert c.resolve(STRANGER, f"A {ref}") is None              # other chat
    assert c.resolve(ACC, f"a {ref}") == "approve_fun:kid:x"
    assert c.resolve(ACC, f"D {ref}") is None                   # single use: whole message spent
    ref2, _ = c.register(ACC, _markup())
    assert c.resolve(ACC, f"{ref2} 4") == "allowchan_edu:kid:x"
    ref3, _ = c.register(ACC, _markup())
    c._refs[ref3]["t"] -= 10 ** 6
    assert c.resolve(ACC, f"D {ref3}") is None                  # expired


# --- end to end against a fake signal-cli daemon ---

class FakeSignal:
    def __init__(self, account=ACC):
        self.account = account
        self.sent = []
        self.queue: asyncio.Queue = asyncio.Queue()
        self.ids = 0

    async def rpc(self, request):
        body = await request.json()
        assert body["jsonrpc"] == "2.0" and body["params"]["account"] == self.account
        if body["method"] == "send":
            self.sent.append(body["params"])
        return web.json_response({"jsonrpc": "2.0", "id": body["id"], "result": {"timestamp": now_ms()}})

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
        cfg = {"url": f"http://127.0.0.1:{port}", "account": ACC, "admins": [ACC, ADMIN2]}
        bot = SignalBot(cfg, video_store=store)
        await bot.start()
        try:
            fake.sent.clear()
            # 1. approval request goes out with reply codes
            store.add_video(video_id="abcdefghijk", title="Fish song", channel_name="Ch",
                            thumbnail_url=None, duration=60, profile_id="kid")
            await bot.notify_new_request(store.get_video("abcdefghijk", "kid"), profile_id="kid")
            msg = fake.sent[-1]["message"]
            assert fake.sent[-1]["recipient"] == [ADMIN2] or fake.sent[-1]["recipient"] == [ACC]
            ref = int(re.search(r"#(\d+) reply with", msg).group(1))
            assert "Fish song" in msg and f"A {ref} = " in msg and f"D {ref} = " in msg and "\\" not in msg
            # 2. a stranger's reply and a group reply change nothing
            await fake.queue.put(dm(STRANGER, f"A {ref}"))
            await fake.queue.put(dm(ADMIN2, f"A {ref}", groupInfo={"groupId": "g"}))
            await asyncio.sleep(0.3)
            assert store.get_video("abcdefghijk", "kid")["status"] == "pending"
            # 3. the admin approves from Note to Self
            await fake.queue.put(note_to_self(f"A {ref}"))
            assert await _wait(lambda: store.get_video("abcdefghijk", "kid")["status"] == "approved")
            # 4. replaying the same code does nothing more and says so
            n = len(fake.sent)
            await fake.queue.put(note_to_self(f"D {ref}"))
            assert await _wait(lambda: len(fake.sent) > n)
            assert "expired" in fake.sent[-1]["message"]
            assert store.get_video("abcdefghijk", "kid")["status"] == "approved"
            # 5. same commands as Telegram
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
    monkeypatch.setenv("BRG_NOTIFY_BACKEND", "telegram")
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
        cfg = {"url": f"http://127.0.0.1:{port}", "account": KIDSAFE, "admins": [YOU, PARTNER], "group": GROUP}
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
            ref = int(re.search(r"#(\d+) reply with", sent["message"]).group(1))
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
            ref2 = int(re.search(r"#(\d+) reply with", fake.sent[-1]["message"]).group(1))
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
