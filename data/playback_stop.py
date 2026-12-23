"""Parent stops from chat: /timer (playback stops after a while) and /kill (the front end closes for a while).

Both apply to every child profile. They are global settings in the settings table, as
epoch seconds, so they survive a restart and the bot and the web app share them.

- Timer: playback stops at `stop_timer_at` and stays stopped until `stop_timer_until`
  (the next local midnight), so the child cannot simply start another video.
  `/timer off` clears it.
- Pause: every page and API of the front end answers with a sleep screen until `paused_until`.
"""

import re
import time
from datetime import datetime, timedelta, timezone

TIMER_AT = "stop_timer_at"
TIMER_UNTIL = "stop_timer_until"
PAUSED_UNTIL = "paused_until"

MAX_DURATION_SEC = 24 * 3600
KILL_DEFAULT_SEC = 30 * 60      # /kill with no time, and the same default from Home Assistant

_DURATION_RE = re.compile(r"^(?:(\d+)h)?(?:(\d+)m(?:in)?)?(?:(\d+)s)?$")


def parse_duration(text: str) -> int | None:
    """Seconds in '5m', '90s', '1h', '1h30m' or a bare number of minutes; None when unreadable or zero."""
    text = (text or "").strip().lower().replace(" ", "")
    if text.isdigit():
        seconds = int(text) * 60
    else:
        m = _DURATION_RE.match(text)
        if not m or not any(m.groups()):
            return None
        h, mi, s = (int(g) if g else 0 for g in m.groups())
        seconds = h * 3600 + mi * 60 + s
    return seconds if 0 < seconds <= MAX_DURATION_SEC else None


def format_duration(seconds: int) -> str:
    """'5 min', '1 h 30 min', '45 s'."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes = round(seconds / 60)
    h, m = divmod(minutes, 60)
    if h and m:
        return f"{h} h {m} min"
    return f"{h} h" if h else f"{m} min"


def _tz(tz_name: str):
    if tz_name:
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(tz_name)
        except Exception:
            pass
    return timezone.utc


def clock(epoch: float, tz_name: str = "") -> str:
    """The local time of day, HH:MM."""
    return datetime.fromtimestamp(epoch, _tz(tz_name)).strftime("%H:%M")


def _next_midnight(epoch: float, tz_name: str) -> float:
    local = datetime.fromtimestamp(epoch, _tz(tz_name))
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.timestamp()


def _get(store, key: str) -> float:
    try:
        return float(store.get_setting(key, "") or 0)
    except ValueError:
        return 0.0


# --- timer ---

def set_timer(store, seconds: int, tz_name: str = "", now: float | None = None) -> float:
    """Stop playback `seconds` from now; it stays stopped until the next midnight. Returns the stop time."""
    now = time.time() if now is None else now
    at = now + seconds
    store.set_setting(TIMER_AT, str(int(at)))
    store.set_setting(TIMER_UNTIL, str(int(_next_midnight(at, tz_name))))
    return at


def clear_timer(store) -> None:
    store.set_setting(TIMER_AT, "")
    store.set_setting(TIMER_UNTIL, "")


def timer_state(store, now: float | None = None) -> tuple[str, float]:
    """('none' | 'running' | 'done', the stop time or the time it lifts)."""
    now = time.time() if now is None else now
    at, until = _get(store, TIMER_AT), _get(store, TIMER_UNTIL)
    if not at or (until and now >= until):
        return "none", 0.0
    if now < at:
        return "running", at
    return "done", until


# --- pause (/kill) ---

def set_pause(store, seconds: int, now: float | None = None) -> float:
    now = time.time() if now is None else now
    until = now + seconds
    store.set_setting(PAUSED_UNTIL, str(int(until)))
    return until


def clear_pause(store) -> None:
    store.set_setting(PAUSED_UNTIL, "")


def paused_until(store, now: float | None = None) -> float:
    """When the front end opens again, or 0 when it is not paused."""
    now = time.time() if now is None else now
    until = _get(store, PAUSED_UNTIL)
    return until if until > now else 0.0


# --- what the web app asks ---

def stopped(store, now: float | None = None) -> bool:
    """True while nothing may play: paused, or the timer has gone off."""
    if store is None:
        return False
    return bool(paused_until(store, now)) or timer_state(store, now)[0] == "done"


def seconds_to_stop(store, now: float | None = None) -> int:
    """Seconds until a running timer stops playback, or -1 when none is running."""
    if store is None:
        return -1
    now = time.time() if now is None else now
    state, at = timer_state(store, now)
    return max(0, int(at - now)) if state == "running" else -1


def tighter(a: int, b: int) -> int:
    """The smaller of two 'seconds left' values where -1 means no limit."""
    if a < 0:
        return b
    if b < 0:
        return a
    return min(a, b)
