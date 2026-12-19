"""Telegram bot for uploading photos and videos to Instagram and YouTube."""

from __future__ import annotations

import asyncio
import html
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from aiohttp import web
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import Config, load_config
from uploaders import InstagramDirectUploader, InstagramUploader, YouTubeUploader

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

TargetPlatform = Literal["instagram", "youtube", "both"]

TELEGRAM_MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024  # 20 MB standard Bot API limit
TEHRAN_TZ = ZoneInfo("Asia/Tehran")


@dataclass
class PendingPost:
    file_path: Path
    media_kind: Literal["photo", "video"]
    caption: str = ""
    youtube_title: str = ""
    target: TargetPlatform = "instagram"
    thumbnail_path: Path | None = None
    publish_at: datetime | None = None
    awaiting_input: Literal["caption", "title", "thumbnail", "schedule", None] = field(default=None)

    @property
    def filename(self) -> str:
        return self.file_path.name


def _is_authorized(update: Update, config: Config) -> bool:
    if not config.allowed_user_ids:
        return True
    user = update.effective_user
    return bool(user and user.id in config.allowed_user_ids)


def _cleanup_file(path: Path | None) -> None:
    if path and path.exists():
        try:
            path.unlink()
        except OSError as exc:
            logger.warning("Failed to delete temp file %s: %s", path, exc)


def _cleanup_post_files(post: PendingPost | None) -> None:
    if not post:
        return
    _cleanup_file(post.file_path)
    _cleanup_file(post.thumbnail_path)


def _format_publish_at(dt: datetime | None) -> str:
    if dt is None:
        return "فوری (هم‌اکنون)"
    return dt.astimezone(TEHRAN_TZ).strftime("%Y-%m-%d %H:%M (تهران)")


def _parse_schedule_input(raw: str) -> datetime:
    text = raw.strip().lower()
    now = datetime.now(TEHRAN_TZ)

    rel_match = re.fullmatch(r"\+?(\d+)\s*([mh])", text)
    if rel_match:
        amount = int(rel_match.group(1))
        unit = rel_match.group(2)
        if amount <= 0:
            raise ValueError("زمان باید بزرگ‌تر از صفر باشد.")
        delta = timedelta(minutes=amount) if unit == "m" else timedelta(hours=amount)
        return now + delta

    if re.fullmatch(r"\d{1,2}:\d{2}", text):
        hour, minute = map(int, text.split(":"))
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate

    for fmt in ("%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M"):
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=TEHRAN_TZ)
            if dt <= now:
                raise ValueError("زمان انتخاب‌شده در گذشته است.")
            return dt
        except ValueError as exc:
            if "گذشته" in str(exc):
                raise

    raise ValueError("فرمت زمان نامعتبر است.")


def _format_target_label(target: TargetPlatform) -> str:
    return {
        "instagram": "اینستاگرام",
        "youtube": "یوتیوب",
        "both": "هر دو (اینستاگرام + یوتیوب)",
    }[target]


def _build_summary_text(post: PendingPost, config: Config) -> str:
    kind_fa = "🖼 عکس" if post.media_kind == "photo" else "🎬 ویدیو"
    caption_preview = post.caption.strip() or "— (تنظیم نشده)"
    if len(caption_preview) > 250:
        caption_preview = caption_preview[:247] + "..."

    lines = [
        "📦 <b>پست آماده تنظیم و انتشار</b>",
        f"• نوع فایل: {kind_fa}",
        f"• مقصد: <b>{html.escape(_format_target_label(post.target))}</b>",
        f"• زمان انتشار: <b>{html.escape(_format_publish_at(post.publish_at))}</b>",
    ]
    if post.media_kind == "video":
        title_preview = post.youtube_title.strip() or "— (از خط اول کپشن ساخته می‌شود)"
        cover_status = "✅ تنظیم شده" if post.thumbnail_path else "— (پیش‌فرض ویدیو)"
        lines.append(f"• عنوان یوتیوب: <code>{html.escape(title_preview)}</code>")
        lines.append(f"• کاور / پوستر: {cover_status}")

    lines.append(f"• کپشن:\n{html.escape(caption_preview)}")

    warnings: list[str] = []
    if post.target in {"instagram", "both"} and not config.instagram_enabled:
        warnings.append("⚠️ تنظیمات اینستاگرام کامل نیست.")
    if post.target in {"youtube", "both"} and not config.youtube_enabled:
        warnings.append("⚠️ تنظیمات یوتیوب کامل نیست.")
    if warnings:
        lines.append("\n" + "\n".join(warnings))

    return "\n".join(lines)


def _build_keyboard(post: PendingPost) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton("✏️ ویرایش کپشن", callback_data="edit_caption")],
    ]
    if post.media_kind == "video":
        rows.append([
            InlineKeyboardButton("📝 عنوان یوتیوب", callback_data="edit_title"),
            InlineKeyboardButton("🖼 پوستر / کاور", callback_data="edit_thumbnail"),
        ])
        rows.append([
            InlineKeyboardButton("📱 فقط اینستاگرام", callback_data="target:instagram"),
            InlineKeyboardButton("▶️ فقط یوتیوب", callback_data="target:youtube"),
            InlineKeyboardButton("🌐 هر دو", callback_data="target:both"),
        ])
    else:
        rows.append([InlineKeyboardButton("📱 مقصد: اینستاگرام (فقط عکس)", callback_data="noop")])

    rows.append([InlineKeyboardButton("⏰ تنظیم زمان انتشار", callback_data="edit_schedule")])
    rows.append([
        InlineKeyboardButton("🚀 انتشار", callback_data="publish"),
        InlineKeyboardButton("❌ لغو", callback_data="cancel"),
    ])
    return InlineKeyboardMarkup(rows)


def _build_schedule_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚡ فوری", callback_data="sched:now"),
            InlineKeyboardButton("⏱ ۱ ساعت دیگر", callback_data="sched:+1h"),
            InlineKeyboardButton("⏱ ۳ ساعت دیگر", callback_data="sched:+3h"),
        ],
        [
            InlineKeyboardButton("✍️ وارد کردن ساعت/تاریخ دستی", callback_data="sched:custom"),
            InlineKeyboardButton("🔙 بازگشت", callback_data="sched:back"),
        ],
    ])


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config: Config = context.bot_data["config"]
    if not _is_authorized(update, config):
        await update.effective_message.reply_text("⛔ شما اجازه استفاده از این ربات را ندارید.")
        return

    ig_status = "✅ متصل" if config.instagram_enabled else "❌ غیرفعال"
    yt_status = "✅ متصل" if config.youtube_enabled else "❌ غیرفعال"
    await update.effective_message.reply_text(
        "سلام! 👋\n"
        "عکس یا ویدیوی خود را بفرستید تا کپشن/عنوان را تنظیم کرده و در اینستاگرام یا یوتیوب منتشر کنم.\n\n"
        f"• وضعیت اینستاگرام: {ig_status}\n"
        f"• وضعیت یوتیوب: {yt_status}\n\n"
        "نکته: حداکثر حجم فایل در Bot API استاندارد تلگرام ۲۰ مگابایت است."
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config: Config = context.bot_data["config"]
    if not _is_authorized(update, config):
        return
    await update.effective_message.reply_text(
        f"Instagram enabled: {config.instagram_enabled}\n"
        f"YouTube enabled: {config.youtube_enabled}\n"
        f"Public URL: {config.public_base_url or '(not set)'}"
    )


async def handle_media(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config: Config = context.bot_data["config"]
    if not _is_authorized(update, config):
        await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
        return

    msg = update.effective_message
    if not msg:
        return

    file_id: str | None = None
    file_size: int | None = None
    media_kind: Literal["photo", "video"] = "photo"
    ext = ".jpg"

    if msg.photo:
        photo = msg.photo[-1]
        file_id = photo.file_id
        file_size = photo.file_size
        media_kind = "photo"
        ext = ".jpg"
    elif msg.video:
        file_id = msg.video.file_id
        file_size = msg.video.file_size
        media_kind = "video"
        ext = ".mp4"
    elif msg.document and msg.document.mime_type:
        mime = msg.document.mime_type
        if mime.startswith("image/"):
            file_id = msg.document.file_id
            file_size = msg.document.file_size
            media_kind = "photo"
            ext = Path(msg.document.file_name or "image.jpg").suffix or ".jpg"
        elif mime.startswith("video/"):
            file_id = msg.document.file_id
            file_size = msg.document.file_size
            media_kind = "video"
            ext = Path(msg.document.file_name or "video.mp4").suffix or ".mp4"

    if not file_id:
        await msg.reply_text("لطفاً یک عکس یا ویدیو ارسال کنید.")
        return

    if file_size and file_size > TELEGRAM_MAX_DOWNLOAD_BYTES:
        await msg.reply_text(
            "⚠️ حجم فایل بیشتر از ۲۰ مگابایت است. ربات تلگرام در حالت استاندارد فقط فایل‌های تا ۲۰ مگابایت را می‌تواند دانلود کند."
        )
        return

    # If waiting for a video cover/thumbnail photo, attach it to the current post
    prev: PendingPost | None = context.user_data.get("pending")
    if prev and prev.awaiting_input == "thumbnail":
        if media_kind != "photo":
            await msg.reply_text("لطفاً برای پوستر/کاور یک <b>عکس</b> ارسال کنید.", parse_mode="HTML")
            return
        status_msg = await msg.reply_text("⏳ در حال دریافت پوستر...")
        try:
            tg_file = await context.bot.get_file(file_id)
        except BadRequest as exc:
            await status_msg.edit_text(f"❌ خطا در دریافت پوستر: {exc}")
            return
        _cleanup_file(prev.thumbnail_path)
        thumb_path = config.media_dir / f"thumb_{uuid.uuid4().hex}{ext}"
        await tg_file.download_to_drive(custom_path=thumb_path)
        prev.thumbnail_path = thumb_path
        prev.awaiting_input = None
        await status_msg.edit_text(
            _build_summary_text(prev, config),
            reply_markup=_build_keyboard(prev),
            parse_mode="HTML",
        )
        return

    status_msg = await msg.reply_text("⏳ در حال دریافت فایل از تلگرام...")

    try:
        tg_file = await context.bot.get_file(file_id)
    except BadRequest as exc:
        await status_msg.edit_text(f"❌ خطا در دریافت فایل از تلگرام: {exc}")
        return

    # Clean up any previous unsubmitted post
    _cleanup_post_files(prev)

    dest_path = config.media_dir / f"{uuid.uuid4().hex}{ext}"
    await tg_file.download_to_drive(custom_path=dest_path)

    initial_caption = (msg.caption or "").strip()
    initial_title = initial_caption.splitlines()[0][:100] if initial_caption else ""
    default_target: TargetPlatform = "instagram" if media_kind == "photo" else "both"

    post = PendingPost(
        file_path=dest_path,
        media_kind=media_kind,
        caption=initial_caption,
        youtube_title=initial_title,
        target=default_target,
    )
    context.user_data["pending"] = post

    await status_msg.edit_text(
        _build_summary_text(post, config),
        reply_markup=_build_keyboard(post),
        parse_mode="HTML",
    )


async def handle_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config: Config = context.bot_data["config"]
    if not _is_authorized(update, config):
        return

    post: PendingPost | None = context.user_data.get("pending")
    if not post or not post.awaiting_input:
        return

    text = (update.effective_message.text or "").strip()
    if post.awaiting_input == "caption":
        post.caption = text
        if not post.youtube_title and text:
            post.youtube_title = text.splitlines()[0][:100]
    elif post.awaiting_input == "title":
        post.youtube_title = text[:100]
    elif post.awaiting_input == "schedule":
        try:
            post.publish_at = _parse_schedule_input(text)
        except ValueError as exc:
            await update.effective_message.reply_text(
                f"⚠️ {html.escape(str(exc))}\n\n"
                "نمونه فرمت‌های مجاز (به وقت تهران):\n"
                "• <code>+30m</code> (۳۰ دقیقه دیگر)\n"
                "• <code>+2h</code> (۲ ساعت دیگر)\n"
                "• <code>21:30</code> (امروز یا فردا ساعت ۲۱:۳۰)\n"
                "• <code>2026-12-19 21:30</code>",
                parse_mode="HTML",
            )
            return

    post.awaiting_input = None
    await update.effective_message.reply_text(
        _build_summary_text(post, config),
        reply_markup=_build_keyboard(post),
        parse_mode="HTML",
    )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config: Config = context.bot_data["config"]
    query = update.callback_query
    if not query:
        return
    await query.answer()

    if not _is_authorized(update, config):
        await query.edit_message_text("⛔ دسترسی غیرمجاز.")
        return

    post: PendingPost | None = context.user_data.get("pending")
    if not post:
        await query.edit_message_text("پست فعالی وجود ندارد. یک عکس یا ویدیو ارسال کنید.")
        return

    data = query.data or ""
    if data == "noop":
        return

    if data == "cancel":
        _cleanup_post_files(post)
        context.user_data.pop("pending", None)
        await query.edit_message_text("❌ عملیات لغو شد و فایل موقت حذف گردید.")
        return

    if data == "edit_caption":
        post.awaiting_input = "caption"
        await query.edit_message_text("✏️ لطفاً متن جدید <b>کپشن</b> را ارسال کنید:", parse_mode="HTML")
        return

    if data == "edit_title":
        post.awaiting_input = "title"
        await query.edit_message_text("📝 لطفاً <b>عنوان ویدیو برای یوتیوب</b> (حداکثر ۱۰۰ کاراکتر) را ارسال کنید:", parse_mode="HTML")
        return

    if data == "edit_thumbnail":
        post.awaiting_input = "thumbnail"
        await query.edit_message_text(
            "🖼 لطفاً عکس <b>پوستر / کاور ویدیو</b> را ارسال کنید:",
            parse_mode="HTML",
        )
        return

    if data == "edit_schedule":
        post.awaiting_input = None
        await query.edit_message_text(
            "⏰ <b>زمان انتشار</b> را انتخاب کنید (ساعت به وقت تهران):",
            reply_markup=_build_schedule_keyboard(),
            parse_mode="HTML",
        )
        return

    if data.startswith("sched:"):
        choice = data.split(":", 1)[1]
        if choice == "now":
            post.publish_at = None
        elif choice == "+1h":
            post.publish_at = datetime.now(TEHRAN_TZ) + timedelta(hours=1)
        elif choice == "+3h":
            post.publish_at = datetime.now(TEHRAN_TZ) + timedelta(hours=3)
        elif choice == "custom":
            post.awaiting_input = "schedule"
            await query.edit_message_text(
                "⏰ لطفاً زمان انتشار را به یکی از این فرمت‌ها بفرستید (وقت تهران):\n"
                "• <code>+30m</code> (۳۰ دقیقه دیگر)\n"
                "• <code>+2h</code> (۲ ساعت دیگر)\n"
                "• <code>21:30</code> (ساعت ۲۱:۳۰)\n"
                "• <code>2026-12-19 21:30</code>",
                parse_mode="HTML",
            )
            return
        await query.edit_message_text(
            _build_summary_text(post, config),
            reply_markup=_build_keyboard(post),
            parse_mode="HTML",
        )
        return

    if data.startswith("target:"):
        chosen = data.split(":", 1)[1]
        if chosen in {"instagram", "youtube", "both"}:
            post.target = chosen  # type: ignore[assignment]
        await query.edit_message_text(
            _build_summary_text(post, config),
            reply_markup=_build_keyboard(post),
            parse_mode="HTML",
        )
        return

    if data == "publish":
        await _publish_post(query, context, post, config)


async def _execute_upload(
    bot_data: dict,
    post: PendingPost,
    config: Config,
) -> list[str]:
    do_ig = post.target in {"instagram", "both"}
    do_yt = post.target in {"youtube", "both"} and post.media_kind == "video"
    results: list[str] = []

    try:
        if do_ig:
            try:
                if config.instagram_mode == "graph":
                    ig: InstagramUploader = bot_data["ig_uploader"]
                    media_url = f"{config.public_base_url}/media/{post.filename}"
                    if post.media_kind == "photo":
                        res = await ig.upload_photo(media_url, post.caption)
                    else:
                        cover_url = (
                            f"{config.public_base_url}/media/{post.thumbnail_path.name}"
                            if post.thumbnail_path
                            else None
                        )
                        res = await ig.upload_reel(media_url, post.caption, cover_url=cover_url)
                else:
                    ig_direct: InstagramDirectUploader = bot_data["ig_direct_uploader"]
                    if post.media_kind == "photo":
                        res = await ig_direct.upload_photo(post.file_path, post.caption)
                    else:
                        res = await ig_direct.upload_reel(
                            post.file_path,
                            post.caption,
                            thumbnail_path=post.thumbnail_path,
                        )
                results.append(f"✅ اینستاگرام ({html.escape(res.media_type)}): <code>ID={html.escape(res.media_id)}</code>")
            except Exception as exc:
                logger.exception("Instagram upload failed")
                results.append(f"❌ خطا در اینستاگرام: <code>{html.escape(str(exc))}</code>")

        if do_yt:
            try:
                yt: YouTubeUploader = bot_data["yt_uploader"]
                title = post.youtube_title or (post.caption.splitlines()[0][:100] if post.caption else "New Video")
                res = await yt.upload_video(
                    post.file_path,
                    title=title,
                    description=post.caption,
                    thumbnail_path=post.thumbnail_path,
                )
                results.append(f"✅ یوتیوب: {html.escape(res.url)}")
                if res.thumbnail_warning:
                    results.append(f"⚠️ {html.escape(res.thumbnail_warning)}")
            except Exception as exc:
                logger.exception("YouTube upload failed")
                results.append(f"❌ خطا در یوتیوب: <code>{html.escape(str(exc))}</code>")
    finally:
        _cleanup_post_files(post)

    return results


async def _run_scheduled_publish(
    bot,
    bot_data: dict,
    chat_id: int,
    post: PendingPost,
    config: Config,
) -> None:
    assert post.publish_at is not None
    delay = (post.publish_at - datetime.now(TEHRAN_TZ)).total_seconds()
    if delay > 0:
        await asyncio.sleep(delay)

    await bot.send_message(chat_id=chat_id, text="⏰ زمان انتشار فرا رسید! در حال آپلود پست زمان‌بندی‌شده...")
    results = await _execute_upload(bot_data, post, config)
    await bot.send_message(chat_id=chat_id, text="\n".join(results), parse_mode="HTML")


async def _publish_post(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    post: PendingPost,
    config: Config,
) -> None:
    do_ig = post.target in {"instagram", "both"}
    do_yt = post.target in {"youtube", "both"} and post.media_kind == "video"

    if do_ig and not config.instagram_enabled:
        await query.edit_message_text("⚠️ تنظیمات اینستاگرام کامل نیست.")
        return
    if do_yt and not config.youtube_enabled:
        await query.edit_message_text("⚠️ تنظیمات یوتیوب کامل نیست.")
        return

    now = datetime.now(TEHRAN_TZ)
    if post.publish_at and post.publish_at > now:
        scheduled_post = post
        context.user_data.pop("pending", None)
        chat_id = query.message.chat_id
        asyncio.create_task(
            _run_scheduled_publish(
                context.bot,
                context.bot_data,
                chat_id,
                scheduled_post,
                config,
            )
        )
        await query.edit_message_text(
            f"⏰ پست با موفقیت برای <b>{html.escape(_format_publish_at(scheduled_post.publish_at))}</b> زمان‌بندی شد.\n"
            "در زمان مقرر آپلود می‌شود و نتیجه همین‌جا برایتان ارسال خواهد شد.",
            parse_mode="HTML",
        )
        return

    await query.edit_message_text("🚀 در حال آپلود و انتشار... لطفاً صبر کنید.")
    context.user_data.pop("pending", None)
    results = await _execute_upload(context.bot_data, post, config)
    await query.edit_message_text("\n".join(results), parse_mode="HTML")


def _create_web_app(config: Config) -> web.Application:
    app = web.Application()

    async def health(_: web.Request) -> web.Response:
        return web.Response(text="ok")

    async def serve_media(request: web.Request) -> web.StreamResponse:
        filename = request.match_info["filename"]
        if "/" in filename or "\\" in filename or ".." in filename:
            raise web.HTTPForbidden()
        file_path = config.media_dir / filename
        if not file_path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path=file_path)

    app.router.add_get("/health", health)
    app.router.add_get("/media/{filename}", serve_media)
    return app


async def cmd_ig_session(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config: Config = context.bot_data["config"]
    if not _is_authorized(update, config):
        return
    ig_direct: InstagramDirectUploader | None = context.bot_data.get("ig_direct_uploader")
    if not ig_direct:
        await update.effective_message.reply_text("حالت لاگین مستقیم اینستاگرام فعال نیست.")
        return
    session_data = ig_direct.read_saved_session_json()
    if not session_data:
        await update.effective_message.reply_text(
            "هنوز سشنی ذخیره نشده است؛ ابتدا یک پست آزمایشی ارسال کنید تا لاگین و ذخیره شود."
        )
        return
    await update.effective_message.reply_document(
        document=session_data.encode("utf-8"),
        filename="ig_session.json",
        caption="محتوای این فایل را می‌توانید در Railway به‌عنوان متغیر IG_SESSION_JSON ذخیره کنید تا با ریستارت سرور هم سشن حفظ شود.",
    )


async def cmd_set_ig_sessionid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config: Config = context.bot_data["config"]
    if not _is_authorized(update, config):
        return
    ig_direct: InstagramDirectUploader | None = context.bot_data.get("ig_direct_uploader")
    if not ig_direct:
        await update.effective_message.reply_text("حالت لاگین مستقیم اینستاگرام فعال نیست.")
        return
    if not context.args:
        await update.effective_message.reply_text(
            "فرمت دستور:\n<code>/set_ig_sessionid YOUR_SESSIONID</code>",
            parse_mode="HTML",
        )
        return
    session_id = context.args[0].strip()
    msg = await update.effective_message.reply_text("⏳ در حال اتصال با sessionid...")
    try:
        await ig_direct.set_session_id(session_id)
        await msg.edit_text("✅ سشن اینستاگرام با موفقیت ثبت و ذخیره شد!")
    except Exception as exc:
        await msg.edit_text(f"❌ خطا در ثبت sessionid: <code>{html.escape(str(exc))}</code>", parse_mode="HTML")


async def main() -> None:
    config = load_config()

    tg_app = Application.builder().token(config.telegram_bot_token).build()
    tg_app.bot_data["config"] = config

    if config.instagram_mode == "graph":
        tg_app.bot_data["ig_uploader"] = InstagramUploader(
            access_token=config.ig_access_token,
            ig_user_id=config.ig_user_id,
            api_version=config.ig_graph_api_version,
        )
    elif config.instagram_mode == "direct":
        tg_app.bot_data["ig_direct_uploader"] = InstagramDirectUploader(
            username=config.ig_username,
            password=config.ig_password,
            session_path=config.ig_session_path,
            session_json=config.ig_session_json,
            session_id=config.ig_session_id,
        )
    if config.youtube_enabled:
        tg_app.bot_data["yt_uploader"] = YouTubeUploader(
            client_id=config.youtube_client_id,
            client_secret=config.youtube_client_secret,
            refresh_token=config.youtube_refresh_token,
            default_privacy=config.youtube_default_privacy,
        )

    tg_app.add_handler(CommandHandler("start", cmd_start))
    tg_app.add_handler(CommandHandler("status", cmd_status))
    tg_app.add_handler(CommandHandler("ig_session", cmd_ig_session))
    tg_app.add_handler(CommandHandler("set_ig_sessionid", cmd_set_ig_sessionid))
    tg_app.add_handler(MessageHandler(filters.PHOTO | filters.VIDEO | filters.Document.ALL, handle_media))
    tg_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_input))
    tg_app.add_handler(CallbackQueryHandler(handle_callback))

    web_app = _create_web_app(config)
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=config.port)
    await site.start()
    logger.info("Media/Health HTTP server listening on port %d", config.port)

    await tg_app.initialize()
    await tg_app.start()
    await tg_app.updater.start_polling(drop_pending_updates=True)
    logger.info("Telegram bot started.")

    try:
        await asyncio.Event().wait()
    finally:
        await tg_app.updater.stop()
        await tg_app.stop()
        await tg_app.shutdown()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
