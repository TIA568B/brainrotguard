"""Bedtime mode: from the bedtime setting until the morning, the toddler view shows only sleepy videos.

One global setting, `bedtime` ("HH:MM" or "off"), set with /bedtime. Unset means DEFAULT_BEDTIME.
The window runs from bedtime, across midnight, to the morning start: the schedule start for today
(schedule_start, or a per-day override) or MORNING_DEFAULT when none is set. The existing schedule still
decides when the app is closed (sleep face); bedtime mode only narrows what plays inside the open hours.
"""

import re
from datetime import datetime, timezone

BEDTIME_KEY = "bedtime"
DEFAULT_BEDTIME = "18:30"
MORNING_DEFAULT = "06:00"
OFF = "off"

_HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_hhmm(text: str) -> str | None:
    """'6:30' -> '06:30'. None when it is not a 24-hour clock time."""
    m = _HHMM.match((text or "").strip())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None


def get_bedtime(store) -> str | None:
    """The bedtime as 'HH:MM', or None when bedtime mode is off."""
    raw = (store.get_setting(BEDTIME_KEY, "") or "").strip().lower()
    if raw == OFF:
        return None
    return parse_hhmm(raw) or (None if DEFAULT_BEDTIME == OFF else DEFAULT_BEDTIME)


def set_bedtime(store, value: str) -> None:
    store.set_setting(BEDTIME_KEY, value)


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def in_window(now_min: int, bedtime: str, morning: str) -> bool:
    """True when the minute of day is from bedtime until morning (the window may cross midnight)."""
    start, end = _minutes(bedtime), _minutes(morning)
    if start == end:
        return False
    if start < end:
        return start <= now_min < end
    return now_min >= start or now_min < end


def is_bedtime(store, morning_start: str = "", tz_name: str = "", now: datetime | None = None) -> bool:
    """Is bedtime mode on right now? morning_start is the schedule start for today, '' when none."""
    bedtime = get_bedtime(store)
    if not bedtime:
        return False
    if now is None:
        try:
            from zoneinfo import ZoneInfo
            now = datetime.now(ZoneInfo(tz_name) if tz_name else timezone.utc)
        except Exception:
            now = datetime.now(timezone.utc)
    morning = parse_hhmm(morning_start) or MORNING_DEFAULT
    return in_window(now.hour * 60 + now.minute, bedtime, morning)
