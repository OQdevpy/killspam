"""Scan new members' bio + profile photo on join.

Order is cheapest-first: bio regex (free) -> local NudeNet (no API). Only a
clearly-explicit photo acts; ambiguous photos take no action (blocking on
uncertainty muted legit users). ponytail: join-only trigger means each account is
scanned once; pre-existing members are caught by message-content detection.
"""
import logging

from aiogram import Router, F
from aiogram.types import ChatJoinRequest, Message

from ..core import groups, nsfw, patterns
from .spam_detector import block_user, classify_spam
from .admin_notifier import action_keyboard, notify_group

router = Router()


# Scan more than the first profile photo: a common tactic is a clean first
# picture with explicit ones behind it. ponytail: cap at 10 most-recent photos
# to bound downloads/NudeNet runs — raise if spammers start padding past that.
_MAX_PROFILE_PHOTOS = 10


def is_severe(reason) -> bool:
    """Hard signals → ban + delete (priority over keyword mutes): a clearly-explicit
    profile photo, an explicit-channel link, or a malware/APK link. A generic spammy
    bio is NOT severe — it stays soft (mute + admin review). Ambiguous photos are no
    longer flagged at all, so they never reach here."""
    if not reason:
        return False
    return ("flagged explicit (NudeNet)" in reason
            or reason == "profile bio links a downloadable app (likely malware)"
            or reason == "profile bio links to explicit/adult content")


async def check_bio(bot, user_id, group_id=None) -> str | None:
    """Bio-only scan — one get_chat call, no photo downloads. The #1 escape tactic
    is a clean first message with the payload in the bio. Only a downloadable-binary
    link is a hard block; plain links and t.me/@channel info are often legit, so
    those go to the keyword+AI classifier (AI only when the group has a BYOK key).
    Cheap enough to run on a sender's first message, not just at join."""
    try:
        bio = (await bot.get_chat(user_id)).bio or ""
    except Exception:
        return None
    if not bio:
        return None
    if patterns.has_malware_link(bio):
        return "profile bio links a downloadable app (likely malware)"
    if patterns.has_explicit_link(bio):
        return "profile bio links to explicit/adult content"
    reason = classify_spam(bio, group_id=group_id)
    if reason:
        return f"profile bio looks like spam ({reason})"
    return None


_SUSPICIOUS_PHOTO = ("profile photo #{} looks revealing but not explicit "
                     "(NudeNet) — review, no auto-action")


async def scan_profile(bot, user, group_id=None) -> tuple[str | None, str | None]:
    """Full profile scan. Returns (block_reason, review_reason):
      block_reason  -> ACT (ban/mute): a bio hard-hit or a clearly-explicit photo.
      review_reason -> a revealing-but-covered / ambiguous photo: ALERT admins and
                       take NO automatic action (blocking on these muted legit users).
    At most one is set; a block always takes priority over a review."""
    reason = await check_bio(bot, user.id, group_id)
    if reason:
        return reason, None

    try:
        photos = await bot.get_user_profile_photos(user.id, limit=_MAX_PROFILE_PHOTOS)
    except Exception as e:
        logging.warning(f"Couldn't fetch profile photos for {user.id}: {e}")
        return None, None

    review = None
    for i, sizes in enumerate(photos.photos):  # one entry per photo; [-1] = largest size
        try:
            f = await bot.get_file(sizes[-1].file_id)
            buf = await bot.download_file(f.file_path)
            verdict = nsfw.assess(buf.read())
        except Exception as e:
            logging.warning(f"Profile photo #{i + 1} check failed for {user.id}: {e}")
            continue  # one bad photo shouldn't skip the rest
        if verdict == "explicit":
            return f"profile photo #{i + 1} flagged explicit (NudeNet)", None
        if verdict == "suspicious" and review is None:
            review = _SUSPICIOUS_PHOTO.format(i + 1)  # keep scanning for a hard hit
    return None, review


async def check_profile(bot, user, group_id=None) -> str | None:
    """Block reason only (bio + clearly-explicit photo). Suggestive photos surface
    separately via scan_profile; callers that only auto-act keep using this."""
    reason, _ = await scan_profile(bot, user, group_id)
    return reason


async def alert_suspicious(bot, chat_id: int, user, review_reason: str, chat_title=None) -> None:
    """A revealing-but-not-explicit profile: DM the group's admins to decide. We
    take NO action (no mute/ban) — the Ban button lets them act if they agree."""
    await notify_group(bot, chat_id, (
        f"🕵️ Shubhali profil rasmi (avtomatik chora ko'rilmadi)\n"
        f"👤 {user.full_name} (@{user.username or 'none'})\n"
        f"🆔 {user.id}\n"
        f"💬 {chat_title or chat_id}\n"
        f"📝 {review_reason}\n"
        f"Ko'rib chiqing — kerak bo'lsa Ban bosing."
    ), reply_markup=action_keyboard(chat_id, user.id))


@router.message(F.new_chat_members)
async def on_join(message: Message) -> None:
    if not groups.is_allowed(message.chat.id):
        return  # cost guard: only scan joins in authorized groups

    # Tidy up the "X joined the group" service message (needs delete permission).
    try:
        await message.delete()
    except Exception as e:
        logging.warning(f"Couldn't delete join message: {e}")

    for user in message.new_chat_members:
        if user.is_bot:
            continue
        reason, review = await scan_profile(message.bot, user, message.chat.id)
        if not reason:
            if review:  # revealing-but-not-explicit -> alert admins, no auto-action
                await alert_suspicious(message.bot, message.chat.id, user, review,
                                       message.chat.title)
            continue
        severe = is_severe(reason)
        await block_user(message.bot, message.chat.id, user.id, reason,
                         user_type="bot" if severe else "human",
                         is_permanent=severe, ban=severe)
        tail = ("⛔ Banned — profile flagged (nudity / explicit or malware link)."
                if severe else "⚠️ Muted 24h pending review — Ban or Unmute below.")
        await notify_group(message.bot, message.chat.id, (
            f"🚨 Suspicious profile on join\n"
            f"👤 {user.full_name} (@{user.username or 'none'})\n"
            f"🆔 {user.id}\n"
            f"💬 {message.chat.title or message.chat.id}\n"
            f"📝 {reason}\n"
            f"{tail}"
        ), reply_markup=action_keyboard(message.chat.id, user.id))


@router.message(F.left_chat_member)
async def on_leave(message: Message) -> None:
    if not groups.is_allowed(message.chat.id):
        return
    # Tidy up the "X left the group" / "X was removed" service message.
    try:
        await message.delete()
    except Exception as e:
        logging.warning(f"Couldn't delete leave message: {e}")


@router.chat_join_request()
async def on_join_request(req: ChatJoinRequest) -> None:
    """Guard-mode gate: silently approve clean profiles, decline spam ones.
    No challenge/button — zero friction for real users."""
    if not groups.is_allowed(req.chat.id):
        await req.approve()  # not a protected group — don't gate, just let them in
        return
    reason, review = await scan_profile(req.bot, req.from_user, req.chat.id)
    if not reason:
        # Suggestive-but-not-explicit: let them IN (don't block legit users) but
        # flag for admin review.
        await req.approve()
        if review:
            await alert_suspicious(req.bot, req.chat.id, req.from_user, review, req.chat.title)
        return
    await req.decline()
    u = req.from_user
    await notify_group(req.bot, req.chat.id, (
        f"🚫 Join request auto-declined\n"
        f"👤 {u.full_name} (@{u.username or 'none'})\n"
        f"🆔 {u.id}\n"
        f"💬 {req.chat.title or req.chat.id}\n"
        f"📝 {reason}\n"
        f"(Add them manually if this was a mistake.)"
    ))


def register_profile_handlers(dp) -> None:
    dp.include_router(router)
