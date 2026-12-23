"""Tests for data/player_state.py: sessions, staleness and the command queue, with a fake clock."""

import asyncio

import pytest

from data import player_state as ps
from data.player_state import NotDeliverable, PlayerRegistry


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def reg(clock):
    return PlayerRegistry(clock=clock)


def tick(reg, clock, state="playing", secs=3, video="vid1", client="clientAAAA", pos=10):
    clock.advance(secs)
    return reg.report("kid", client, video, state, pos, 600)


def test_idle_without_report(reg):
    v = reg.view("kid")
    assert v.status == "idle" and v.record is None and v.session_seconds is None


def test_session_starts_and_counts_playing_time(reg, clock):
    tick(reg, clock, secs=0)
    for _ in range(4):
        tick(reg, clock)
    v = reg.view("kid")
    assert v.status == "playing"
    assert v.session_seconds == 12
    assert v.session_started_at == 1_000_000.0


def test_paused_time_not_counted(reg, clock):
    tick(reg, clock, secs=0)
    tick(reg, clock)
    tick(reg, clock, state="paused")
    for _ in range(5):
        tick(reg, clock, state="paused", secs=3)
    tick(reg, clock, state="playing", secs=3)   # first playing report after a pause adds nothing
    assert reg.view("kid").session_seconds == 3
    assert reg.view("kid").status == "playing"


def test_report_delta_is_capped(reg, clock):
    tick(reg, clock, secs=0)
    tick(reg, clock, secs=100)
    assert reg.view("kid").session_seconds == ps.PLAY_DELTA_CAP_SEC


def test_gap_ends_session_and_new_play_starts_another(reg, clock):
    tick(reg, clock, secs=0)
    tick(reg, clock)
    assert reg.view("kid").session_seconds == 3
    clock.advance(ps.SESSION_GAP_SEC + 1)
    assert reg.view("kid").session_seconds is None
    tick(reg, clock, secs=0)
    v = reg.view("kid")
    assert v.session_seconds == 0 and v.session_started_at == clock()


def test_video_change_keeps_session(reg, clock):
    tick(reg, clock, secs=0)
    tick(reg, clock)
    tick(reg, clock, video="vid2")
    v = reg.view("kid")
    assert v.session_seconds == 6 and v.record.video_id == "vid2"


def test_session_survives_page_change(reg, clock):
    tick(reg, clock, secs=0)
    tick(reg, clock)
    reg.stop("kid", "clientAAAA")
    clock.advance(1)
    reg.report("kid", "clientBBBB", "vid2", "playing", 0, 600)
    clock.advance(3)
    reg.report("kid", "clientBBBB", "vid2", "playing", 3, 600)
    assert reg.view("kid").session_seconds == 6


def test_second_client_takes_over(reg, clock):
    tick(reg, clock, secs=0)
    tick(reg, clock)
    tick(reg, clock, client="clientBBBB")
    assert reg.records["kid"].client_id == "clientBBBB"
    assert reg.view("kid").session_seconds == 6


def test_stale_after_30_seconds(reg, clock):
    tick(reg, clock, secs=0)
    clock.advance(ps.SYNC_STALE_SEC + 1)
    v = reg.view("kid")
    assert v.status == "idle"
    assert v.session_seconds == 0      # session still alive, only the player is gone


def test_ended_shows_as_paused(reg, clock):
    tick(reg, clock, state="ended")
    assert reg.view("kid").status == "paused"


def test_stop_ignores_wrong_client(reg, clock):
    tick(reg, clock)
    reg.stop("kid", "someoneElse")
    assert reg.view("kid").status == "playing"
    reg.stop("kid", "clientAAAA")
    assert reg.view("kid").status == "idle"


def test_queue_raises_when_idle(reg):
    with pytest.raises(NotDeliverable) as e:
        reg.queue("kid", "pause")
    assert str(e.value) == "idle"


def test_command_handed_out_once_to_owner(reg, clock):
    tick(reg, clock)
    cmd = reg.queue("kid", "skip", "vid9")
    assert reg.take("kid", "wrongClient") is None
    got = reg.take("kid", "clientAAAA")
    assert got is cmd and got.type == "skip" and got.video_id == "vid9"
    assert reg.take("kid", "clientAAAA") is None


def test_command_expires(reg, clock):
    tick(reg, clock)
    reg.queue("kid", "pause")
    clock.advance(ps.COMMAND_TTL_SEC + 1)
    assert reg.take("kid", "clientAAAA") is None


def test_newer_command_replaces_older(reg, clock):
    tick(reg, clock)
    reg.queue("kid", "pause")
    new = reg.queue("kid", "play")
    assert reg.take("kid", "clientAAAA") is new


def test_ack_sets_event(reg, clock):
    async def run():
        tick(reg, clock)
        cmd = reg.queue("kid", "pause")
        assert not cmd.delivered.is_set()
        reg.ack("kid", cmd.id)           # before it was taken: ignored
        assert not cmd.delivered.is_set()
        reg.take("kid", "clientAAAA")
        reg.ack("kid", "other")
        assert not cmd.delivered.is_set()
        reg.ack("kid", cmd.id)
        assert cmd.delivered.is_set()
    asyncio.run(run())
