"""Approval mixin: video request notifications, auto-approve, child selector, profile deletion."""

import logging
import re
from io import BytesIO
from urllib.parse import urlparse

import aiohttp
from bot.ui import Button, Keyboard, Update

from bot.helpers import _md, _md_escape, _answer_bg, _edit_msg, MD
from youtube.extractor import format_duration, THUMB_ALLOWED_HOSTS

logger = logging.getLogger(__name__)


class ApprovalMixin:
    """Approval-related methods extracted from BrainRotGuardBot."""

    async def notify_new_request(self, video: dict, profile_id: str = "default") -> None:
        """Send parent a notification about a new video request with Approve/Deny buttons."""
        if not self._app:
            logger.warning("Bot not started, cannot send notification")
            return

        video_id = video['video_id']
        title = video['title']
        duration = format_duration(video.get('duration'))
        is_short = video.get('is_short')
        if is_short:
            yt_link = f"https://www.youtube.com/shorts/{video_id}"
        else:
            yt_link = f"https://www.youtube.com/watch?v={video_id}"

        # Include child name in notification if multiple profiles exist
        profiles = self._get_profiles()
        child_name = ""
        if len(profiles) > 1:
            p = self.video_store.get_profile(profile_id)
            child_name = p["display_name"] if p else ""

        # Check if already approved for another child
        other = self.video_store.find_video_approved_for_others(video_id, profile_id)
        cross_child_note = ""
        if other and len(profiles) > 1:
            other_profile = self.video_store.get_profile(other["profile_id"])
            other_name = other_profile["display_name"] if other_profile else self.tr("another child")
            cross_child_note = f"\n_{self.tr('Already approved for {name}', name=other_name)}_"

        heading = (self.tr("{name} wants to watch", name=child_name) if child_name
                   else self.tr("New video request"))
        details = " \u00b7 ".join(x for x in (
            self.tr("Short") if is_short else "", video['channel_name'], duration) if x)
        other_line = self.tr("Already approved for {name}", name=other_name) if cross_child_note else ""
        caption = _md(
            f"{heading}\n\n"
            f"**{_md_escape(title)}**\n"
            f"{_md_escape(details)}\n"
            f"{_md_escape(yt_link)}"
            + (f"\n\n_{_md_escape(other_line)}_" if other_line else "")
        )
        plain_text = f"{heading}\n\n{title}\n{details}\n{yt_link}" + (f"\n\n{other_line}" if other_line else "")

        # Use profile_id in callback data — short enough to fit 64-byte limit
        # Format: action:profile_id:video_id (profile_id max ~20 chars)
        pid = profile_id
        buttons = [
            [Button(self.tr("Watch on YouTube"), url=yt_link)],
        ]
        # If cross-child approved, show auto-approve button
        if other and len(profiles) > 1:
            buttons.append([
                Button(self.tr("Approve, as for {name}", name=other_name), callback_data=f"autoapprove:{pid}:{video_id}"),
            ])
        buttons.extend([
            [
                Button(self.tr("Approve as Educational"), callback_data=f"approve_edu:{pid}:{video_id}"),
                Button(self.tr("Approve as Fun"), callback_data=f"approve_fun:{pid}:{video_id}"),
            ],
            [
                Button(self.tr("Deny"), callback_data=f"deny:{pid}:{video_id}"),
            ],
            [
                Button(self.tr("Allow the whole channel as Educational"), callback_data=f"allowchan_edu:{pid}:{video_id}"),
                Button(self.tr("Allow the whole channel as Fun"), callback_data=f"allowchan_fun:{pid}:{video_id}"),
            ],
            [
                Button(self.tr("Block the channel"), callback_data=f"blockchan:{pid}:{video_id}"),
            ],
        ])
        keyboard = Keyboard(buttons, question=title)

        try:
            # Try to send with thumbnail (only fetch from known YouTube CDN domains)
            thumbnail_url = video.get('thumbnail_url')
            if thumbnail_url:
                parsed = urlparse(thumbnail_url)
                if not parsed.hostname or parsed.hostname not in THUMB_ALLOWED_HOSTS:
                    thumbnail_url = None
            if thumbnail_url:
                try:
                    timeout = aiohttp.ClientTimeout(total=5)
                    async with aiohttp.ClientSession(timeout=timeout) as session:
                        async with session.get(thumbnail_url) as resp:
                            if resp.status == 200:
                                photo_data = BytesIO(await resp.read())
                                await self._app.bot.send_photo(
                                    chat_id=self.admin_chat_target,
                                    photo=photo_data,
                                    caption=caption,
                                    reply_markup=keyboard,
                                    parse_mode=MD,
                                )
                                return
                except Exception as e:
                    logger.warning(f"Failed to send thumbnail: {e}")

            # Fallback: send text message without photo
            await self._app.bot.send_message(
                chat_id=self.admin_chat_target,
                text=caption,
                reply_markup=keyboard,
                parse_mode=MD,
            )
        except Exception as e:
            logger.warning(f"Markdown notification failed for video {video_id}: {e}")
            try:
                await self._app.bot.send_message(
                    chat_id=self.admin_chat_target,
                    text=plain_text,
                    reply_markup=keyboard,
                )
            except Exception as fallback_error:
                logger.error(f"Failed to notify about video {video_id}: {fallback_error}")

    async def _cb_child_select(self, query, update: Update, context, profile_id: str) -> None:
        """Handle child selector button press."""
        chat_id = update.effective_chat.id
        pending = self._pending_cmd.pop(chat_id, None)
        if not pending:
            await query.answer(self.tr("No pending command."))
            return

        handler_fn = pending["handler"]
        ctx = pending["context"]

        if profile_id == "__all__":
            # Execute for all profiles
            profiles = self._get_profiles()
            for p in profiles:
                cs = self._child_store(p["id"])
                await handler_fn(update, ctx, cs, p)
        else:
            p = self.video_store.get_profile(profile_id)
            if not p:
                await query.answer(self.tr("Profile not found."))
                return
            cs = self._child_store(profile_id)
            await handler_fn(update, ctx, cs, p)

        # Remove the selector message
        try:
            await query.edit_message_text(self.tr("Done."))
        except Exception:
            pass

    async def _cb_auto_approve(self, query, profile_id: str, video_id: str) -> None:
        """Handle auto-approve from cross-child notification."""
        cs = self._child_store(profile_id)
        video = cs.get_video(video_id)
        if not video or video["status"] != "pending":
            await query.answer(self.tr("No longer pending."))
            return
        # Copy category from the other profile's approval
        other = self.video_store.find_video_approved_for_others(video_id, profile_id)
        cat = other.get("category", "fun") if other else "fun"
        cs.update_status(video_id, "approved")
        cs.set_video_category(video_id, cat)

        if self.on_video_change:
            self.on_video_change()

        yt_link = f"https://www.youtube.com/watch?v={video_id}"
        status_label = self.tr("Approved as {category}, as for the other child", category=self.cat_label(cat))
        result_text = _md(
            f"{_md_escape(status_label)}\n\n"
            f"**{_md_escape(video['title'])}**\n"
            f"{_md_escape(video['channel_name'])}\n"
            f"{_md_escape(yt_link)}\n\n"
            f"{_md_escape(self._undo_hint(video_id, cat))}"
        )
        reply_markup = None
        try:
            await query.edit_message_caption(caption=result_text, reply_markup=reply_markup, parse_mode=MD)
        except Exception:
            await query.edit_message_text(text=result_text, reply_markup=reply_markup, parse_mode=MD)

    def _undo_hint(self, video_id: str, category: str) -> str:
        """The commands that revoke an approval or move it to the other category."""
        other = "edu" if category == "fun" else "fun"
        cmd_id = video_id.replace("-", "_")
        return self.tr("Revoke: /revoke_{cmd_id}\nMove to {category}: /{other}_{cmd_id}",
                       cmd_id=cmd_id, category=self.cat_label(other), other=other)

    def _approved_markup(self, profile_id: str, video_id: str, category: str) -> Keyboard:
        """Buttons left on an approved video: revoke it, or move it to the other category."""
        other = "edu" if category == "fun" else "fun"
        return Keyboard([[
            Button(self.tr("Revoke"), callback_data=f"revoke:{profile_id}:{video_id}"),
            Button(
                self.tr("Move to {category}", category=self.cat_label(other, short=True)),
                callback_data=f"setcat_{other}:{profile_id}:{video_id}",
            ),
        ]])

    async def _cb_resend(self, query, profile_id: str, video_id: str) -> None:
        """Resend notification for a pending video from /pending list."""
        cs = self._child_store(profile_id)
        video = cs.get_video(video_id)
        if not video or video['status'] != 'pending':
            await query.answer(self.tr("No longer pending."))
            return
        _answer_bg(query, self.tr("Resending..."))
        await self.notify_new_request(video, profile_id=profile_id)

    async def _cb_child_delete_confirm(self, query, profile_id: str) -> None:
        """Handle profile deletion confirmation."""
        p = self.video_store.get_profile(profile_id)
        if not p:
            await query.answer(self.tr("Profile not found."))
            return
        if self.video_store.delete_profile(profile_id):
            if self.on_channel_change:
                self.on_channel_change()
            await _edit_msg(query, _md(self.tr(
                "Deleted profile: **{name}** and all associated data.",
                name=p["display_name"],
            )))
        else:
            await query.answer(self.tr("Failed to delete profile."))

    async def _cb_video_action(self, query, action: str, profile_id: str, video_id: str) -> None:
        """Handle approve/deny/revoke/allowchan/blockchan/setcat actions on a video."""
        if not re.fullmatch(r'[a-zA-Z0-9_-]{11}', video_id):
            await query.answer(self.tr("This button is no longer valid."))
            return
        cs = self._child_store(profile_id)
        video = cs.get_video(video_id)
        if not video:
            await query.answer(self.tr("Video not found."))
            return

        # Category toggle on approved videos (no status change)
        if action in ("setcat_edu", "setcat_fun") and video["status"] == "approved":
            cat = "edu" if action == "setcat_edu" else "fun"
            cs.set_video_category(video_id, cat)
            cat_label = self.cat_label(cat)
            _answer_bg(query, self.tr("Moved to {category}", category=cat_label))
            reply_markup = self._approved_markup(profile_id, video_id, cat)
            try:
                await query.edit_message_reply_markup(reply_markup=reply_markup)
            except Exception:
                pass
            if self.on_video_change:
                self.on_video_change()
            return

        yt_link = f"https://www.youtube.com/watch?v={video_id}"
        duration = format_duration(video.get('duration'))
        approved = False

        if action == "approve" and video['status'] == 'pending':
            cs.update_status(video_id, "approved")
            cs.set_video_category(video_id, "fun")
            status_label = self.tr("Approved")
            _answer_bg(query, f"{status_label}: {video['title']}")
            approved = True
        elif action in ("approve_edu", "approve_fun") and video['status'] == 'pending':
            cat = "edu" if action == "approve_edu" else "fun"
            cs.update_status(video_id, "approved")
            cs.set_video_category(video_id, cat)
            status_label = self.tr("Approved as {category}", category=self.cat_label(cat))
            _answer_bg(query, f"{status_label}: {video['title']}")
            approved = True
        elif action == "deny" and video['status'] == 'pending':
            cs.update_status(video_id, "denied")
            status_label = self.tr("Denied")
            _answer_bg(query, f"{status_label}: {video['title']}")
        elif action == "revoke" and video['status'] == 'approved':
            cs.update_status(video_id, "denied")
            status_label = self.tr("Revoked")
            _answer_bg(query, f"{status_label}: {video['title']}")
        elif action == "allowchan":
            channel = video['channel_name']
            cid = video.get('channel_id')
            cs.add_channel(channel, "allowed", channel_id=cid)
            self._resolve_channel_bg(channel, cid, video_id=video_id, profile_id=profile_id)
            if video['status'] == 'pending':
                cs.update_status(video_id, "approved")
                cs.set_video_category(video_id, "fun")
                status_label = self.tr("Approved, and the whole channel is allowed")
                approved = True
            else:
                status_label = self.tr("Channel allowed (this video was already {status})", status=self.tr(video["status"]))
            _answer_bg(query, self.tr("Channel allowed: {channel}", channel=channel))
            if self.on_channel_change:
                self.on_channel_change(profile_id)
        elif action in ("allowchan_edu", "allowchan_fun"):
            cat = "edu" if action == "allowchan_edu" else "fun"
            channel = video['channel_name']
            cid = video.get('channel_id')
            cs.add_channel(channel, "allowed", channel_id=cid, category=cat)
            self._resolve_channel_bg(channel, cid, video_id=video_id, profile_id=profile_id)
            cat_label = self.cat_label(cat)
            if video['status'] == 'pending':
                cs.update_status(video_id, "approved")
                cs.set_video_category(video_id, cat)
                status_label = self.tr("Approved, and the whole channel is allowed as {category}", category=cat_label)
                approved = True
            else:
                status_label = self.tr("Channel allowed as {category} (this video was already {status})",
                                       category=cat_label, status=self.tr(video["status"]))
            _answer_bg(query, self.tr("Channel allowed as {category}: {channel}",
                                      category=cat_label, channel=channel))
            if self.on_channel_change:
                self.on_channel_change(profile_id)
        elif action == "blockchan":
            channel = video['channel_name']
            cid = video.get('channel_id')
            cs.add_channel(channel, "blocked", channel_id=cid)
            self._resolve_channel_bg(channel, cid, video_id=video_id, profile_id=profile_id)
            if video['status'] == 'pending':
                cs.update_status(video_id, "denied")
                status_label = self.tr("Denied, and the channel is blocked")
            else:
                status_label = self.tr("Channel blocked (this video was already {status})", status=self.tr(video["status"]))
            _answer_bg(query, self.tr("Channel blocked: {channel}", channel=channel))
            if self.on_channel_change:
                self.on_channel_change(profile_id)
        else:
            _answer_bg(query, self.tr("Already {status} — no change needed.", status=self.tr(video["status"])))
            return

        if self.on_video_change:
            self.on_video_change()

        details = " \u00b7 ".join(x for x in (video['channel_name'], duration) if x)
        result_text = _md(
            f"{_md_escape(status_label)}\n\n"
            f"**{_md_escape(video['title'])}**\n"
            f"{_md_escape(details)}\n"
            f"{_md_escape(yt_link)}"
            + (f"\n\n{_md_escape(self._undo_hint(video_id, (cs.get_video(video_id) or {}).get('category') or 'fun'))}"
               if approved else "")
        )
        # No follow-up choices: Revoke and Move are commands (/revoke_<id>, /approved).
        reply_markup = None

        try:
            await query.edit_message_caption(caption=result_text, reply_markup=reply_markup, parse_mode=MD)
        except Exception:
            await query.edit_message_text(text=result_text, reply_markup=reply_markup, parse_mode=MD)
