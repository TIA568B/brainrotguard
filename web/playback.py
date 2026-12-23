"""Shared by the regular watch page and the toddler player: find a video the child may watch."""

from fastapi import Request

from data import bedtime, playback_stop
from web.bedtime_terms import is_bedtime_video
from web.cache import build_catalog, invalidate_catalog_cache
from web.deps import get_extractor
from web.helpers import get_category_time_info, get_schedule_info, get_time_limit_info, resolve_setting_web


async def ensure_approved_video(request: Request, cs, video_id: str) -> dict | None:
    """The approved video row, or None.

    A video that is not in the DB yet but comes from an allowlisted channel is added and
    approved on the spot, the same as opening it from the channel catalog.
    """
    video = cs.get_video(video_id)
    if not video:
        metadata = await get_extractor(request).extract_metadata(video_id)
        if not metadata:
            return None
        if not cs.is_channel_allowed(metadata['channel_name'],
                                     channel_id=metadata.get('channel_id') or ""):
            return None
        cs.add_video(
            video_id=metadata['video_id'],
            title=metadata['title'],
            channel_name=metadata['channel_name'],
            thumbnail_url=metadata.get('thumbnail_url'),
            duration=metadata.get('duration'),
            channel_id=metadata.get('channel_id'),
            is_short=metadata.get('is_short', False),
            yt_view_count=metadata.get('view_count'),
        )
        cs.update_status(video_id, "approved")
        invalidate_catalog_cache(request.app.state)
        video = cs.get_video(video_id)
    if not video or video["status"] != "approved":
        return None
    return video


def bedtime_on(state, cs) -> bool:
    """Is bedtime mode on now (set with /bedtime)? Then only bedtime videos may be shown or played."""
    wl = state.wl_config
    if not state.video_store:
        return False
    start = resolve_setting_web("schedule_start", "", store=cs, wl_cfg=wl)
    return bedtime.is_bedtime(state.video_store, start, wl.timezone if wl else "")


def playable_videos(state, cs, channel: str = "") -> tuple[list[dict], bool]:
    """Catalog videos the child may start right now, and whether it is bedtime (nothing may play).

    Videos in a category whose daily budget is used up are left out, so a tap never
    lands on a time's-up page. With channel, only that channel's videos.
    """
    wl = state.wl_config
    if playback_stop.stopped(state.video_store):     # a parent's /timer went off, or /kill
        return [], True
    time_info = get_time_limit_info(store=cs, wl_cfg=wl)
    schedule = get_schedule_info(store=cs, wl_cfg=wl)
    if (time_info and time_info["exceeded"]) or (schedule and not schedule["allowed"]):
        return [], True
    videos = [v for v in build_catalog(state, channel_filter=channel, profile_id=cs.profile_id)
              if v.get("video_id")]
    if bedtime_on(state, cs):      # every toddler list, search and play goes through here
        videos = [v for v in videos if is_bedtime_video(v)]
        if not videos and not channel:
            return [], True
    cat_info = get_category_time_info(store=cs, wl_cfg=wl)
    if cat_info:
        spent = {c for c, info in cat_info["categories"].items() if info["exceeded"]}
        if spent:
            videos = [v for v in videos if (v.get("category") or "fun") not in spent]
            if not videos and not channel:     # nothing anywhere is left to play today
                return [], True
    return videos, False
