"""The child's player reports its state here and gets Home Assistant's play, pause and skip commands back."""

from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from web.deps import get_child_store
from web.helpers import VIDEO_ID_RE
from web.shared import limiter

router = APIRouter()


class SyncRequest(BaseModel):
    client_id: str = Field(min_length=8, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    video_id: str = Field("", max_length=20)           # empty when nothing is loaded
    state: Literal["playing", "paused", "ended", "stopped"]
    position_seconds: int = Field(0, ge=0, le=86400)
    duration_seconds: int = Field(0, ge=0, le=86400)
    ack: str = Field("", max_length=64)                # id of a command just received


@router.post("/api/player/sync")
@limiter.limit("40/minute")
async def player_sync(request: Request, body: SyncRequest):
    """Store this player's state. Title, channel and duration are read from the database, never from the request."""
    registry = request.app.state.players
    cs = get_child_store(request)
    profile = cs.profile_id
    if body.ack:
        registry.ack(profile, body.ack)
    if body.state == "stopped":
        registry.stop(profile, body.client_id)
        return JSONResponse({})
    video = cs.get_video(body.video_id) if VIDEO_ID_RE.match(body.video_id) else None
    if not video or video["status"] != "approved":
        return JSONResponse({})
    registry.report(profile, body.client_id, body.video_id, body.state, body.position_seconds,
                    int(video.get("duration") or 0) or body.duration_seconds)
    cmd = registry.take(profile, body.client_id)
    if not cmd:
        return JSONResponse({})
    return JSONResponse({"command": {"id": cmd.id, "type": cmd.type, "video_id": cmd.video_id}})
