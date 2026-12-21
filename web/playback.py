"""Shared by the regular watch page and the toddler player: find a video the child may watch."""

from fastapi import Request

from web.cache import invalidate_catalog_cache
from web.deps import get_extractor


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
