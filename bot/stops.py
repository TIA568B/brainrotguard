"""/timer and /kill: stop playback after a while, or close the front end for a while (every child)."""

import time

from bot.ui import Context, Update
from data import bedtime as bt
from utils import resolve_setting
from data import playback_stop as ps
from data.playback_stop import KILL_DEFAULT_SEC


class StopsMixin:
    """The parent's stop buttons. The web app checks the same settings on every page, play and heartbeat."""

    def _stops_tz(self) -> str:
        return self.config.watch_limits.timezone if self.config else ""

    async def _cmd_timer(self, update: Update, context: Context) -> None:
        if not await self._require_admin(update):
            return
        reply = update.effective_message.reply_text
        store, tz = self.video_store, self._stops_tz()
        arg = " ".join(context.args or []).strip().lower()
        if arg in ("off", "cancel", "stop", "clear"):
            had = ps.timer_state(store)[0] != "none"
            ps.clear_timer(store)
            await reply("Timer cleared. Videos can play again." if had else "No timer was set.")
            return
        if not arg:
            state, when = ps.timer_state(store)
            if state == "running":
                await reply(f"Videos stop at {ps.clock(when, tz)}, in {ps.format_duration(when - time.time())}.\n"
                            "Cancel: /timer off")
            elif state == "done":
                await reply(f"The timer has gone off. Videos stay stopped until {ps.clock(when, tz)}.\n"
                            "Turn them back on: /timer off")
            else:
                await reply("No timer is set. Example: /timer 5m stops videos in 5 minutes.")
            return
        seconds = ps.parse_duration(arg)
        if seconds is None:
            await reply("Use a time like /timer 5m, /timer 90s or /timer 1h30m (up to 24h), or /timer off.")
            return
        at = ps.set_timer(store, seconds, tz)
        await reply(f"Videos stop in {ps.format_duration(seconds)}, at {ps.clock(at, tz)}, for every child, "
                    "and stay stopped for the rest of the day.\nCancel: /timer off")

    async def _cmd_kill(self, update: Update, context: Context) -> None:
        if not await self._require_admin(update):
            return
        reply = update.effective_message.reply_text
        store, tz = self.video_store, self._stops_tz()
        arg = " ".join(context.args or []).strip().lower()
        if arg in ("off", "cancel", "stop", "clear", "end"):
            had = bool(ps.paused_until(store))
            ps.clear_pause(store)
            await reply("The app is open again." if had else "The app was not closed.")
            return
        if arg in ("status", "?"):
            until = ps.paused_until(store)
            await reply(f"The app is closed until {ps.clock(until, tz)}. Open it now: /kill off" if until
                        else "The app is open.")
            return
        seconds = ps.parse_duration(arg) if arg else KILL_DEFAULT_SEC
        if seconds is None:
            await reply("Use /kill for 30 minutes, or a time like /kill 10m or /kill 2h (up to 24h). /kill off opens it again.")
            return
        until = ps.set_pause(store, seconds)
        await reply(f"The app is closed for every child for {ps.format_duration(seconds)}, until {ps.clock(until, tz)}. "
                    "Anything playing stops within a few seconds.\nOpen it again: /kill off")

    async def _cmd_bedtime(self, update: Update, context: Context) -> None:
        if not await self._require_admin(update):
            return
        reply = update.effective_message.reply_text
        store, tz = self.video_store, self._stops_tz()
        arg = " ".join(context.args or []).strip().lower()
        if arg in ("off", "cancel", "disable"):
            bt.set_bedtime(store, bt.OFF)
            await reply("Bedtime mode is off. Watch shows every video all day.\nTurn it on: /bedtime 18:30")
            return
        if arg:
            value = bt.parse_hhmm(arg)
            if not value:
                await reply("Use a 24-hour time like /bedtime 18:30, or /bedtime off.")
                return
            bt.set_bedtime(store, value)
        now = time.time()
        time_now = ps.clock(now, tz)
        zone = "London time" if tz == "Europe/London" else (tz or "UTC")
        setting = bt.get_bedtime(store)
        if not setting:
            await reply(f"Bedtime mode is off. It is {time_now} now ({zone}).\nTurn it on: /bedtime 18:30")
            return
        morning = resolve_setting("schedule_start", store, tz_name=tz)
        on = bt.is_bedtime(store, morning, tz)
        state = ("On now: Watch shows only sleepy videos (bed, sleep, lullaby and so on)." if on
                 else "Not on now: Watch shows every approved video.")
        await reply(f"Bedtime is {setting} ({zone}). It is {time_now} now.\n{state}\n"
                    f"Change it: /bedtime HH:MM. Turn it off: /bedtime off")
