import re
import os
import asyncio
import tempfile
import logging
import json
import aiohttp
import unicodedata
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ChatAction
from telegram.error import RetryAfter, TimedOut, NetworkError, BadRequest
from telegram.ext import ContextTypes, Application, MessageHandler, filters, CommandHandler, CallbackQueryHandler
import AI
import db
import core
import model_router
import panel_popups

HELP_TEXT = (
    "Clai TALOS - Personal AI Assistant\n\n"
    "Tools I can use:\n"
    "- Web search & URL scraping\n"
    "- Terminal command execution\n"
    "- File read/write operations\n"
    "- Email (via Google Apps Script)\n"
    "- Google Sheets & Docs\n"
    "- Presentations\n"
    "- Voice messages\n"
    "- Image analysis\n"
    "- Scheduled tasks (cron)\n"
    "- Memory (I remember things about you)\n"
    "- Browser automation\n"
    "- Smart home (Home Assistant)\n"
    "- Subagent spawning for complex tasks\n\n"
    "Commands:\n"
    "/start - Start or restart\n"
    "/stop - Stop the job I'm currently running\n"
    "/model - Change AI model\n"
    "/speed - Set response speed (quick|fast|normal)\n"
    "/reasoning - Toggle deep reasoning (on|off)\n"
    "/fast - Use Cerebras for next message\n"
    "/voice - Toggle voice mode (respond with voice)\n"
    "/clear - Clear chat history\n"
    "/coop on - Enable co-op mode (shared servers)\n"
    "/coop off - Disable co-op mode\n"
    "/help - Show this message\n"
    "Dashboard: http://localhost:8080"
)

logger = logging.getLogger("talos.handlers")

_whisper_model = None
_chat_send_locks: dict[int, asyncio.Lock] = {}
_user_process_locks: dict[int, asyncio.Lock] = {}
_active_run_tasks: dict[int, asyncio.Task] = {}

_STREAM_MIN_CHARS = max(60, int(os.getenv("TALOS_STREAM_MIN_CHARS", "120")))
_STREAM_MAX_EDITS = max(4, int(os.getenv("TALOS_STREAM_MAX_EDITS", "18")))
_STREAM_EDIT_DELAY_S = max(0.08, float(os.getenv("TALOS_STREAM_EDIT_DELAY_S", "0.16")))

_LOW_VALUE_PROGRESS_RE = re.compile(
    r"^(?:ok(?:ay)?|got it|on it|working on it|one sec|one second|sure|understood)[.!]?$",
    re.IGNORECASE,
)
_LEADING_ACK_RE = re.compile(
    r"^(?:ok(?:ay)?|got it|on it|sure|understood|sounds good)[.!]?\s+",
    re.IGNORECASE,
)

_ONBOARDING_STEP_KEY = "onboarding_step"
_ONBOARDING_NAME_KEY = "onboarding_name"


def _strip_markdown(text: str) -> str:
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = re.sub(r'\*(.+?)\*', r'\1', text)
    text = re.sub(r'__(.+?)__', r'\1', text)
    text = re.sub(r'_(.+?)_', r'\1', text)
    text = re.sub(r'`(.+?)`', r'\1', text)
    text = re.sub(r'```.+?```', lambda m: m.group(0).strip('`'), text, flags=re.DOTALL)
    text = re.sub(r'^#{1,6}\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[-*+]\s+', '- ', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*\d+\.\s+', '', text, flags=re.MULTILINE)
    return text.strip()


def _get_chat_lock(chat_id: int) -> asyncio.Lock:
    lock = _chat_send_locks.get(chat_id)
    if lock is None:
        lock = asyncio.Lock()
        _chat_send_locks[chat_id] = lock
    return lock


def _get_user_process_lock(user_id: int) -> asyncio.Lock:
    lock = _user_process_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _user_process_locks[user_id] = lock
    return lock


def _sanitize_outgoing(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(
        r"<toolcall\b[^>]*>.*?(?:</toolcall>|$)",
        "",
        normalized,
        flags=re.IGNORECASE | re.DOTALL,
    )
    normalized = re.sub(
        r"<argkey\b[^>]*>\s*[^<]*\s*</argkey>\s*<argvalue\b[^>]*>.*?</argvalue>",
        "",
        normalized,
        flags=re.IGNORECASE | re.DOTALL,
    )
    normalized = re.sub(
        r"<argvalue\b[^>]*>.*?</argvalue>",
        "",
        normalized,
        flags=re.IGNORECASE | re.DOTALL,
    )
    normalized = re.sub(r"</?(?:argkey|argvalue|toolcall)\b[^>]*>", "", normalized, flags=re.IGNORECASE)
    cleaned = []
    for ch in normalized:
        if ch in ("\n", "\t"):
            cleaned.append(ch)
            continue
        if ch.isprintable():
            cleaned.append(ch)
    out = "".join(cleaned)
    out = re.sub(r"\n{3,}", "\n\n", out)
    out = out.strip()
    out = _LEADING_ACK_RE.sub("", out).strip()
    if _LOW_VALUE_PROGRESS_RE.match(out):
        return ""
    return out


def _make_send_func(chat):
    async def send_func(
        msg: str = "",
        voice: bool = False,
        photo_path: str | None = None,
        caption: str = "",
        stream: bool = False,
    ) -> None:
        cleaned = _strip_markdown(msg or "")
        cleaned_caption = _strip_markdown(caption or "")
        lock = _get_chat_lock(chat.id)
        try:
            async with lock:
                if photo_path:
                    resolved_path = os.path.expanduser(str(photo_path).strip())
                    if not os.path.isabs(resolved_path):
                        resolved_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), resolved_path)

                    if not os.path.isfile(resolved_path):
                        await _safe_send(chat, f"Could not send image. File not found: {resolved_path}", locked=True)
                        return

                    with open(resolved_path, 'rb') as photo_file:
                        photo_caption = cleaned_caption or cleaned or None
                        await _send_photo_with_retry(chat, photo_file, caption=photo_caption)
                    return

                if voice:
                    import voice as v
                    audio_path = v.text_to_speech(msg)
                    if audio_path:
                        with open(audio_path, 'rb') as audio_file:
                            await _send_voice_with_retry(chat, audio_file)
                        v.cleanup_audio_file(audio_path)
                        return

                if cleaned:
                    sent = False
                    if stream:
                        sent = await _stream_send(chat, cleaned, locked=True)
                    else:
                        sent = await _safe_send(chat, cleaned, locked=True)

                    # Avoid silent final replies when sanitization strips everything.
                    if stream and not sent:
                        await _send_message_with_retry(
                            chat,
                            "I could not produce a clear final response for that request. Please try again.",
                        )
        except Exception:
            logger.exception("Failed to send message to Telegram")
    return send_func


async def _fetch_models() -> list[str]:
    try:
        return AI.list_models()
    except Exception:
        return list(model_router.get_all_model_aliases().values())


def _model_keyboard(current: str, models: list[str]) -> InlineKeyboardMarkup:
    buttons = []
    for model_id in models:
        label = f"{'✓ ' if model_id == current else ''}{model_id}"
        buttons.append([InlineKeyboardButton(label, callback_data=f"model:{model_id}")])
    return InlineKeyboardMarkup(buttons)


def _performance_keyboard(speed_mode: str, reasoning_enabled: bool) -> InlineKeyboardMarkup:
    mode = str(speed_mode or "normal").lower()
    buttons = [
        [
            InlineKeyboardButton(f"{'✓ ' if mode == 'quick' else ''}Quick", callback_data="speed:quick"),
            InlineKeyboardButton(f"{'✓ ' if mode == 'fast' else ''}Fast", callback_data="speed:fast"),
            InlineKeyboardButton(f"{'✓ ' if mode == 'normal' else ''}Normal", callback_data="speed:normal"),
        ],
        [
            InlineKeyboardButton(f"{'✓ ' if reasoning_enabled else ''}Reasoning On", callback_data="reasoning:on"),
            InlineKeyboardButton(f"{'✓ ' if not reasoning_enabled else ''}Reasoning Off", callback_data="reasoning:off"),
        ],
    ]
    return InlineKeyboardMarkup(buttons)


def _performance_status_text(speed_mode: str, reasoning_enabled: bool) -> str:
    mode = str(speed_mode or "normal").capitalize()
    reasoning = "On" if reasoning_enabled else "Off"
    return (
        f"Speed mode: **{mode}**\n"
        f"Reasoning: **{reasoning}**\n\n"
        "Use /speed quick|fast|normal or /reasoning on|off"
    )


def _parse_reasoning_value(value: str, current: bool) -> bool | None:
    lowered = str(value or "").strip().lower()
    if lowered in {"on", "true", "1", "yes", "y"}:
        return True
    if lowered in {"off", "false", "0", "no", "n"}:
        return False
    if lowered == "toggle":
        return not current
    return None


async def _ensure_onboarding(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
    user = update.effective_user
    if not user:
        return True

    uid = user.id
    if db.has_user_profile(uid):
        context.user_data.pop(_ONBOARDING_STEP_KEY, None)
        context.user_data.pop(_ONBOARDING_NAME_KEY, None)
        return False

    step = context.user_data.get(_ONBOARDING_STEP_KEY)

    if step is None:
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Welcome to Clai TALOS. Before we start, what's your name?")
        return True

    if step == "name":
        name = text.strip()
        if len(name) < 2:
            await update.message.reply_text("Please enter a valid name (at least 2 characters).")
            return True
        if len(name) > 60:
            await update.message.reply_text("Name is too long. Keep it under 60 characters.")
            return True

        context.user_data[_ONBOARDING_NAME_KEY] = name
        context.user_data[_ONBOARDING_STEP_KEY] = "about"
        await update.message.reply_text("Nice to meet you. Tell me a bit about you (role, goals, or what you want help with).")
        return True

    if step == "about":
        about = text.strip()
        if len(about) < 5:
            await update.message.reply_text("Please share a bit more detail (at least 5 characters).")
            return True

        name = context.user_data.get(_ONBOARDING_NAME_KEY) or user.full_name or "User"
        db.upsert_user_profile(uid, name, about[:500])
        context.user_data.pop(_ONBOARDING_STEP_KEY, None)
        context.user_data.pop(_ONBOARDING_NAME_KEY, None)
        await update.message.reply_text(f"Profile saved, {name}. You're all set. Ask me anything.")
        return True

    context.user_data[_ONBOARDING_STEP_KEY] = "name"
    await update.message.reply_text("Let's reset onboarding. What's your name?")
    return True


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    if db.has_user_profile(uid):
        profile = db.get_user_profile(uid) or {}
        name = profile.get("name") or update.effective_user.full_name or "there"
        await update.message.reply_text(f"Welcome back, {name}. Ask me anything.")
        return

    context.user_data[_ONBOARDING_STEP_KEY] = "name"
    context.user_data.pop(_ONBOARDING_NAME_KEY, None)
    await update.message.reply_text("Welcome to Clai TALOS. What's your name?")


async def cmd_model(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return
    current = db.get_model(uid)
    models = await _fetch_models()
    await update.message.reply_text(
        f"Current model: **{current}**\nSelect a model:",
        reply_markup=_model_keyboard(current, models),
        parse_mode="Markdown",
    )


async def cmd_speed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return

    current_mode = db.get_speed_mode(uid)
    current_reasoning = db.get_reasoning_enabled(uid)

    if context.args:
        requested = str(context.args[0]).strip().lower()
        if requested not in {"quick", "fast", "normal"}:
            await update.message.reply_text(
                "Usage: /speed quick|fast|normal\n"
                + _performance_status_text(current_mode, current_reasoning),
                parse_mode="Markdown",
            )
            return

        new_mode = db.set_speed_mode(uid, requested)
        current_reasoning = db.get_reasoning_enabled(uid)
        await update.message.reply_text(
            _performance_status_text(new_mode, current_reasoning),
            reply_markup=_performance_keyboard(new_mode, current_reasoning),
            parse_mode="Markdown",
        )
        return

    await update.message.reply_text(
        _performance_status_text(current_mode, current_reasoning),
        reply_markup=_performance_keyboard(current_mode, current_reasoning),
        parse_mode="Markdown",
    )


async def cmd_reasoning(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return

    current_mode = db.get_speed_mode(uid)
    current_reasoning = db.get_reasoning_enabled(uid)

    if context.args:
        parsed = _parse_reasoning_value(str(context.args[0]), current_reasoning)
        if parsed is None:
            await update.message.reply_text(
                "Usage: /reasoning on|off|toggle\n"
                + _performance_status_text(current_mode, current_reasoning),
                parse_mode="Markdown",
            )
            return

        current_reasoning = db.set_reasoning_enabled(uid, parsed)

    await update.message.reply_text(
        _performance_status_text(current_mode, current_reasoning),
        reply_markup=_performance_keyboard(current_mode, current_reasoning),
        parse_mode="Markdown",
    )


async def callback_model(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        await update.callback_query.answer("Complete onboarding first.", show_alert=True)
        return
    query = update.callback_query
    await query.answer()
    if not query.data or not query.data.startswith("model:"):
        return
    model_id = query.data.split(":", 1)[1]
    models = await _fetch_models()
    if model_id not in models:
        await query.edit_message_text("Unknown model.")
        return
    db.set_model(update.effective_user.id, model_id)
    await query.edit_message_text(
        f"Model set to **{model_id}**",
        reply_markup=_model_keyboard(model_id, models),
        parse_mode="Markdown",
    )


async def callback_speed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    query = update.callback_query
    await query.answer()

    if not db.has_user_profile(uid):
        await query.edit_message_text("Complete onboarding first.")
        return

    mode = "normal"
    if query.data and ":" in query.data:
        mode = query.data.split(":", 1)[1].strip().lower()
    if mode not in {"quick", "fast", "normal"}:
        mode = db.get_speed_mode(uid)

    mode = db.set_speed_mode(uid, mode)
    reasoning_enabled = db.get_reasoning_enabled(uid)
    await query.edit_message_text(
        _performance_status_text(mode, reasoning_enabled),
        reply_markup=_performance_keyboard(mode, reasoning_enabled),
        parse_mode="Markdown",
    )


async def callback_reasoning(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    query = update.callback_query
    await query.answer()

    if not db.has_user_profile(uid):
        await query.edit_message_text("Complete onboarding first.")
        return

    current_mode = db.get_speed_mode(uid)
    current_reasoning = db.get_reasoning_enabled(uid)

    requested = "toggle"
    if query.data and ":" in query.data:
        requested = query.data.split(":", 1)[1].strip().lower()
    parsed = _parse_reasoning_value(requested, current_reasoning)
    if parsed is None:
        parsed = current_reasoning

    new_reasoning = db.set_reasoning_enabled(uid, parsed)
    await query.edit_message_text(
        _performance_status_text(current_mode, new_reasoning),
        reply_markup=_performance_keyboard(current_mode, new_reasoning),
        parse_mode="Markdown",
    )


async def cmd_fast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return
    fast_model = os.getenv("FAST_MODEL", "").strip()
    if not fast_model:
        await update.message.reply_text("Fast model not configured. Set FAST_MODEL in Settings.")
        return
    provider, _ = model_router.resolve_model(fast_model)
    if not model_router._provider_enabled(provider):
        cfg = model_router._PROVIDERS.get(provider, {})
        env_key = cfg.get("env_key", "API_KEY")
        await update.message.reply_text(
            f"Fast model \"{fast_model}\" requires provider \"{provider}\", but {env_key} is not set. Add your API key in Settings to use /fast."
        )
        return
    context.user_data["_fast_next"] = fast_model
    await update.message.reply_text(f"Next message will use {fast_model}.")


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT)


async def cmd_raid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Toggle raid mode: lifts subagent limits for swarm orchestration."""
    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return

    enabled = db.set_raid_mode(uid, not db.get_raid_mode(uid))
    if enabled:
        await update.message.reply_text(
            "RAID MODE ON. Subagent limits lifted — I'll build a specialized swarm "
            "(up to 100 background agents) for large tasks. "
            "Warning: token heavy. Toggle again with /raid."
        )
    else:
        await update.message.reply_text("RAID MODE OFF. Back to normal limits.")


async def cmd_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Toggle voice mode on/off."""
    current = context.user_data.get("voice_mode", False)
    context.user_data["voice_mode"] = not current
    new_state = not current
    status = "ON" if new_state else "OFF"
    message = f"Voice mode {status}. "
    if new_state:
        message += "I'll respond with voice messages."
    else:
        message += "I'll respond with text messages."
    await update.message.reply_text(message)


async def cmd_coop_off(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Disable co-op mode gracefully."""
    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return

    # Disable co-op mode globally
    global _coop_enabled
    _coop_enabled = False
    _coop_peers = {}  # clear peers on disable

    logger.info("Co-op mode disabled by user %s", uid)
    await update.message.reply_text("Co-op mode disabled. Servers no longer collaborate.")


async def cmd_coop_on(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Enable co-op mode with shared secret validation."""
    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return

    # Get provided shared secret from command args
    provided_secret = str(context.args[0]).strip() if context.args else ""

    expected_secret = os.getenv("COOP_SHARED_SECRET", "").strip()

    if not expected_secret:
        await update.message.reply_text(
            "Co-op not configured: COOP_SHARED_SECRET not set on this server. "
            "Ask the administrator to set COOP_SHARED_SECRET."
        )
        return

    if not provided_secret:
        await update.message.reply_text(
            "Usage: /coop on <shared_secret>\n"
            "You need to provide the shared secret to enable co-op mode."
        )
        return

    if provided_secret != expected_secret:
        await update.message.reply_text("Invalid shared secret. Co-op mode not enabled.")
        return

    # Enable co-op mode globally
    global _coop_enabled
    _coop_enabled = True
    _coop_peers = {}  # reset peers on enable

    await update.message.reply_text(
        "Co-op mode enabled. Shared servers can now collaborate on tasks. "
        "Heartbeats will be sent every minute."
    )


async def cmd_checkupdate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Check for OTA updates."""
    import ota_update

    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        await update.message.reply_text("Please complete onboarding first with /start.")
        return

    admin_id = os.getenv("OTA_ADMIN_TELEGRAM_ID", "")
    if admin_id and str(uid) != admin_id:
        await update.message.reply_text("⚠️ You are not authorized to perform OTA operations.")
        return

    await update.message.reply_text("Checking for updates...")

    try:
        result = await asyncio.to_thread(ota_update.check_for_updates)
    except Exception as exc:
        logger.exception("OTA check_for_updates failed")
        await update.message.reply_text(f"❌ Check failed: {exc}")
        return

    if not result.get("ok"):
        await update.message.reply_text(f"❌ Check failed: {result.get('error', 'Unknown error')}")
        return

    if not result.get("enabled", True):
        await update.message.reply_text("⚠️ OTA updates are disabled.")
        return

    if result.get("update_available"):
        commits = result.get("commits_behind", 0)
        latest = result.get("latest_version", "unknown")
        await update.message.reply_text(
            f"✅ Update available!\n\n"
            f"Current: {result.get('current_version', 'unknown')}\n"
            f"Latest: {latest}\n"
            f"Commits behind: {commits}\n\n"
            f"Use /update to apply."
        )
    else:
        await update.message.reply_text(
            f"✅ You're up to date!\n"
            f"Current version: {result.get('current_version', 'unknown')}"
        )


async def cmd_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Apply OTA update."""
    import ota_update

    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        await update.message.reply_text("Please complete onboarding first with /start.")
        return

    admin_id = os.getenv("OTA_ADMIN_TELEGRAM_ID", "")
    if admin_id and str(uid) != admin_id:
        await update.message.reply_text("⚠️ You are not authorized to perform OTA operations.")
        return

    await update.message.reply_text("Applying update...")

    try:
        result = await asyncio.to_thread(ota_update.apply_update)
    except Exception as exc:
        logger.exception("OTA apply_update failed")
        await update.message.reply_text(f"❌ Update failed: {exc}")
        return

    if not result.get("update_available", True):
        await update.message.reply_text("✅ Already up to date. No update to apply.")
        return

    if not result.get("ok"):
        error = result.get("error", "Unknown error")
        await update.message.reply_text(f"❌ Update failed: {error}")
        if result.get("restart_required"):
            await update.message.reply_text("⚠️ Please restart manually with: clai restart")
        return

    if result.get("restarting_now"):
        await update.message.reply_text(
            f"✅ Update applied!\n"
            f"Rollback tag: {result.get('rollback_tag', 'created')}\n"
            f"Restarting now... Bot will be back in ~15 seconds."
        )
    else:
        await update.message.reply_text("✅ Update ready. Please restart manually.")


async def cmd_rollback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Rollback to previous version."""
    import ota_update

    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        await update.message.reply_text("Please complete onboarding first with /start.")
        return

    admin_id = os.getenv("OTA_ADMIN_TELEGRAM_ID", "")
    if admin_id and str(uid) != admin_id:
        await update.message.reply_text("⚠️ You are not authorized to perform OTA operations.")
        return

    await update.message.reply_text("Rolling back to previous version...")

    try:
        result = await asyncio.to_thread(ota_update.rollback_update)
    except Exception as exc:
        logger.exception("OTA rollback_update failed")
        await update.message.reply_text(f"❌ Rollback failed: {exc}")
        return

    if not result.get("ok"):
        await update.message.reply_text(f"❌ Rollback failed: {result.get('error', 'Unknown error')}")
        return

    if result.get("restarting_now"):
        await update.message.reply_text(
            f"✅ Rollback successful!\n"
            f"Restarting now... Bot will be back in ~15 seconds."
        )
    else:
        await update.message.reply_text("✅ Rollback ready. Please restart manually.")


async def cmd_clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return
    removed = db.clear_history(uid)
    await update.message.reply_text(f"Chat history cleared ({removed} messages removed).")


async def _send_message_with_retry(chat, chunk: str, max_attempts: int = 5) -> None:
    backoff = 0.5
    for attempt in range(max_attempts):
        try:
            return await chat.send_message(chunk)
        except RetryAfter as e:
            wait_seconds = float(getattr(e, "retry_after", 1)) + 0.25
            await asyncio.sleep(min(wait_seconds, 15))
        except (TimedOut, NetworkError):
            if attempt >= max_attempts - 1:
                raise
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 6)


def _build_stream_frames(text: str) -> list[str]:
    total = len(text)
    if total <= _STREAM_MIN_CHARS:
        return [text]

    frame_count = min(_STREAM_MAX_EDITS, max(4, total // 180))
    frames: list[str] = []
    boundaries = " \n\t.,!?;:"

    for i in range(1, frame_count + 1):
        target = int(total * i / frame_count)
        if target < total:
            probe = min(total, target + 20)
            while target < probe and text[target - 1] not in boundaries:
                target += 1
        if frames and target <= len(frames[-1]):
            continue
        frames.append(text[:target])

    if not frames or frames[-1] != text:
        frames.append(text)
    return frames


async def _edit_message_with_retry(message, text: str, max_attempts: int = 5) -> None:
    backoff = 0.4
    for attempt in range(max_attempts):
        try:
            await message.edit_text(text)
            return
        except BadRequest as e:
            lowered = str(e).lower()
            if "message is not modified" in lowered or "message to edit not found" in lowered:
                return
            if attempt >= max_attempts - 1:
                raise
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 6)
        except RetryAfter as e:
            wait_seconds = float(getattr(e, "retry_after", 1)) + 0.25
            await asyncio.sleep(min(wait_seconds, 15))
        except (TimedOut, NetworkError):
            if attempt >= max_attempts - 1:
                raise
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 6)


async def _stream_send(chat, text: str, locked: bool = False) -> bool:
    sanitized = _sanitize_outgoing(text)
    if not sanitized:
        return False

    async def _send_stream_chunks() -> None:
        remaining = sanitized
        max_len = 4096
        while remaining:
            chunk = remaining[:max_len]
            remaining = remaining[max_len:]
            frames = _build_stream_frames(chunk)
            if not frames:
                continue
            sent = await _send_message_with_retry(chat, frames[0])
            if sent is None:
                continue
            for frame in frames[1:]:
                await asyncio.sleep(_STREAM_EDIT_DELAY_S)
                await _edit_message_with_retry(sent, frame)

    if locked:
        await _send_stream_chunks()
        return True

    lock = _get_chat_lock(chat.id)
    async with lock:
        await _send_stream_chunks()
    return True


async def _send_voice_with_retry(chat, audio_file, max_attempts: int = 4) -> None:
    backoff = 0.6
    for attempt in range(max_attempts):
        try:
            try:
                audio_file.seek(0)
            except Exception:
                pass
            await chat.send_voice(voice=audio_file)
            return
        except RetryAfter as e:
            wait_seconds = float(getattr(e, "retry_after", 1)) + 0.25
            await asyncio.sleep(min(wait_seconds, 15))
        except (TimedOut, NetworkError):
            if attempt >= max_attempts - 1:
                raise
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 6)


async def _send_photo_with_retry(chat, photo_file, caption: str | None = None, max_attempts: int = 4) -> None:
    backoff = 0.6
    for attempt in range(max_attempts):
        try:
            try:
                photo_file.seek(0)
            except Exception:
                pass
            await chat.send_photo(photo=photo_file, caption=caption)
            return
        except RetryAfter as e:
            wait_seconds = float(getattr(e, "retry_after", 1)) + 0.25
            await asyncio.sleep(min(wait_seconds, 15))
        except (TimedOut, NetworkError):
            if attempt >= max_attempts - 1:
                raise
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 6)


async def _safe_send(chat, text: str, locked: bool = False) -> bool:
    sanitized = _sanitize_outgoing(text)
    if not sanitized:
        return False

    async def _send_chunks() -> None:
        remaining = sanitized
        max_len = 4096
        while remaining:
            chunk = remaining[:max_len]
            await _send_message_with_retry(chat, chunk)
            remaining = remaining[max_len:]

    if locked:
        await _send_chunks()
        return True

    lock = _get_chat_lock(chat.id)
    async with lock:
        await _send_chunks()
    return True


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    # Full emergency stop: the orchestrator run AND its background swarm.
    # Without this, /stop killed the conductor but left raid subagents running.
    agents_stopped = AI.stop_background_subagents(uid)
    # A confirm the stopped run was waiting on must not swallow a later
    # bare "yes"/"no" chat reply.
    panel_popups.hub.dismiss_pending_confirms()
    task = _active_run_tasks.get(uid)
    if (task is None or task.done()) and agents_stopped == 0:
        await update.message.reply_text("Nothing is running right now.")
        return
    if task is not None and not task.done():
        task.cancel()
    message = "Stopping the current job"
    if agents_stopped:
        message += f" and cancelled {agents_stopped} background agent{'s' if agents_stopped != 1 else ''}"
    await update.message.reply_text(message + ".")


async def _run_with_user_lock(user_id: int, chat, runner_coro):
    lock = _get_user_process_lock(user_id)
    if lock.locked():
        # A run is already active for this user, and their new message outranks
        # it: stop the run and its background swarm COMPLETELY (the cancelled
        # run acknowledges in chat), then execute the new message as a fresh
        # turn right after the old one unwinds.
        stopped = core.interrupt_user_run(user_id)
        if not stopped["run_stopped"]:
            # Runs core cannot reach directly (image turns): cancel the
            # runner task itself.
            task = _active_run_tasks.get(user_id)
            if task is not None and not task.done():
                task.cancel()
        # Fall through: `async with lock` waits for the stopped run to finish
        # unwinding, then the new message is processed immediately.

    async with lock:
        runner_task = asyncio.ensure_future(runner_coro())
        _active_run_tasks[user_id] = runner_task
        typing_task = asyncio.create_task(_typing_loop(chat))
        try:
            await runner_task
        except asyncio.CancelledError:
            await _safe_send(chat, "Stopped. Send a new message whenever you're ready.")
        finally:
            if _active_run_tasks.get(user_id) is runner_task:
                _active_run_tasks.pop(user_id, None)
            typing_task.cancel()
            try:
                await typing_task
            except asyncio.CancelledError:
                pass


async def _typing_loop(chat, interval: float = 4.0):
    while True:
        try:
            await chat.send_action(ChatAction.TYPING)
        except RetryAfter as e:
            wait_seconds = float(getattr(e, "retry_after", interval)) + 0.25
            await asyncio.sleep(min(wait_seconds, 15))
            continue
        except (TimedOut, NetworkError):
            await asyncio.sleep(min(max(interval, 1.0), 8.0))
            continue
        except Exception:
            # Keep trying during this request; task cancellation handles shutdown.
            await asyncio.sleep(min(max(interval, 1.0), 8.0))
            continue
        await asyncio.sleep(interval)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text or ""

    if await _ensure_onboarding(update, context, text):
        return

    # A pending panel confirm also asks here in chat: if this message is the
    # answer, resolve it instead of interrupting the waiting run.
    answered = panel_popups.answer_from_text(text)
    if answered is not None:
        chat = update.message.chat
        await _safe_send(chat, f"Answered: {str(answered.get('answer', '')).upper()}.")
        return

    chat = update.message.chat
    uid = update.effective_user.id
    send_func = _make_send_func(chat)

    # If voice mode is on, wrap send_func to force voice responses
    if context.user_data.get("voice_mode", False):
        async def voice_send_func(msg="", voice=False, **kwargs):
            await send_func(msg, voice=True, **kwargs)
        send_func = voice_send_func

    model_override = context.user_data.pop("_fast_next", None)

    async def _runner():
        await core.process_message(uid, text, send_func, model_override=model_override)

    try:
        await _run_with_user_lock(uid, chat, _runner)
    except Exception:
        logger.exception("Error handling text message")
        await update.message.reply_text("An internal error occurred while processing your message.")


def _get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        try:
            import whisper
            _whisper_model = whisper.load_model("base")
            logger.info("Loaded local Whisper model (base)")
        except Exception as e:
            logger.error(f"Failed to load Whisper model: {e}")
            return None
    return _whisper_model


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    voice = update.message.voice
    if not voice:
        return

    uid = update.effective_user.id
    chat = update.message.chat

    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return

    model = _get_whisper_model()
    if model is None:
        await update.message.reply_text("Voice transcription not available. Install whisper: pip install openai-whisper")
        return

    try:
        await chat.send_action(ChatAction.TYPING)

        with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            file = await voice.get_file()
            await file.download_to_drive(tmp_path)
            logger.info(f"Downloaded voice message: {voice.file_id} ({voice.duration}s)")

            result = model.transcribe(tmp_path, language="en")
            text = result.get("text", "").strip()
            logger.info(f"Transcribed: {text[:100]}...")

            if not text:
                await update.message.reply_text("Couldn't transcribe the voice message.")
                return

            await update.message.reply_text(f"Transcription: {text}")

            # Enable voice mode for this conversation
            context.user_data["voice_mode"] = True

            send_func = _make_send_func(chat)

            # Wrap send_func to force voice responses during voice conversations
            async def voice_send_func(msg="", voice=False, **kwargs):
                await send_func(msg, voice=True, **kwargs)

            async def _runner():
                await core.process_message(uid, text, voice_send_func)

            await _run_with_user_lock(uid, chat, _runner)

        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    except Exception as e:
        logger.exception("Error handling voice message")
        await update.message.reply_text("An error occurred processing your voice message.")


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    photos = update.message.photo
    if not photos:
        return

    uid = update.effective_user.id
    chat = update.message.chat

    if not db.has_user_profile(uid):
        context.user_data[_ONBOARDING_STEP_KEY] = "name"
        await update.message.reply_text("Please complete onboarding first. What's your name?")
        return

    photo = photos[-1]
    caption = update.message.caption or "What's in this image?"

    try:
        await chat.send_action(ChatAction.TYPING)

        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            file = await photo.get_file()
            await file.download_to_drive(tmp_path)
            logger.info(f"Downloaded photo: {photo.file_id}")

            with open(tmp_path, "rb") as img_file:
                image_data = img_file.read()

            import base64
            b64_data = base64.b64encode(image_data).decode("utf-8")

            send_func = _make_send_func(chat)

            # If voice mode is on, wrap send_func to force voice responses
            if context.user_data.get("voice_mode", False):
                async def voice_send_func(msg="", voice=False, **kwargs):
                    await send_func(msg, voice=True, **kwargs)
                send_func = voice_send_func

            async def _runner():
                await core.process_image_message(uid, caption, b64_data, send_func)

            await _run_with_user_lock(uid, chat, _runner)

        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    except Exception as e:
        logger.exception("Error handling photo message")
        await update.message.reply_text("An error occurred processing your photo.")


def register_handlers(app: Application) -> None:
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("stop", cmd_stop))
    app.add_handler(CommandHandler("model", cmd_model))
    app.add_handler(CommandHandler("speed", cmd_speed))
    app.add_handler(CommandHandler("reasoning", cmd_reasoning))
    app.add_handler(CommandHandler("clear", cmd_clear))
    app.add_handler(CommandHandler("fast", cmd_fast))
    app.add_handler(CommandHandler("voice", cmd_voice))
    app.add_handler(CommandHandler("raid", cmd_raid))
    app.add_handler(CommandHandler("coop_on", cmd_coop_on))
    app.add_handler(CommandHandler("coop_off", cmd_coop_off))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("checkupdate", cmd_checkupdate))
    app.add_handler(CommandHandler("update", cmd_update))
    app.add_handler(CommandHandler("rollback", cmd_rollback))
    app.add_handler(CallbackQueryHandler(callback_model, pattern=r"^model:"))
    app.add_handler(CallbackQueryHandler(callback_speed, pattern=r"^speed:"))
    app.add_handler(CallbackQueryHandler(callback_reasoning, pattern=r"^reasoning:"))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(MessageHandler(filters.VOICE, handle_voice))
