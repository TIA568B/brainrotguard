"""What each open player is doing right now, held in memory.

The child's browser reports its state every few seconds (web/routers/player_sync.py).
Home Assistant reads it and queues play, pause and skip commands, which the browser
picks up in the reply to its next report. Nothing here touches the database, and a
restart empties it (every profile is then idle until a player reports again).
"""

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

SYNC_STALE_SEC = 30          # no report for this long: the profile is idle
SESSION_GAP_SEC = 600        # nothing played for this long: the session is over
PLAY_DELTA_CAP_SEC = 6       # most one report may add to the played seconds
COMMAND_TTL_SEC = 15         # an undelivered command is dropped after this


class NotDeliverable(Exception):
    """A command cannot reach a player. The message is the reason ('idle')."""


@dataclass
class PlayerRecord:
    client_id: str           # random per page load; the newest reporter owns the profile
    video_id: str
    state: str               # "playing" | "paused" | "ended"
    position: int
    duration: int            # 0 when unknown
    reported_at: float


@dataclass
class Session:
    """One run of watching. It outlives a page change (a skip on the watch page reloads the page)."""
    started_at: float
    seconds: float = 0.0
    last_playing_at: float = 0.0
    last_report_at: float = 0.0
    last_state: str = ""


@dataclass
class Command:
    id: str
    type: str                # "pause" | "play" | "skip"
    video_id: str            # only for "skip"
    created_at: float
    delivered: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class PlayerView:
    status: str                      # "playing" | "paused" | "idle"
    record: PlayerRecord | None
    session_seconds: int | None      # None when there is no session
    session_started_at: float | None


class PlayerRegistry:
    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self.records: dict[str, PlayerRecord] = {}
        self.sessions: dict[str, Session] = {}
        self.commands: dict[str, Command] = {}
        self._handed: dict[tuple[str, str], Command] = {}

    def _now(self, now: float | None) -> float:
        return self._clock() if now is None else now

    def report(self, profile_id: str, client_id: str, video_id: str, state: str,
               position: int, duration: int, now: float | None = None) -> PlayerRecord:
        now = self._now(now)
        sess = self.sessions.get(profile_id)
        if state == "playing":
            if sess is None or now - sess.last_playing_at > SESSION_GAP_SEC:
                sess = self.sessions[profile_id] = Session(started_at=now)
            elif sess.last_state == "playing":      # paused time never adds
                sess.seconds += min(max(0.0, now - sess.last_report_at), PLAY_DELTA_CAP_SEC)
            sess.last_playing_at = now
        if sess is not None:
            sess.last_report_at, sess.last_state = now, state
        rec = PlayerRecord(client_id, video_id, state, int(position), int(duration), now)
        self.records[profile_id] = rec
        return rec

    def stop(self, profile_id: str, client_id: str) -> None:
        rec = self.records.get(profile_id)
        if rec and rec.client_id == client_id:
            del self.records[profile_id]
            if profile_id in self.sessions:
                self.sessions[profile_id].last_state = "stopped"

    def view(self, profile_id: str, now: float | None = None) -> PlayerView:
        now = self._now(now)
        sess = self.sessions.get(profile_id)
        live = sess is not None and sess.last_playing_at and now - sess.last_playing_at <= SESSION_GAP_SEC
        seconds = int(sess.seconds) if live else None
        began = sess.started_at if live else None
        rec = self.records.get(profile_id)
        if rec is None or now - rec.reported_at > SYNC_STALE_SEC:
            return PlayerView("idle", rec, seconds, began)
        return PlayerView("playing" if rec.state == "playing" else "paused", rec, seconds, began)   # ended = paused

    def queue(self, profile_id: str, type: str, video_id: str = "", now: float | None = None) -> Command:
        now = self._now(now)
        if self.view(profile_id, now).status == "idle":
            raise NotDeliverable("idle")
        cmd = Command(uuid.uuid4().hex, type, video_id, now)
        self.commands[profile_id] = cmd
        return cmd

    def take(self, profile_id: str, client_id: str, now: float | None = None) -> Command | None:
        """The pending command, once, and only for the client that owns the profile."""
        now = self._now(now)
        for key in [k for k, c in self._handed.items() if now - c.created_at > COMMAND_TTL_SEC]:
            del self._handed[key]
        cmd = self.commands.get(profile_id)
        if cmd is None:
            return None
        if now - cmd.created_at > COMMAND_TTL_SEC:
            del self.commands[profile_id]
            return None
        rec = self.records.get(profile_id)
        if rec is None or rec.client_id != client_id:
            return None
        del self.commands[profile_id]
        self._handed[(profile_id, cmd.id)] = cmd
        return cmd

    def ack(self, profile_id: str, command_id: str) -> None:
        cmd = self._handed.pop((profile_id, command_id), None)
        if cmd:
            cmd.delivered.set()
