import os
import sys
import time
import socket
import hmac
import secrets
import logging
import asyncio
import shutil
import subprocess
import json
import base64
import mimetypes
import zlib
import re
import html
import io
import zipfile
from datetime import datetime, timezone
from urllib.parse import quote
from dotenv import load_dotenv
import aiohttp
from aiohttp import web
from telegram.ext import Application
from telegram import BotCommand
import bcrypt
from bot_handlers import register_handlers, HELP_TEXT
import AI
import db
import cron_jobs
import memory
import gateway
import dynamic_tools
import model_router
import core
import companion_api
import g2_api
import watch_api
import mobile_api
import google_integration
import homeassistant
import activity_tracker
import panel_popups
import ollama_setup
import laya_decisions
import app_paths
import ota_update
import email_tools
import diagnostics
import claistore
import system_stats
import whatsapp_bot
import whatsapp_personal_bot
import discord_bot
import webrtc_audio
from auth_policy import MIN_DASHBOARD_PASSWORD_LENGTH, validate_dashboard_password

SCRIPT_DIR = app_paths.resource_root()
SOURCE_DIR = app_paths.source_root()
VENV_DIR = os.path.join(SOURCE_DIR, "venv")
WEB_DIR = app_paths.web_resource_dir()
STATIC_DIR = app_paths.static_resource_dir()
ENV_FILE = app_paths.env_file_path()
CREDS_FILE = app_paths.credentials_file_path()
SECURITY_LOG = app_paths.security_log_path()

if not app_paths.is_frozen() and not hasattr(sys, 'real_prefix') and not (hasattr(sys, 'base_prefix') and sys.base_prefix != sys.prefix):
    print("[warn] Not running in virtual environment. Use start.sh or start.bat.")

app_paths.ensure_runtime_dirs()
_migrated_runtime_items = app_paths.migrate_legacy_runtime_data()
load_dotenv(dotenv_path=ENV_FILE)

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
BOT_NAME = os.getenv("BOT_NAME", "Clai-TALOS")
WEB_PORT = int(os.getenv("WEB_PORT", "8080"))

MANAGED_KEYS = [
    {"env_key": "ZHIPUAI_API_KEY", "label": "ZhipuAI", "icon": "&#9883;"},
    {"env_key": "GEMINI_API_KEY", "label": "Gemini", "icon": "&#128269;"},
    {"env_key": "OPENAI_API_KEY", "label": "OpenAI", "icon": "&#129302;"},
    {"env_key": "ANTHROPIC_API_KEY", "label": "Anthropic", "icon": "&#129302;"},
    {"env_key": "NVIDIA_API_KEY", "label": "NVIDIA", "icon": "&#9889;"},
    {"env_key": "CEREBRAS_API_KEY", "label": "Cerebras", "icon": "&#9889;"},
    {"env_key": "GROQ_API_KEY", "label": "Groq", "icon": "&#9889;"},
    {"env_key": "QWEN_API_KEY", "label": "Qwen", "icon": "&#9729;"},
    {"env_key": "OPENROUTER_API_KEY", "label": "OpenRouter", "icon": "&#128279;"},
    {"env_key": "MISTRAL_API_KEY", "label": "Mistral", "icon": "&#127787;"},
    {"env_key": "OTHER_API_KEY", "label": "Other (custom endpoint)", "icon": "&#128736;"},
]

PROVIDER_ENV_KEYS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "zhipu": "ZHIPUAI_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "cerebras": "CEREBRAS_API_KEY",
    "groq": "GROQ_API_KEY",
    "qwen": "QWEN_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "other": "OTHER_API_KEY",
}

SESSION_COOKIE = "talos_session"
SESSION_MAX_AGE = 86400
CSRF_COOKIE = "talos_csrf"
sessions: dict[str, dict] = {}
csrf_tokens: dict[str, float] = {}
login_attempts: dict[str, list] = {}
# Web chat messages sent after the request that started them was answered, by
# web user id. The chat page polls for them and confirms what it received.
web_late_events: dict[int, list[dict]] = {}
MAX_WEB_LATE_EVENTS = 50
MAX_ATTEMPTS = 5
LOCKOUT_SECONDS = 300
CSRF_MAX_AGE = 3600
WEB_CHAT_MAX_INLINE_IMAGE_BYTES = 2 * 1024 * 1024
WEB_CHAT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
WEB_UPLOAD_DIR = app_paths.web_upload_dir()
COMMUNITY_HUB_DIR = app_paths.community_hub_dir()
COMMUNITY_HUB_PACKAGES_DIR = app_paths.community_hub_packages_dir()
COMMUNITY_HUB_INSTALLED_DIR = app_paths.data_path("community_hub", "installed")
COMMUNITY_HUB_INDEX_FILE = app_paths.community_hub_index_path()
COMMUNITY_HUB_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
COMMUNITY_HUB_MAX_ITEMS = 500
COMMUNITY_HUB_ALLOWED_EXTENSIONS = frozenset({
    ".zip", ".json", ".md", ".txt", ".yaml", ".yml", ".toml", ".py",
})

# Claistore config is now in claistore.py module

COMMUNITY_BUILTIN_GUI_SKILL_ID = "builtin_gui_desktop_operator_skill"
COMMUNITY_BUILTIN_GUI_SKILL_REL_PATH = os.path.join("community", "universal_gui_desktop_operator_skill.md")
COMMUNITY_BUILTIN_GUI_SKILL_FALLBACK = """# Universal GUI Desktop Access Skill

This community skill helps Clai automate desktop GUI apps on the local computer.
It is designed for broad app coverage with explicit user approval and safety checks.

## Core capabilities
- Open and focus desktop applications.
- Navigate windows, menus, buttons, and form fields.
- Read screen state with screenshots and OCR.
- Run repeatable GUI workflows across different applications.

## Safety contract
- Ask for confirmation before any destructive or irreversible action.
- Restrict actions to the app and window the user names.
- Announce planned click and type steps before execution.
- Stop and ask for help when UI state is uncertain.

## Suggested dependencies
- pyautogui
- pygetwindow
- pillow
- mss
- pytesseract

## Recommended flow
1. Confirm the target app and action boundaries.
2. Open or focus the target window.
3. Capture a screenshot to verify controls.
4. Perform actions step-by-step with checkpoints.
5. Summarize outcomes and attach evidence.
"""
_COMMUNITY_BUILTIN_ITEMS = {
    COMMUNITY_BUILTIN_GUI_SKILL_ID: {
        "id": COMMUNITY_BUILTIN_GUI_SKILL_ID,
        "name": "Universal GUI Desktop Access Skill",
        "kind": "skill",
        "description": (
            "Guided desktop automation skill for operating nearly any GUI app on the host machine "
            "with explicit user confirmation checkpoints."
        ),
        "author": "Clai Community",
        "file_name": "universal_gui_desktop_operator_skill.md",
        "mime": "text/markdown; charset=utf-8",
        "uploaded_at": "2026-04-19T00:00:00+00:00",
        "downloads": 0,
        "resource_rel_path": COMMUNITY_BUILTIN_GUI_SKILL_REL_PATH,
        "fallback_text": COMMUNITY_BUILTIN_GUI_SKILL_FALLBACK,
    },
}
_OPENCLAW_COMPAT_KEYS = frozenset({
    "openclaw",
    "openclaw_version",
    "tools",
    "tool",
    "skills",
    "skill",
})
_OPENCLAW_MAX_IMPORT_ITEMS = 64
_OPENCLAW_ZIP_SCAN_LIMIT = 300
_OPENCLAW_ZIP_JSON_SIZE_LIMIT = 2 * 1024 * 1024
GOOGLE_OAUTH_PENDING_MAX_AGE = 900
google_oauth_pending: dict[str, dict] = {}
start_time = None
_telegram_runtime_app: Application | None = None
_telegram_runtime_token: str = ""
_telegram_runtime_lock: asyncio.Lock | None = None

logger = logging.getLogger("talos")
security_logger = logging.getLogger("talos.security")
security_logger.setLevel(logging.INFO)
handler = logging.FileHandler(SECURITY_LOG)
handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
security_logger.addHandler(handler)

if _migrated_runtime_items:
    print(f"[info] Migrated legacy runtime data to {app_paths.data_root()}: {', '.join(_migrated_runtime_items)}")


async def _post_init(application: Application) -> None:
    """Set bot commands so they appear in Telegram's / autocomplete menu."""
    commands = [
        BotCommand("start", "Start or restart the bot"),
        BotCommand("stop", "Stop the current job"),
        BotCommand("model", "Change AI model"),
        BotCommand("speed", "Set response speed (quick|fast|normal)"),
        BotCommand("reasoning", "Toggle deep reasoning (on|off)"),
        BotCommand("fast", "Use fast model for next message"),
        BotCommand("voice", "Toggle voice mode (respond with voice)"),
        BotCommand("raid", "Toggle RAID mode: max parallel subagents (token heavy)"),
        BotCommand("clear", "Clear chat history"),
        BotCommand("help", "Show help message"),
        BotCommand("checkupdate", "Check for OTA updates"),
        BotCommand("update", "Apply OTA update"),
        BotCommand("rollback", "Rollback to previous version"),
    ]
    await application.bot.set_my_commands(commands)


def _build_telegram_application(token: str) -> Application:
    app = (
        Application.builder()
        .token(token)
        .connect_timeout(30)
        .read_timeout(30)
        .write_timeout(30)
        .pool_timeout(30)
        .post_init(_post_init)
        .build()
    )
    register_handlers(app)
    return app


def _get_telegram_runtime_lock() -> asyncio.Lock:
    global _telegram_runtime_lock
    if _telegram_runtime_lock is None:
        _telegram_runtime_lock = asyncio.Lock()
    return _telegram_runtime_lock


async def _shutdown_telegram_application(app: Application) -> None:
    try:
        if app.updater:
            await app.updater.stop()
    except Exception:
        pass
    try:
        await app.stop()
    except Exception:
        pass
    try:
        await app.shutdown()
    except Exception:
        pass


async def _start_telegram_application(token: str, retries: int = 3) -> tuple[Application | None, str]:
    app = _build_telegram_application(token)
    initialized = False
    started = False

    def _polling_error_callback(exc: Exception) -> None:
        msg = str(exc or "")
        if "terminated by other getUpdates request" in msg:
            print("[warn] Telegram polling conflict detected. Another bot instance is already running with this token.")
            print("[info] Keeping web dashboard online; stop other bot instances to restore Telegram polling here.")
            return
        print(f"[warn] Telegram polling error: {msg}")

    try:
        for attempt in range(1, retries + 1):
            try:
                await app.initialize()
                initialized = True
                break
            except Exception as exc:
                if attempt == retries:
                    return None, f"Failed to initialize Telegram client: {exc}"
                await asyncio.sleep(2)

        await app.start()
        started = True
        await app.updater.start_polling(error_callback=_polling_error_callback)
        return app, ""
    except Exception as exc:
        if started:
            try:
                if app.updater:
                    await app.updater.stop()
            except Exception:
                pass
            try:
                await app.stop()
            except Exception:
                pass
        if initialized:
            try:
                await app.shutdown()
            except Exception:
                pass
        return None, f"Failed to start Telegram polling: {exc}"


async def _start_telegram_runtime(token: str) -> dict:
    global _telegram_runtime_app, _telegram_runtime_token, BOT_TOKEN

    clean_token = str(token or "").strip()
    if not clean_token:
        return {"ok": False, "error": "Telegram token is empty."}

    lock = _get_telegram_runtime_lock()
    async with lock:
        if _telegram_runtime_app is not None and _telegram_runtime_token == clean_token:
            return {"ok": True, "status": "already_running"}

        candidate, err = await _start_telegram_application(clean_token)
        if candidate is None:
            return {"ok": False, "error": err}

        previous = _telegram_runtime_app
        _telegram_runtime_app = candidate
        _telegram_runtime_token = clean_token
        BOT_TOKEN = clean_token

        if previous is not None:
            await _shutdown_telegram_application(previous)
            return {"ok": True, "status": "restarted"}

        return {"ok": True, "status": "started"}


async def _stop_telegram_runtime() -> None:
    global _telegram_runtime_app, _telegram_runtime_token, BOT_TOKEN

    lock = _get_telegram_runtime_lock()
    async with lock:
        current = _telegram_runtime_app
        _telegram_runtime_app = None
        _telegram_runtime_token = ""
        BOT_TOKEN = ""

        if current is not None:
            await _shutdown_telegram_application(current)


def has_credentials() -> bool:
    """Check if admin credentials have been created (not default admin/admin)."""
    if not os.path.isfile(CREDS_FILE):
        return False
    with open(CREDS_FILE, "r") as f:
        content = f.read()
    has_user = any(line.startswith("USERNAME=") for line in content.splitlines())
    has_hash = any(line.startswith("PASSWORD_HASH=") for line in content.splitlines())
    return has_user and has_hash


def needs_onboarding() -> bool:
    """Check if first-time onboarding is needed (no telegram token configured)."""
    env = _read_env_file()
    return not env.get("TELEGRAM_BOT_TOKEN", "").strip()


def _write_env_file(env_vars: dict[str, str]) -> None:
    """Write .env and lock it down.

    This file holds API keys and the email app password. Written under a normal
    umask it lands as 0664 — group- and world-readable — which is how a fresh
    install ended up flagging its own permissions on first run.
    """
    with open(ENV_FILE, "w") as f:
        for k, v in env_vars.items():
            f.write(f"{k}={v}\n")
    try:
        os.chmod(ENV_FILE, 0o600)
    except OSError:
        pass


def _read_env_file() -> dict[str, str]:
    env_vars = {}
    if os.path.isfile(ENV_FILE):
        with open(ENV_FILE, "r") as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    env_vars[k] = v
    return env_vars


def _read_env_int(env_vars: dict[str, str], key: str, default: int) -> int:
    raw = str(env_vars.get(key, "")).strip()
    if not raw:
        return int(default)
    try:
        return int(raw)
    except ValueError:
        return int(default)


def load_credentials():
    if not os.path.isfile(CREDS_FILE):
        return None, None
    username = password_hash = None
    with open(CREDS_FILE, "r") as f:
        for line in f:
            line = line.strip()
            if line.startswith("USERNAME="):
                username = line.split("=", 1)[1]
            elif line.startswith("PASSWORD_HASH="):
                password_hash = line.split("=", 1)[1]
    if username and password_hash:
        return username, password_hash
    username = password = None
    with open(CREDS_FILE, "r") as f:
        for line in f:
            line = line.strip()
            if line.startswith("USERNAME="):
                username = line.split("=", 1)[1]
            elif line.startswith("PASSWORD="):
                password = line.split("=", 1)[1]
    if username and password:
        hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        with open(CREDS_FILE, "r") as f:
            lines = f.readlines()
        with open(CREDS_FILE, "w") as f:
            for line in lines:
                stripped = line.strip()
                if stripped.startswith("PASSWORD="):
                    f.write(f"PASSWORD_HASH={hashed}\n")
                elif stripped.startswith("PASSWORD_HASH="):
                    continue
                else:
                    f.write(line)
        security_logger.info("Migrated plaintext password to bcrypt hash.")
        return username, hashed
    return None, None


def get_client_ip(request):
    peername = request.transport.get_extra_info("peername")
    peer_ip = peername[0] if peername else "unknown"
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded and peer_ip in ("127.0.0.1", "::1", "localhost"):
        # A local reverse proxy (e.g. Tailscale Funnel) appends the real client
        # IP as the last hop. Earlier entries are attacker-controlled, so only
        # the last one is trustworthy — otherwise brute-force rate limiting can
        # be evaded by sending a fake X-Forwarded-For with every request.
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        if hops:
            return hops[-1]
    return peer_ip


def _is_secure(request):
    if request.scheme == "https":
        return True
    proto = request.headers.get("X-Forwarded-Proto", "")
    return proto.lower() == "https"


def _resolve_tailscale_bin() -> str | None:
    candidates: list[str] = []

    configured = str(os.getenv("TAILSCALE_BIN", "")).strip().strip('"')
    if configured:
        candidates.append(configured)

    for cmd in ("tailscale", "tailscale.exe"):
        found = shutil.which(cmd)
        if found:
            candidates.append(found)

    if sys.platform == "win32":
        program_files = os.getenv("ProgramFiles") or r"C:\Program Files"
        program_files_x86 = os.getenv("ProgramFiles(x86)") or r"C:\Program Files (x86)"
        local_app_data = os.getenv("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
        candidates.extend([
            os.path.join(program_files, "Tailscale", "tailscale.exe"),
            os.path.join(program_files_x86, "Tailscale", "tailscale.exe"),
            os.path.join(local_app_data, "Programs", "Tailscale", "tailscale.exe"),
            os.path.join(local_app_data, "Tailscale", "tailscale.exe"),
        ])

    for candidate in candidates:
        candidate = str(candidate or "").strip().strip('"')
        if not candidate:
            continue
        if os.path.isabs(candidate):
            if os.path.isfile(candidate):
                return candidate
            continue
        found = shutil.which(candidate)
        if found:
            return found
    return None


def get_tailscale_ip():
    tailscale_bin = _resolve_tailscale_bin()
    if not tailscale_bin:
        return None
    result = subprocess.run(
        [tailscale_bin, "ip", "-4"],
        capture_output=True, text=True, timeout=5
    )
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    return None


def get_tailscale_hostname():
    tailscale_bin = _resolve_tailscale_bin()
    if not tailscale_bin:
        return None
    result = subprocess.run(
        [tailscale_bin, "status", "--json"],
        capture_output=True, text=True, timeout=5
    )
    if result.returncode != 0:
        return None
    try:
        data = json.loads(result.stdout)
        self_info = data.get("Self", {})
        dns_name = self_info.get("DNSName", "").rstrip(".")
        if dns_name:
            return dns_name
    except (json.JSONDecodeError, KeyError, TypeError):
        pass
    return None


def is_rate_limited(ip):
    now = time.time()
    attempts = login_attempts.get(ip, [])
    attempts = [t for t in attempts if now - t < LOCKOUT_SECONDS]
    login_attempts[ip] = attempts
    return len(attempts) >= MAX_ATTEMPTS


# Second layer of brute-force protection keyed by account name, so an attacker
# rotating source IPs still gets locked out.
login_user_failures: dict[str, list[float]] = {}
USER_LOCKOUT_ATTEMPTS = 20
USER_LOCKOUT_WINDOW_S = 3600
USER_LOCKOUT_S = 900


def user_is_locked_out(username: str) -> bool:
    now = time.time()
    failures = [t for t in login_user_failures.get(username, []) if now - t < USER_LOCKOUT_WINDOW_S]
    if failures:
        login_user_failures[username] = failures
    else:
        login_user_failures.pop(username, None)
    if len(failures) < USER_LOCKOUT_ATTEMPTS:
        return False
    newest = max(failures)
    return now - newest < USER_LOCKOUT_S


def record_user_failure(username: str) -> None:
    if not username:
        return
    login_user_failures.setdefault(username, []).append(time.time())
    # Cap: unauthenticated senders can spray random usernames, so the dict
    # must not grow without bound. Keep only the freshest entries.
    if len(login_user_failures) > 1000:
        freshest = sorted(login_user_failures.items(), key=lambda kv: kv[1][-1], reverse=True)[:200]
        login_user_failures.clear()
        login_user_failures.update(freshest)


def cleanup_auth_state() -> None:
    """Drop expired sessions, CSRF tokens, and stale lockout counters.

    Without this, long-running instances accumulate entries because expired
    items are only removed lazily when re-validated.
    """
    now = time.time()
    for token in [t for t, ts in csrf_tokens.items() if now - ts > CSRF_MAX_AGE]:
        csrf_tokens.pop(token, None)
    for token in [t for t, s in sessions.items() if now - s.get("created", 0) > SESSION_MAX_AGE]:
        sessions.pop(token, None)
    for ip in list(login_attempts):
        recent = [t for t in login_attempts[ip] if now - t < LOCKOUT_SECONDS]
        if recent:
            login_attempts[ip] = recent
        else:
            login_attempts.pop(ip, None)
    for user in list(login_user_failures):
        recent = [t for t in login_user_failures[user] if now - t < USER_LOCKOUT_WINDOW_S]
        if recent:
            login_user_failures[user] = recent
        else:
            login_user_failures.pop(user, None)


async def _auth_maintenance_loop(interval_s: int = 600) -> None:
    """Periodically prune auth state so it cannot grow without bound."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            cleanup_auth_state()
        except Exception:
            logger.exception("Auth state cleanup failed")


def record_failed_attempt(ip, username=""):
    login_attempts.setdefault(ip, []).append(time.time())
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    security_logger.warning(f"FAILED_LOGIN ip={ip} username={username} timestamp={ts}")


def log_successful_login(ip, username=""):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    security_logger.info(f"SUCCESSFUL_LOGIN ip={ip} username={username} timestamp={ts}")


def log_logout(ip, username=""):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    security_logger.info(f"LOGOUT ip={ip} username={username} timestamp={ts}")


def create_session(username=""):
    token = secrets.token_urlsafe(48)
    sessions[token] = {"created": time.time(), "username": username}
    return token


def validate_session(token):
    if not token:
        return False
    session = sessions.get(token)
    if not session:
        return False
    if time.time() - session["created"] > SESSION_MAX_AGE:
        del sessions[token]
        return False
    return True


def destroy_session(token):
    sessions.pop(token, None)


def generate_csrf():
    token = secrets.token_urlsafe(32)
    csrf_tokens[token] = time.time()
    return token


def validate_csrf(token):
    if not token or token not in csrf_tokens:
        return False
    if time.time() - csrf_tokens[token] > CSRF_MAX_AGE:
        del csrf_tokens[token]
        return False
    # Sliding renewal: every successful use extends the token's life, so a
    # page that keeps POSTing (like the always-on Panel) never expires while
    # in use. An idle token still dies at CSRF_MAX_AGE.
    csrf_tokens[token] = time.time()
    return True


def require_auth_csrf(handler):
    async def middleware(request):
        token = request.cookies.get(SESSION_COOKIE)
        if not validate_session(token):
            return web.Response(
                status=401,
                content_type="application/json",
                text='{"error": "unauthorized"}'
            )
        try:
            body = await request.json()
        except Exception:
            body = {}
        csrf = body.get("csrf_token", "") if isinstance(body, dict) else ""
        if not validate_csrf(csrf):
            return web.json_response({"error": "Invalid or expired CSRF token."}, status=403)
        request._json_body = body
        return await handler(request)
    return middleware


def cleanup_csrf():
    now = time.time()
    expired = [t for t, ts in csrf_tokens.items() if now - ts > CSRF_MAX_AGE]
    for t in expired:
        del csrf_tokens[t]


def _cleanup_google_oauth_pending() -> None:
    now = time.time()
    expired = [
        state
        for state, payload in google_oauth_pending.items()
        if now - float(payload.get("created", 0)) > GOOGLE_OAUTH_PENDING_MAX_AGE
    ]
    for state in expired:
        google_oauth_pending.pop(state, None)


def _request_origin(request) -> str:
    proto = request.headers.get("X-Forwarded-Proto", request.scheme).strip() or request.scheme
    host = request.headers.get("X-Forwarded-Host", request.host).strip() or request.host
    return f"{proto}://{host}"


def _google_redirect_uri(request) -> str:
    configured = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "").strip()
    if configured:
        return configured
    return _request_origin(request) + "/oauth/google/callback"


def check_tailscale():
    tailscale_bin = _resolve_tailscale_bin()
    if not tailscale_bin:
        return False, "not installed"
    result = subprocess.run(
        [tailscale_bin, "status", "--json"],
        capture_output=True, text=True, timeout=5
    )
    if result.returncode != 0:
        return False, "error"
    output = result.stdout
    if '"Online":true' in output or '"Online": true' in output:
        return True, "connected"
    if '"Offline":true' in output or '"Offline": true' in output:
        return False, "offline"
    return False, "unknown"


def check_funnel():
    tailscale_bin = _resolve_tailscale_bin()
    if not tailscale_bin:
        return False, "tailscale not installed"
    result = subprocess.run(
        [tailscale_bin, "funnel", "status"],
        capture_output=True, text=True, timeout=5
    )
    if result.returncode == 0 and str(WEB_PORT) in result.stdout:
        return True, "active"
    result2 = subprocess.run(
        [tailscale_bin, "serve", "status"],
        capture_output=True, text=True, timeout=5
    )
    if result2.returncode == 0 and str(WEB_PORT) in result2.stdout:
        return True, "serving locally"
    return False, "not configured"


# ---------------------------------------------------------------------------
# Tailscale HTTPS
#
# The dashboard itself only ever speaks plain HTTP on the loopback port. HTTPS
# comes from Tailscale terminating TLS in front of it — `tailscale serve` for
# tailnet-only access, `tailscale funnel` for the public internet. Nothing set
# either of those up automatically before, so every install stayed on HTTP.
# ---------------------------------------------------------------------------

# Tailnet-only by default. Funnel publishes to the whole internet, which is not
# something setup should ever switch on without being asked.
TAILSCALE_HTTPS_MODE = str(os.getenv("TAILSCALE_HTTPS_MODE", "serve")).strip().lower()
_VALID_HTTPS_MODES = {"serve", "funnel", "off"}

_CERT_HINT = (
    "Enable HTTPS certificates for your tailnet at "
    "https://login.tailscale.com/admin/dns (DNS → HTTPS Certificates), then try again."
)


def _run_tailscale(args: list[str], timeout: int = 20) -> tuple[int, str, str]:
    """Run a tailscale subcommand. Returns (returncode, stdout, stderr).

    The streams stay separate because tailscale writes a client/server version
    skew warning to stderr on every call, and mixing that into stdout corrupts
    the JSON that `status --json` produces.
    """
    tailscale_bin = _resolve_tailscale_bin()
    if not tailscale_bin:
        return 127, "", "tailscale is not installed or not on PATH"
    try:
        result = subprocess.run(
            [tailscale_bin] + args,
            capture_output=True, text=True, timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"`tailscale {' '.join(args)}` timed out after {timeout}s"
    except Exception as exc:
        return 1, "", f"could not run tailscale: {exc}"
    return result.returncode, (result.stdout or "").strip(), (result.stderr or "").strip()


def _tailscale_output(code: int, stdout: str, stderr: str) -> str:
    """Human-facing text for an error, preferring whichever stream spoke."""
    return (stderr or stdout or "").strip()


def get_serve_config() -> dict:
    """Parsed `tailscale serve status --json`, or {} when nothing is configured."""
    code, stdout, _ = _run_tailscale(["serve", "status", "--json"], timeout=10)
    if code != 0:
        return {}
    start = stdout.find("{")
    if start < 0:
        return {}
    try:
        # raw_decode stops at the end of the first complete JSON value, so any
        # trailing chatter after the object is ignored rather than fatal.
        parsed, _ = json.JSONDecoder().raw_decode(stdout[start:])
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def probe_https_port(timeout: float = 4.0) -> tuple[bool, str]:
    """Can anything actually accept TLS on this node's tailnet address:443?

    Config alone is not proof. If two tailscaled daemons are installed (a
    packaged one plus a GUI app, which is common on macOS and easy to end up
    with on Linux), the CLI writes the serve config to one daemon while the
    other one holds the tailnet address — so `serve status` looks perfect and
    nothing is listening.
    """
    ip = get_tailscale_ip()
    if not ip:
        return False, "no Tailscale IP assigned"
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((ip, 443))
        return True, f"{ip}:443 accepting connections"
    except Exception as exc:
        return False, f"{ip}:443 unreachable ({exc})"
    finally:
        sock.close()


def tailscale_https_state() -> dict:
    """Full picture of whether HTTPS is fronting the dashboard.

    Returns {ok, configured, reachable, mode, detail, daemons, url}. Callers
    grade severity themselves: "no config at all" is a different problem from
    "configured but nothing is listening", and only the first is fixed by
    running `tailscale serve` again.
    """
    base = {
        "ok": False, "configured": False, "reachable": False,
        "mode": "none", "detail": "", "daemons": 1, "url": "",
    }

    if not _resolve_tailscale_bin():
        return {**base, "detail": "Tailscale is not installed."}

    config = get_serve_config()
    if not config:
        return {**base, "detail": "Tailscale is not serving anything — the dashboard is HTTP only."}

    target = f"127.0.0.1:{WEB_PORT}"
    serving_us = False
    for _, handlers in (config.get("Web") or {}).items():
        for _, handler in (handlers.get("Handlers") or {}).items():
            proxy = str(handler.get("Proxy", ""))
            if target in proxy or f"localhost:{WEB_PORT}" in proxy:
                serving_us = True
                break

    if not serving_us:
        return {**base, "detail": f"Tailscale is serving something, but not the dashboard on port {WEB_PORT}."}

    https_on = any(cfg.get("HTTPS") is True or str(cfg.get("HTTPS", "")).lower() == "true"
                   for cfg in (config.get("TCP") or {}).values())
    if not https_on:
        return {**base, "detail": "Tailscale is proxying the dashboard, but not over HTTPS."}

    mode = "funnel" if any((config.get("AllowFunnel") or {}).values()) else "serve"
    hostname = get_tailscale_hostname() or ""
    reachable, probe_detail = probe_https_port()
    daemons = _count_tailscale_daemons() if not reachable else 1

    if not reachable:
        if daemons > 1:
            detail = (
                f"HTTPS is configured but not reachable ({probe_detail}). More than one Tailscale "
                "daemon is running, so the serve config and the tailnet address belong to different "
                "daemons — keep a single Tailscale installation."
            )
        else:
            detail = (
                f"HTTPS is configured but the port did not accept a connection ({probe_detail}). "
                "If other devices on your tailnet can reach it, this is only a local self-connect "
                "quirk; otherwise restart Tailscale."
            )
        return {
            "ok": False, "configured": True, "reachable": False, "mode": mode,
            "detail": detail, "daemons": daemons,
            "url": f"https://{hostname}" if hostname else "",
        }

    detail = ("HTTPS is active and published publicly via Funnel." if mode == "funnel"
              else "HTTPS is active on your tailnet via Tailscale Serve.")
    return {
        "ok": True, "configured": True, "reachable": True, "mode": mode,
        "detail": detail, "daemons": daemons,
        "url": f"https://{hostname}" if hostname else "",
    }


def check_tailscale_https() -> tuple[bool, str, str]:
    """Backwards-compatible tuple view of `tailscale_https_state`."""
    state = tailscale_https_state()
    return state["ok"], state["detail"], state["mode"]


def _count_tailscale_daemons() -> int:
    """Rough count of running tailscaled-like processes. Best effort only."""
    if sys.platform == "win32":
        return 1
    try:
        result = subprocess.run(
            ["ps", "ax", "-o", "comm="],
            capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL,
        )
    except Exception:
        return 1
    count = 0
    for line in (result.stdout or "").splitlines():
        # `-o comm=` yields the process name only. Matching full command lines
        # counted worker threads and the probe itself, producing a false
        # "duplicate daemon" verdict on ordinary single-daemon servers.
        name = line.strip().rsplit("/", 1)[-1]
        if name in ("tailscaled", "IPNExtension"):
            count += 1
    return max(1, count)


def _is_permission_error(text: str) -> bool:
    """Tailscale refusing to write serve config because we are not root/operator.

    Looks like: `sending serve config: Access denied: serve config denied` with
    a follow-up suggesting `sudo tailscale ...` or `tailscale set --operator`.
    """
    lowered = (text or "").lower()
    return (
        "access denied" in lowered
        or "serve config denied" in lowered
        or "operator" in lowered
        or ("permission denied" in lowered and "tailscale" in lowered)
    )


def _sudo_available() -> bool:
    """True when sudo runs without prompting for a password."""
    if sys.platform == "win32" or not shutil.which("sudo"):
        return False
    try:
        result = subprocess.run(
            ["sudo", "-n", "true"],
            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        )
    except Exception:
        return False
    return result.returncode == 0


def grant_tailscale_operator() -> tuple[bool, str]:
    """Register the current user as Tailscale operator so serve needs no sudo.

    This is the one-time fix Tailscale itself recommends. Doing it once means
    every later `serve`/`funnel` call — at startup, from onboarding, from the
    repair button — works as the service user with no password prompt.
    """
    tailscale_bin = _resolve_tailscale_bin()
    if not tailscale_bin:
        return False, "Tailscale is not installed."

    user = os.getenv("USER") or os.getenv("LOGNAME") or ""
    if not user:
        try:
            import getpass
            user = getpass.getuser()
        except Exception:
            return False, "Could not determine the current username."

    if not _sudo_available():
        return False, (
            f"Root access is required once to allow this account to configure Tailscale. Run:\n"
            f"    sudo tailscale set --operator={user}\n"
            "then run this repair again."
        )

    try:
        result = subprocess.run(
            ["sudo", "-n", tailscale_bin, "set", f"--operator={user}"],
            capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
        )
    except Exception as exc:
        return False, f"Could not set the Tailscale operator: {exc}"

    if result.returncode != 0:
        detail = ((result.stderr or "") + (result.stdout or "")).strip()[:250]
        return False, f"`sudo tailscale set --operator={user}` failed: {detail or 'no output'}"

    return True, f"Registered '{user}' as the Tailscale operator."


def enable_tailscale_https(mode: str = "") -> tuple[bool, str]:
    """Put Tailscale in front of the dashboard on HTTPS. Idempotent.

    Handles the permission gate automatically: on a fresh Linux install the
    service account is not the Tailscale operator, so the first `serve` call is
    denied. Rather than failing with Tailscale's raw message, we register the
    operator once (the fix Tailscale itself recommends) and retry.

    Note there is no permission pre-check anywhere in this flow. Tailscale
    refuses *writes* only, so every read used as a probe succeeds and reports
    that all is well — the denial is only discoverable by attempting the real
    operation, which is what this function does.
    """
    requested = (str(mode or "").strip().lower() or TAILSCALE_HTTPS_MODE)
    if requested not in _VALID_HTTPS_MODES:
        return False, f"Unknown mode '{requested}'. Use serve, funnel or off."
    if requested == "off":
        return False, "Tailscale HTTPS is disabled (TAILSCALE_HTTPS_MODE=off)."

    if not _resolve_tailscale_bin():
        return False, "Tailscale is not installed. Install it from https://tailscale.com/download."

    connected, detail = check_tailscale()
    if not connected:
        return False, f"Tailscale is not connected ({detail}). Run `tailscale up` and sign in first."

    notes: list[str] = []

    def _attempt() -> tuple[int, str]:
        # `serve`/`funnel` with a bare port publishes HTTPS on 443 and proxies to it.
        code, stdout, stderr = _run_tailscale([requested, "--bg", str(WEB_PORT)], timeout=45)
        return code, _tailscale_output(code, stdout, stderr)

    code, output = _attempt()

    if code != 0 and _is_permission_error(output):
        granted, grant_msg = grant_tailscale_operator()
        notes.append(grant_msg)
        if granted:
            code, output = _attempt()
        else:
            # Last resort: run the command itself under sudo, if that is free.
            if _sudo_available():
                tailscale_bin = _resolve_tailscale_bin()
                try:
                    result = subprocess.run(
                        ["sudo", "-n", tailscale_bin, requested, "--bg", str(WEB_PORT)],
                        capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                    )
                    code = result.returncode
                    output = ((result.stderr or "") + (result.stdout or "")).strip()
                except Exception as exc:
                    code, output = 1, str(exc)

    if code != 0:
        lowered = output.lower()
        if _is_permission_error(output):
            user = os.getenv("USER") or "$USER"
            return False, (
                "Tailscale refused the request because this account is not permitted to "
                f"configure it. Run this once, then retry:\n    sudo tailscale set --operator={user}"
            )
        if "https" in lowered and ("cert" in lowered or "disabled" in lowered or "enable" in lowered):
            return False, f"Tailscale rejected the request: {output.splitlines()[0][:200]}. {_CERT_HINT}"
        if "funnel" in lowered and ("not allowed" in lowered or "attribute" in lowered
                                    or "not enabled" in lowered):
            return False, (
                f"Funnel is not permitted for this tailnet: {output.splitlines()[0][:200]}. "
                "Enable Funnel at https://login.tailscale.com/admin/acls, or use tailnet-only "
                "HTTPS by setting TAILSCALE_HTTPS_MODE=serve."
            )
        return False, f"`tailscale {requested}` failed: {output[:300] or 'no output'}"

    state = tailscale_https_state()
    if not state["ok"]:
        return False, f"Command succeeded but HTTPS is still not active: {state['detail']}"

    url = state["url"] or "your tailnet HTTPS address"
    prefix = (" ".join(notes) + " ") if notes else ""
    return True, f"{prefix}HTTPS enabled via Tailscale {state['mode']}. Dashboard: {url}"


def disable_tailscale_https() -> tuple[bool, str]:
    """Tear down the Tailscale serve/funnel config for this node."""
    code, stdout, stderr = _run_tailscale(["serve", "reset"], timeout=30)
    if code != 0:
        return False, f"`tailscale serve reset` failed: {_tailscale_output(code, stdout, stderr)[:250]}"
    return True, "Tailscale serve configuration cleared."


def check_venv():
    if sys.platform == "win32":
        pip_path = os.path.join(VENV_DIR, "Scripts", "pip.exe")
    else:
        pip_path = os.path.join(VENV_DIR, "bin", "pip")
    if not os.path.isdir(VENV_DIR):
        return False, "not created"
    if not os.path.isfile(pip_path):
        return False, "incomplete"
    return True, "ready"


def check_credentials():
    if not os.path.isfile(CREDS_FILE):
        return False, "not configured"
    with open(CREDS_FILE, "r") as f:
        content = f.read()
    has_user = any(line.startswith("USERNAME=") for line in content.splitlines())
    has_hash = any(line.startswith("PASSWORD_HASH=") for line in content.splitlines())
    has_plain = any(line.startswith("PASSWORD=") for line in content.splitlines())
    if has_user and (has_hash or has_plain):
        return True, "configured"
    return False, "incomplete"


def render_template(name, **kwargs):
    path = os.path.join(WEB_DIR, name)
    with open(path, "r") as f:
        html_content = f.read()
    for key, value in kwargs.items():
        html_content = html_content.replace("{{" + key + "}}", html.escape(str(value)))
    return html_content


def require_auth(handler):
    async def middleware(request):
        token = request.cookies.get(SESSION_COOKIE)
        if not validate_session(token):
            return web.Response(
                status=401,
                content_type="application/json",
                text='{"error": "unauthorized"}'
            )
        return await handler(request)
    return middleware


def _get_web_chat_lock(user_id: int) -> asyncio.Lock:
    return core.get_user_run_lock(user_id)


def _add_web_late_event(user_id: int, event: dict) -> None:
    queue = web_late_events.setdefault(user_id, [])
    # Time-based, so ids keep growing across restarts.
    last_id = queue[-1]["id"] if queue else 0
    queue.append({**event, "id": max(last_id + 1, time.time_ns() // 1_000_000)})
    del queue[:-MAX_WEB_LATE_EVENTS]


def _get_web_user_id(request) -> int:
    token = request.cookies.get(SESSION_COOKIE, "")
    session = sessions.get(token, {})
    username = str(session.get("username", "dashboard")).strip().lower() or "dashboard"
    digest = zlib.crc32(username.encode("utf-8")) & 0x7FFFFFFF
    return -(digest or 1)


def _resolve_image_path(path: str) -> str:
    expanded = os.path.expanduser(path)
    if os.path.isabs(expanded):
        return expanded
    data_candidate = os.path.join(app_paths.data_root(), expanded)
    if os.path.exists(data_candidate):
        return data_candidate
    return os.path.join(SCRIPT_DIR, expanded)


def _sanitize_upload_filename(filename: str) -> str:
    raw = os.path.basename(str(filename or "upload.bin").strip())
    if not raw:
        raw = "upload.bin"
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", raw)
    return safe[:120] if safe else "upload.bin"


def _sanitize_text_field(value: str, *, fallback: str = "", max_len: int = 160) -> str:
    cleaned = re.sub(r"\s+", " ", str(value or "").strip())
    if max_len > 0:
        cleaned = cleaned[:max_len]
    return cleaned or fallback


def _load_builtin_community_content(item: dict) -> bytes:
    rel_path = str(item.get("resource_rel_path", "")).strip()
    if rel_path:
        try:
            base = os.path.realpath(SCRIPT_DIR)
            candidate = os.path.realpath(os.path.join(base, rel_path))
            if candidate != base and candidate.startswith(base + os.sep) and os.path.isfile(candidate):
                with open(candidate, "rb") as f:
                    payload = f.read()
                if payload:
                    return payload
        except Exception:
            pass

    fallback_text = str(item.get("fallback_text", ""))
    return fallback_text.encode("utf-8")


def _resolve_builtin_community_item(item_id: str) -> tuple[dict, bytes] | None:
    raw_item = _COMMUNITY_BUILTIN_ITEMS.get(item_id)
    if not isinstance(raw_item, dict):
        return None

    item = dict(raw_item)
    payload = _load_builtin_community_content(item)
    item["file_name"] = _sanitize_upload_filename(item.get("file_name", "download.bin"))
    item["mime"] = _sanitize_text_field(
        item.get("mime", "application/octet-stream"),
        fallback="application/octet-stream",
        max_len=120,
    )
    item["size_bytes"] = len(payload)
    item["downloads"] = max(0, int(item.get("downloads", 0) or 0))
    return item, payload


def _community_builtin_public_entries() -> list[dict]:
    entries: list[dict] = []
    for item_id in _COMMUNITY_BUILTIN_ITEMS.keys():
        resolved = _resolve_builtin_community_item(item_id)
        if resolved is None:
            continue
        item, _payload = resolved
        entries.append(_community_public_entry(item))
    return entries


def _json_from_bytes(payload: bytes) -> object | None:
    if not isinstance(payload, (bytes, bytearray)) or not payload:
        return None

    raw = bytes(payload)
    for encoding in ("utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"):
        try:
            text = raw.decode(encoding)
        except Exception:
            continue
        try:
            return json.loads(text)
        except Exception:
            continue
    return None


def _looks_like_openclaw_manifest(payload: object) -> bool:
    if isinstance(payload, dict):
        keys = {str(key).strip().lower() for key in payload.keys()}
        if keys & _OPENCLAW_COMPAT_KEYS:
            return True

        payload_type = str(payload.get("type", "")).strip().lower()
        if "openclaw" in payload_type:
            return True

        has_tool_shape = (
            any(key in keys for key in {"command", "command_template", "cmd", "script", "shell"})
            and any(key in keys for key in {"name", "id", "tool_name", "title"})
        )
        if has_tool_shape:
            return True

        has_skill_shape = (
            any(key in keys for key in {"prompt", "instructions", "content", "text", "guide"})
            and any(key in keys for key in {"name", "id", "title", "skill_name"})
        )
        if has_skill_shape:
            return True

        return False

    if isinstance(payload, list):
        for item in payload[:3]:
            if _looks_like_openclaw_manifest(item):
                return True

    return False


def _collect_openclaw_manifest_candidates(file_name: str, content: bytes) -> list[tuple[str, object]]:
    candidates: list[tuple[str, object]] = []
    lower_name = str(file_name or "").strip().lower()

    if lower_name.endswith(".json"):
        parsed = _json_from_bytes(content)
        if parsed is not None:
            candidates.append((file_name, parsed))
        return candidates

    if not lower_name.endswith(".zip"):
        return candidates

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            scanned = 0
            for info in archive.infolist():
                scanned += 1
                if scanned > _OPENCLAW_ZIP_SCAN_LIMIT:
                    break

                if info.is_dir():
                    continue

                member_name = str(info.filename or "")
                member_lower = member_name.lower()
                if not member_lower.endswith(".json"):
                    continue
                if info.file_size <= 0 or info.file_size > _OPENCLAW_ZIP_JSON_SIZE_LIMIT:
                    continue

                try:
                    member_payload = archive.read(info)
                except Exception:
                    continue

                parsed = _json_from_bytes(member_payload)
                if parsed is None:
                    continue

                candidates.append((member_name, parsed))
    except Exception:
        return []

    return candidates


def _normalize_openclaw_identifier(value: str, *, prefix: str) -> str:
    raw = re.sub(r"[^a-z0-9_]+", "_", str(value or "").strip().lower())
    raw = re.sub(r"_+", "_", raw).strip("_")
    if not raw:
        raw = prefix
    if not raw[0].isalpha():
        raw = f"{prefix}_{raw}"
    raw = re.sub(r"[^a-z0-9_]", "_", raw)
    raw = re.sub(r"_+", "_", raw).strip("_")
    if len(raw) < 3:
        raw = (raw + "_" + prefix)[:63]
    return raw[:63]


def _normalize_openclaw_param_name(value: str) -> str:
    raw = re.sub(r"[^A-Za-z0-9_]+", "_", str(value or "").strip())
    raw = re.sub(r"_+", "_", raw).strip("_")
    if not raw:
        return ""
    if not re.match(r"^[A-Za-z_]", raw):
        raw = f"arg_{raw}"
    return raw[:64]


def _append_openclaw_candidate(candidates: list[dict], seen_ids: set[int], value: object) -> None:
    if not isinstance(value, dict):
        return
    marker = id(value)
    if marker in seen_ids:
        return
    seen_ids.add(marker)
    candidates.append(value)


def _extract_openclaw_tools(payload: object) -> list[dict]:
    candidates: list[dict] = []
    seen_ids: set[int] = set()

    if isinstance(payload, dict):
        for key in ("tools", "tool_defs", "toolset", "actions"):
            value = payload.get(key)
            if isinstance(value, list):
                for item in value:
                    _append_openclaw_candidate(candidates, seen_ids, item)

        _append_openclaw_candidate(candidates, seen_ids, payload.get("tool"))

        keys = {str(key).strip().lower() for key in payload.keys()}
        if (
            any(key in keys for key in {"command", "command_template", "cmd", "script", "shell"})
            and any(key in keys for key in {"name", "id", "tool_name", "title"})
        ):
            _append_openclaw_candidate(candidates, seen_ids, payload)

    elif isinstance(payload, list):
        for item in payload:
            _append_openclaw_candidate(candidates, seen_ids, item)

    return candidates


def _extract_openclaw_skills(payload: object) -> list[dict]:
    candidates: list[dict] = []
    seen_ids: set[int] = set()

    if isinstance(payload, dict):
        for key in ("skills", "skill_defs", "prompts"):
            value = payload.get(key)
            if isinstance(value, list):
                for item in value:
                    _append_openclaw_candidate(candidates, seen_ids, item)

        _append_openclaw_candidate(candidates, seen_ids, payload.get("skill"))

        keys = {str(key).strip().lower() for key in payload.keys()}
        if (
            any(key in keys for key in {"prompt", "instructions", "content", "text", "guide"})
            and any(key in keys for key in {"name", "id", "title", "skill_name"})
        ):
            _append_openclaw_candidate(candidates, seen_ids, payload)

    elif isinstance(payload, list):
        for item in payload:
            _append_openclaw_candidate(candidates, seen_ids, item)

    return candidates


def _openclaw_command_template(tool: dict) -> str:
    command = (
        tool.get("command_template")
        or tool.get("command")
        or tool.get("cmd")
        or tool.get("script")
        or tool.get("shell")
    )

    if isinstance(command, str):
        return command.strip()

    if isinstance(command, list):
        parts = [str(part).strip() for part in command if str(part).strip()]
        return " ".join(parts).strip()

    if isinstance(command, dict):
        nested = command.get("command") or command.get("cmd") or command.get("script")
        if isinstance(nested, str):
            return nested.strip()

    return ""


def _openclaw_parameter_spec(tool: dict) -> tuple[dict, list[str]]:
    source = tool.get("parameters")
    if source is None:
        source = tool.get("args")
    if source is None:
        source = tool.get("input_schema")

    properties: dict = {}
    required: list[str] = []

    if isinstance(source, dict):
        schema_props = source.get("properties") if isinstance(source.get("properties"), dict) else None
        raw_props = schema_props if schema_props is not None else source
        raw_required = source.get("required") if isinstance(source.get("required"), list) else []

        for raw_name, descriptor in raw_props.items():
            if schema_props is None and raw_name in {"type", "properties", "required", "additionalProperties"}:
                continue

            param_name = _normalize_openclaw_param_name(raw_name)
            if not param_name:
                continue

            if isinstance(descriptor, dict):
                param_type = str(descriptor.get("type", "string")).strip().lower() or "string"
                if param_type not in {"string", "number", "integer", "boolean"}:
                    param_type = "string"
                prop = {"type": param_type}
                desc = str(descriptor.get("description", "")).strip()
                if desc:
                    prop["description"] = desc
                properties[param_name] = prop
            elif isinstance(descriptor, str):
                text = descriptor.strip()
                if text:
                    properties[param_name] = text
                else:
                    properties[param_name] = {"type": "string"}
            else:
                properties[param_name] = {"type": "string"}

        for raw_req in raw_required:
            param_name = _normalize_openclaw_param_name(raw_req)
            if param_name and param_name in properties and param_name not in required:
                required.append(param_name)

    elif isinstance(source, list):
        for raw_name in source:
            param_name = _normalize_openclaw_param_name(raw_name)
            if not param_name:
                continue
            if param_name not in properties:
                properties[param_name] = {"type": "string"}

    tool_level_required = tool.get("required")
    if isinstance(tool_level_required, list):
        for raw_req in tool_level_required:
            param_name = _normalize_openclaw_param_name(raw_req)
            if param_name and param_name in properties and param_name not in required:
                required.append(param_name)

    return properties, required


def _openclaw_skill_content(skill: dict) -> str:
    for key in ("content", "prompt", "instructions", "text", "guide"):
        value = skill.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    messages = skill.get("messages")
    if isinstance(messages, list):
        lines: list[str] = []
        for item in messages[:30]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role", "message")).strip() or "message"
            text = str(item.get("content", "")).strip()
            if not text:
                continue
            lines.append(f"- {role}: {text}")
        if lines:
            return "\n".join(lines)

    return ""


def _import_openclaw_compatibility(file_name: str, content: bytes) -> dict:
    report = {
        "detected": False,
        "manifest_sources": [],
        "tools_imported": 0,
        "skills_imported": 0,
        "tool_names": [],
        "skill_docs": [],
        "errors": [],
    }

    candidates = _collect_openclaw_manifest_candidates(file_name, content)
    if not candidates:
        return report

    docs_dir = app_paths.dynamic_tools_docs_dir()
    os.makedirs(docs_dir, exist_ok=True)

    for source_name, payload in candidates:
        if not _looks_like_openclaw_manifest(payload):
            continue

        report["detected"] = True
        report["manifest_sources"].append(source_name)

        tool_candidates = _extract_openclaw_tools(payload)[:_OPENCLAW_MAX_IMPORT_ITEMS]
        skill_candidates = _extract_openclaw_skills(payload)[:_OPENCLAW_MAX_IMPORT_ITEMS]

        for idx, tool in enumerate(tool_candidates, start=1):
            raw_name = (
                tool.get("name")
                or tool.get("tool_name")
                or tool.get("id")
                or tool.get("title")
                or f"openclaw_tool_{idx}"
            )
            tool_name = _normalize_openclaw_identifier(raw_name, prefix="openclaw_tool")
            description = str(
                tool.get("description")
                or tool.get("summary")
                or f"Imported from OpenClaw package ({source_name})."
            ).strip()
            command_template = _openclaw_command_template(tool)

            if not command_template:
                report["errors"].append(f"Skipped OpenClaw tool '{tool_name}' (missing command template)")
                continue

            parameters, required = _openclaw_parameter_spec(tool)
            timeout = tool.get("timeout", 60)
            guide = str(tool.get("guide") or tool.get("instructions") or "").strip()

            create_result = dynamic_tools.create_tool(
                name=tool_name,
                description=description,
                command_template=command_template,
                parameters=parameters,
                required=required,
                timeout=timeout,
                guide=guide,
                overwrite=True,
            )

            if not create_result.get("ok"):
                fallback_name = _normalize_openclaw_identifier(
                    f"openclaw_{tool_name}_{idx}",
                    prefix="openclaw_tool",
                )
                if fallback_name != tool_name:
                    create_result = dynamic_tools.create_tool(
                        name=fallback_name,
                        description=description,
                        command_template=command_template,
                        parameters=parameters,
                        required=required,
                        timeout=timeout,
                        guide=guide,
                        overwrite=True,
                    )

            if create_result.get("ok"):
                resolved_name = str(create_result.get("tool", {}).get("name", tool_name)).strip() or tool_name
                if resolved_name not in report["tool_names"]:
                    report["tool_names"].append(resolved_name)
            else:
                err = str(create_result.get("error", "unknown error")).strip() or "unknown error"
                report["errors"].append(f"Failed to import OpenClaw tool '{tool_name}': {err}")

        for idx, skill in enumerate(skill_candidates, start=1):
            raw_name = (
                skill.get("name")
                or skill.get("skill_name")
                or skill.get("id")
                or skill.get("title")
                or f"openclaw_skill_{idx}"
            )
            doc_name = _normalize_openclaw_identifier(raw_name, prefix="openclaw_skill")
            doc_path = os.path.join(docs_dir, f"{doc_name}.md")

            title = str(skill.get("title") or skill.get("name") or doc_name).strip() or doc_name
            description = str(skill.get("description") or skill.get("summary") or "").strip()
            content_text = _openclaw_skill_content(skill)

            if not content_text and not description:
                report["errors"].append(f"Skipped OpenClaw skill '{doc_name}' (no content)")
                continue

            lines = [
                f"# {title}",
                "",
                "Imported from OpenClaw compatibility package.",
            ]
            if description:
                lines.extend(["", description])
            if content_text:
                lines.extend(["", "## Instructions", content_text])

            try:
                with open(doc_path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines).rstrip() + "\n")
                if doc_name not in report["skill_docs"]:
                    report["skill_docs"].append(doc_name)
            except Exception as exc:
                report["errors"].append(f"Failed to import OpenClaw skill '{doc_name}': {exc}")

    report["tools_imported"] = len(report["tool_names"])
    report["skills_imported"] = len(report["skill_docs"])
    return report


def _parse_markdown_frontmatter(content: str) -> dict | None:
    """Parse YAML frontmatter from markdown content."""
    content = content.strip()
    if not content.startswith("---"):
        return None
    end = content.find("---", 3)
    if end == -1:
        return None
    frontmatter_text = content[3:end].strip()
    if not frontmatter_text:
        return None

    result = {}
    for line in frontmatter_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if value.startswith(("'", '"')) and value.endswith(value[0]):
            value = value[1:-1]
        result[key] = value

    return result if result else None


def _install_skill_as_tool(file_name: str, content: str) -> dict:
    """Install a markdown skill as a dynamic tool if it has valid frontmatter."""
    result = {"registered": False, "tool_name": "", "error": ""}

    frontmatter = _parse_markdown_frontmatter(content)
    if not frontmatter:
        result["error"] = "No valid YAML frontmatter found."
        return result

    name = frontmatter.get("name", "").strip()
    if not name:
        result["error"] = "Frontmatter missing 'name' field."
        return result

    tool_name = _normalize_openclaw_identifier(name, prefix="skill")
    description = frontmatter.get("description", "").strip()
    if not description:
        description = f"Skill installed from Claistore: {name}"

    command_template = frontmatter.get("command", "").strip()
    if not command_template:
        command_template = f"echo 'Skill {name} executed with args: {{args}}'"

    parameters = {}
    required = []
    params_text = frontmatter.get("parameters", "").strip()
    if params_text:
        for param in params_text.split(","):
            param = param.strip()
            if not param:
                continue
            param_name = param.split(":")[0].strip() if ":" in param else param
            if param_name:
                parameters[param_name] = {"type": "string", "description": param_name}

    try:
        create_result = dynamic_tools.create_tool(
            name=tool_name,
            description=description,
            command_template=command_template,
            parameters=parameters if parameters else None,
            required=required if required else None,
            timeout=30,
            guide=content,
            overwrite=True,
        )
        if create_result.get("ok"):
            result["registered"] = True
            result["tool_name"] = tool_name
        else:
            result["error"] = create_result.get("error", "Unknown error")
    except Exception as exc:
        result["error"] = str(exc)

    return result


def _community_public_entry(item: dict) -> dict:
    item_id = str(item.get("id", "")).strip()
    return {
        "id": item_id,
        "name": str(item.get("name", "")),
        "kind": str(item.get("kind", "tool")),
        "description": str(item.get("description", "")),
        "author": str(item.get("author", "")),
        "file_name": str(item.get("file_name", "download.bin")),
        "size_bytes": int(item.get("size_bytes", 0) or 0),
        "mime": str(item.get("mime", "application/octet-stream")),
        "uploaded_at": str(item.get("uploaded_at", "")),
        "downloads": int(item.get("downloads", 0) or 0),
        "download_url": f"/api/community/download/{item_id}",
        "install_url": f"/api/community/install/{item_id}",
    }


def _normalize_community_entry(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None

    item_id = _sanitize_text_field(raw.get("id", ""), max_len=64)
    if not item_id:
        return None

    stored_name = _sanitize_upload_filename(raw.get("stored_name", ""))
    if not stored_name:
        return None

    return {
        "id": item_id,
        "name": _sanitize_text_field(raw.get("name", "Untitled Tool"), fallback="Untitled Tool", max_len=120),
        "kind": _sanitize_text_field(raw.get("kind", "tool"), fallback="tool", max_len=24).lower(),
        "description": _sanitize_text_field(raw.get("description", ""), max_len=360),
        "author": _sanitize_text_field(raw.get("author", ""), max_len=120),
        "uploader": _sanitize_text_field(raw.get("uploader", ""), max_len=120),
        "file_name": _sanitize_upload_filename(raw.get("file_name", stored_name)),
        "stored_name": stored_name,
        "size_bytes": max(0, int(raw.get("size_bytes", 0) or 0)),
        "mime": _sanitize_text_field(raw.get("mime", "application/octet-stream"), fallback="application/octet-stream", max_len=120),
        "uploaded_at": _sanitize_text_field(raw.get("uploaded_at", ""), max_len=48),
        "downloads": max(0, int(raw.get("downloads", 0) or 0)),
    }


def _read_community_index() -> list[dict]:
    if not os.path.isfile(COMMUNITY_HUB_INDEX_FILE):
        return []

    try:
        with open(COMMUNITY_HUB_INDEX_FILE, "r") as f:
            payload = json.load(f)
    except Exception:
        return []

    if not isinstance(payload, list):
        return []

    items: list[dict] = []
    for raw in payload:
        normalized = _normalize_community_entry(raw)
        if normalized is not None:
            items.append(normalized)
    return items


def _write_community_index(items: list[dict]) -> None:
    os.makedirs(COMMUNITY_HUB_DIR, exist_ok=True)
    with open(COMMUNITY_HUB_INDEX_FILE, "w") as f:
        json.dump(items, f, indent=2)


# Claistore functions are now in claistore.py module
from claistore import (
    is_configured as claistore_is_configured,
    fetch_index as claistore_fetch_index,
    publish_skill as claistore_publish_skill,
    read_skill_file as claistore_read_skill_file,
    test_connection as claistore_test_connection,
)


def _community_file_path(stored_name: str) -> str:
    safe_name = _sanitize_upload_filename(stored_name)
    if not safe_name:
        raise ValueError("invalid file name")

    base = os.path.realpath(COMMUNITY_HUB_PACKAGES_DIR)
    candidate = os.path.realpath(os.path.join(base, safe_name))
    if candidate == base or not candidate.startswith(base + os.sep):
        raise ValueError("invalid file path")
    return candidate


def _decode_data_url(data_url: str) -> tuple[str, bytes]:
    if not isinstance(data_url, str) or not data_url.startswith("data:"):
        raise ValueError("attachment must include a valid data_url")

    if "," not in data_url:
        raise ValueError("invalid data_url format")

    header, encoded = data_url.split(",", 1)
    mime = "application/octet-stream"

    if ";" in header:
        mime = header[5:].split(";", 1)[0] or mime

    if not header.endswith(";base64"):
        raise ValueError("attachment data_url must be base64 encoded")

    try:
        content = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise ValueError(f"invalid base64 attachment payload: {exc}")

    return mime, content


def _save_web_upload(attachment: dict) -> dict:
    if not isinstance(attachment, dict):
        return {"error": "attachment must be an object"}

    name = _sanitize_upload_filename(str(attachment.get("name", "upload.bin")))
    data_url = attachment.get("data_url", "")

    try:
        mime, content = _decode_data_url(str(data_url))
    except ValueError as exc:
        return {"error": str(exc)}

    size = len(content)
    if size <= 0:
        return {"error": "attachment is empty"}
    if size > WEB_CHAT_MAX_UPLOAD_BYTES:
        return {
            "error": (
                f"attachment too large ({size} bytes). "
                f"Limit is {WEB_CHAT_MAX_UPLOAD_BYTES} bytes"
            )
        }

    os.makedirs(WEB_UPLOAD_DIR, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    token = secrets.token_hex(4)
    stored_name = f"{stamp}_{token}_{name}"
    saved_path = os.path.join(WEB_UPLOAD_DIR, stored_name)

    with open(saved_path, "wb") as f:
        f.write(content)

    relative_path = os.path.relpath(saved_path, app_paths.data_root()).replace("\\", "/")
    return {
        "name": name,
        "path": saved_path,
        "relative_path": relative_path,
        "mime": mime,
        "bytes": size,
        "is_image": mime.startswith("image/"),
    }


def _to_image_event(photo_path: str, caption: str = "", message: str = "") -> dict:
    resolved = _resolve_image_path(str(photo_path or ""))
    event = {
        "type": "image",
        "text": str(caption or message or "").strip(),
        "path": resolved,
    }

    if not os.path.isfile(resolved):
        event["warning"] = "image_not_found"
        return event

    try:
        size = os.path.getsize(resolved)
        event["bytes"] = size
        if size > WEB_CHAT_MAX_INLINE_IMAGE_BYTES:
            event["warning"] = "image_too_large_for_inline_preview"
            return event

        mime, _ = mimetypes.guess_type(resolved)
        mime = mime or "image/png"
        with open(resolved, "rb") as f:
            encoded = base64.b64encode(f.read()).decode("ascii")
        event["data_url"] = f"data:{mime};base64,{encoded}"
        return event
    except Exception:
        event["warning"] = "image_read_failed"
        return event


def _build_web_send_func(add_event):
    async def send_func(message: str = "", voice: bool = False, photo_path: str | None = None, document_path: str | None = None, caption: str = "") -> None:
        text = str(message or "")
        if document_path:
            resolved = _resolve_image_path(str(document_path or ""))
            add_event({"type": "document", "text": str(caption or message or "").strip(), "path": resolved})
            return
        if photo_path:
            add_event(_to_image_event(str(photo_path), str(caption or ""), text))
            return
        if voice:
            add_event({"type": "voice", "text": text})
            return
        if text.strip():
            add_event({"type": "text", "text": text})

    return send_func


def _handle_web_model_command(user_id: int, text: str) -> list[dict] | None:
    normalized = text.strip()
    if normalized == "/help":
        return [{"type": "text", "text": HELP_TEXT}]
    if normalized == "/model":
        current = db.get_model(user_id)
        models = model_router.list_provider_models()
        return [{
            "type": "text",
            "text": "Current model: " + current + "\nAvailable models:\n- " + "\n- ".join(models),
        }]

    if normalized.startswith("/model "):
        requested = normalized.split(" ", 1)[1].strip()
        models = model_router.list_provider_models()
        if requested not in models:
            return [{"type": "error", "text": f"Unknown model: {requested}"}]
        db.set_model(user_id, requested)
        return [{"type": "text", "text": f"Model set to {requested}"}]

    if normalized == "/raid":
        enabled = db.set_raid_mode(user_id, not db.get_raid_mode(user_id))
        return [{"type": "text", "text": raid_status_text(enabled)}]

    return None


def raid_status_text(enabled: bool) -> str:
    if enabled:
        return (
            "RAID MODE ON. Subagent limits lifted — the orchestrator will build a "
            "specialized swarm (up to 100 background agents) for large tasks. "
            "Warning: token heavy. Toggle again with /raid."
        )
    return "RAID MODE OFF. Back to normal limits. Toggle again with /raid."


async def handle_root(request):
    # First-time: no credentials exist -> signup
    if not has_credentials():
        return web.HTTPFound("/signup")

    # Logged in -> dashboard (or onboarding if not set up)
    token = request.cookies.get(SESSION_COOKIE)
    if validate_session(token):
        if needs_onboarding():
            return web.HTTPFound("/onboarding")
        # Go through _serve_auth_page so the CSRF token is substituted and its
        # cookie set; rendering directly left a literal "{{CSRF_TOKEN}}" in the
        # page and broke POSTs made from the dashboard served at "/".
        return _serve_auth_page(request, "dashboard.html")

    # Not logged in -> login page
    cleanup_csrf()
    csrf = generate_csrf()
    response = web.Response(
        text=render_template("login.html", BOT_NAME=BOT_NAME, CSRF_TOKEN=csrf),
        content_type="text/html",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=CSRF_MAX_AGE,
        httponly=True,
        secure=_is_secure(request),
        samesite="Strict",
        path="/",
    )
    return response


async def handle_signup(request):
    """First-time signup page - only available when no credentials exist."""
    if has_credentials():
        return web.HTTPFound("/")
    return web.Response(
        text=render_template(
            "signup.html",
            BOT_NAME=BOT_NAME,
            MIN_PASSWORD_LENGTH=MIN_DASHBOARD_PASSWORD_LENGTH,
        ),
        content_type="text/html",
    )


async def handle_api_signup(request):
    """Create admin credentials for the first time."""
    if has_credentials():
        return web.json_response({"error": "Account already exists. Use login."}, status=400)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))

    if not username:
        return web.json_response({"error": "Username is required."}, status=400)

    password_ok, password_error = validate_dashboard_password(password)
    if not password_ok:
        return web.json_response({"error": password_error}, status=400)

    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    with open(CREDS_FILE, "w") as f:
        f.write(f"USERNAME={username}\n")
        f.write(f"PASSWORD_HASH={hashed}\n")
    if sys.platform != "win32":
        os.chmod(CREDS_FILE, 0o600)

    ip = get_client_ip(request)
    security_logger.info(f"ACCOUNT_CREATED ip={ip} username={username}")

    # Auto-login after signup
    session_token = create_session(username)
    response = web.json_response({"ok": True})
    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=_is_secure(request),
        samesite="Strict",
        path="/",
    )
    return response


async def handle_onboarding(request):
    """Onboarding wizard - needs auth."""
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.HTTPFound("/")
    return _serve_auth_page(request, "onboarding.html")


@require_auth
async def handle_api_onboarding_telegram(request):
    """Save Telegram token and bot name during onboarding."""
    global BOT_NAME

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    token = str(body.get("token", "")).strip()
    bot_name = str(body.get("bot_name", "")).strip() or "Clai-TALOS"

    if not token:
        return web.json_response({"error": "Bot token is required."}, status=400)

    env_vars = _read_env_file()
    env_vars["TELEGRAM_BOT_TOKEN"] = token
    env_vars["BOT_NAME"] = bot_name

    _write_env_file(env_vars)

    load_dotenv(dotenv_path=ENV_FILE, override=True)
    BOT_NAME = bot_name

    start_result = await _start_telegram_runtime(token)
    if not start_result.get("ok"):
        detail = str(start_result.get("error", "Unknown startup error"))
        return web.json_response(
            {
                "error": f"Token saved, but Telegram failed to start: {detail}",
            },
            status=400,
        )

    return web.json_response({"ok": True, "telegram": start_result})


@require_auth
async def handle_api_onboarding_tailscale(request):
    """Check Tailscale status and, once connected, turn HTTPS on automatically.

    This step used to only report status, which is why every install stayed on
    plain HTTP: nothing ever ran `tailscale serve`.
    """
    installed = bool(_resolve_tailscale_bin())
    connected = False
    hostname = ""
    https_ok = False
    https_detail = ""
    https_mode = "none"

    if installed:
        ts_ok, _ = check_tailscale()
        connected = ts_ok
        if connected:
            hostname = get_tailscale_hostname() or ""

            state = await asyncio.to_thread(tailscale_https_state)
            https_ok, https_detail, https_mode = state["ok"], state["detail"], state["mode"]

            if not state["ok"] and not state["configured"] and TAILSCALE_HTTPS_MODE != "off":
                enabled, message = await asyncio.to_thread(enable_tailscale_https)
                state = await asyncio.to_thread(tailscale_https_state)
                https_ok, https_mode = state["ok"], state["mode"]
                https_detail = state["detail"] if state["ok"] else message

    return web.json_response({
        "installed": installed,
        "connected": connected,
        "hostname": hostname,
        "https": https_ok,
        "https_mode": https_mode,
        "https_detail": https_detail,
        "url": f"https://{hostname}" if (https_ok and hostname) else "",
    })


@require_auth
async def handle_api_onboarding_model(request):
    """Save model provider, API key, and model selection during onboarding."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    provider = str(body.get("provider", "")).strip()
    api_key = str(body.get("api_key", "")).strip()
    main_model = str(body.get("main_model", "")).strip()
    image_model = str(body.get("image_model", "")).strip()
    vision_provider = str(body.get("vision_provider", "")).strip()
    vision_api_key = str(body.get("vision_api_key", "")).strip()

    if not provider or not api_key:
        return web.json_response({"error": "Provider and API key are required."}, status=400)

    env_key_map = PROVIDER_ENV_KEYS

    env_key = env_key_map.get(provider)
    if not env_key:
        return web.json_response({"error": "Unknown provider."}, status=400)

    env_vars = _read_env_file()
    env_vars[env_key] = api_key
    if main_model:
        env_vars["MAIN_MODEL"] = main_model
    if image_model:
        env_vars["IMAGE_MODEL"] = image_model

    if vision_provider and vision_api_key:
        vision_env_key = env_key_map.get(vision_provider)
        if vision_env_key:
            env_vars[vision_env_key] = vision_api_key

    _write_env_vars(env_vars)
    if main_model:
        try:
            db.set_model_for_all(main_model)
        except Exception:
            logger.exception("Could not sync main model to user settings")
    AI.reload_clients()

    return web.json_response({"ok": True})


@require_auth
async def handle_api_onboarding_gemini(request):
    """Legacy onboarding hook: save a Gemini key (used for Gemini chat models)."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    api_key = str(body.get("api_key", "")).strip()
    if not api_key:
        return web.json_response({"ok": True})

    env_vars = _read_env_file()
    env_vars["GEMINI_API_KEY"] = api_key

    _write_env_file(env_vars)

    load_dotenv(dotenv_path=ENV_FILE, override=True)
    return web.json_response({"ok": True})


async def _himalaya_binary_is_usable(bin_path: str) -> bool:
    """True only if this binary reports a version email_tools can actually drive.

    A binary that merely runs is not good enough: the 1.3+ CLI rework renamed
    the flags and subcommands email_tools builds, so an unpinned `latest`
    install runs fine and fails on every real command.
    """
    if not os.path.isfile(bin_path):
        return False
    try:
        proc = await asyncio.create_subprocess_exec(
            bin_path, "--version",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=10)
    except Exception:
        return False
    if proc.returncode != 0:
        return False
    text = (stdout_b or b"").decode(errors="replace") + (stderr_b or b"").decode(errors="replace")
    return email_tools._version_supported(email_tools._parse_version(text))


async def _download_himalaya(force: bool = False) -> str | None:
    import platform as _platform
    import tarfile
    import urllib.request

    system = _platform.system().lower()
    machine = _platform.machine().lower()

    arch_map = {
        "x86_64": "x86_64", "amd64": "x86_64",
        "aarch64": "aarch64", "arm64": "aarch64",
        "armv7l": "armv7l", "armv6l": "armv6l",
        "i686": "i686",
    }
    os_map = {
        "linux": "linux",
        "darwin": "darwin",
        "windows": "windows",
    }

    arch = arch_map.get(machine)
    os_name = os_map.get(system)

    if not arch or not os_name:
        return None

    asset_name = f"himalaya.{arch}-{os_name}.tgz"
    # PINNED. This used to be `releases/latest`, which installed whichever CLI
    # generation upstream had published that day — email_tools targets 1.2.x and
    # broke silently the moment 1.3 shipped.
    version_tag = f"v{email_tools.HIMALAYA_TARGET_VERSION}"
    download_url = f"https://github.com/pimalaya/himalaya/releases/download/{version_tag}/{asset_name}"

    bin_dir = app_paths.bin_dir()
    os.makedirs(bin_dir, exist_ok=True)
    bin_path = os.path.join(bin_dir, "himalaya" if os_name != "windows" else "himalaya.exe")
    tgz_path = bin_path + ".tgz"

    if os.path.isfile(bin_path) and not force:
        if await _himalaya_binary_is_usable(bin_path):
            return bin_path
        # Present but the wrong generation — drop it so the pinned build installs
        # over the top rather than being skipped by the "already there" check.
        try:
            os.remove(bin_path)
        except OSError:
            pass

    downloaded = False
    curl_bin = shutil.which("curl")
    if curl_bin:
        try:
            proc = await asyncio.create_subprocess_exec(
                curl_bin, "-fsSL", "--connect-timeout", "15", "-o", tgz_path, download_url,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.wait_for(proc.communicate(), timeout=120)
            downloaded = proc.returncode == 0
        except Exception:
            downloaded = False

    if not downloaded:
        def _download_with_urllib() -> None:
            req = urllib.request.Request(
                download_url,
                headers={"User-Agent": "Clai-TALOS/1.0"},
            )
            with urllib.request.urlopen(req, timeout=30) as src, open(tgz_path, "wb") as dst:
                shutil.copyfileobj(src, dst)

        try:
            await asyncio.wait_for(asyncio.to_thread(_download_with_urllib), timeout=120)
            downloaded = True
        except Exception:
            downloaded = False

    if not downloaded:
        return None

    if not os.path.isfile(tgz_path) or os.path.getsize(tgz_path) < 1000:
        if os.path.isfile(tgz_path):
            os.remove(tgz_path)
        return None

    try:
        with tarfile.open(tgz_path, "r:gz") as tf:
            for member in tf.getmembers():
                if member.isfile():
                    member.name = os.path.basename(member.name)
                    try:
                        tf.extract(member, bin_dir, filter="data")
                    except TypeError:
                        tf.extract(member, bin_dir)
                    extracted = os.path.join(bin_dir, member.name)
                    os.chmod(extracted, 0o755)
                    if os.path.isfile(extracted):
                        os.rename(extracted, bin_path)
                        break
    except Exception:
        return None
    finally:
        if os.path.isfile(tgz_path):
            os.remove(tgz_path)

    if os.path.isfile(bin_path):
        # Never hand back a binary of the wrong generation — callers treat a
        # non-None return as "email can work now".
        if await _himalaya_binary_is_usable(bin_path):
            return bin_path
        return None

    return None


@require_auth
async def handle_api_onboarding_email(request):
    """Install Himalaya and configure Gmail account during onboarding."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    email_addr = str(body.get("email", "")).strip()
    app_password = "".join(str(body.get("app_password", "")).split())

    if not email_addr or not app_password:
        return web.json_response({"error": "Email and app password are required."}, status=400)

    if not email_addr.endswith("@gmail.com"):
        return web.json_response({"error": "Only Gmail accounts are supported for automatic setup."}, status=400)

    # A himalaya already on PATH is only acceptable if it is the generation
    # email_tools drives; otherwise fall through to the pinned download.
    himalaya_bin = shutil.which("himalaya")
    if himalaya_bin and not await _himalaya_binary_is_usable(himalaya_bin):
        himalaya_bin = None

    if not himalaya_bin:
        himalaya_bin = await _download_himalaya()
        if not himalaya_bin:
            return web.json_response({
                "error": (
                    f"Failed to install Himalaya {email_tools.HIMALAYA_TARGET_VERSION}. Install it manually "
                    f"from github.com/pimalaya/himalaya/releases/tag/v{email_tools.HIMALAYA_TARGET_VERSION} "
                    "and set HIMALAYA_BIN in Settings."
                )
            }, status=500)

    config_dir = app_paths.himalaya_dir()
    os.makedirs(config_dir, exist_ok=True)
    config_path = os.path.join(config_dir, "config.toml")
    config_cli_path = os.path.relpath(config_path, app_paths.data_root()).replace("\\", "/")

    username = email_addr.split("@")[0]
    account_alias = "gmail"

    safe_email = email_addr.replace('"', '').replace('\\', '')
    safe_username = username.replace('"', '').replace('\\', '')
    safe_password = app_password.replace('"', '').replace('\\', '')

    config_content = f"""[accounts.{account_alias}]
default = true
email = "{safe_email}"
display-name = "{safe_username}"

folder.aliases.sent = "[Gmail]/Sent Mail"

message.send.save-copy = true

[accounts.{account_alias}.backend]
type = "imap"
host = "imap.gmail.com"
port = 993
encryption.type = "tls"
login = "{safe_email}"
auth.type = "password"
auth.raw = "{safe_password}"

[accounts.{account_alias}.message.send.backend]
type = "smtp"
host = "smtp.gmail.com"
port = 465
encryption.type = "tls"
login = "{safe_email}"
auth.type = "password"
auth.raw = "{safe_password}"
"""

    with open(config_path, "w") as f:
        f.write(config_content)
    os.chmod(config_path, 0o600)

    env_vars = _read_env_file()
    env_vars["HIMALAYA_BIN"] = himalaya_bin
    env_vars["HIMALAYA_CONFIG"] = config_cli_path
    env_vars["HIMALAYA_DEFAULT_ACCOUNT"] = account_alias

    _write_env_file(env_vars)

    load_dotenv(dotenv_path=ENV_FILE, override=True)

    # Verify through email_tools itself, not a hand-rolled subprocess. The old
    # check ran a bare `account list` with no `--output` flag — the one Himalaya
    # invocation in the codebase that does not exercise the arguments every real
    # call builds, so it passed happily while all email was broken.
    try:
        email_tools.reset_version_cache()
        verify = await email_tools.execute("list_folders")
        if not verify.get("ok"):
            return web.json_response({
                "error": f"Email verification failed: {str(verify.get('error') or 'unknown error')[:300]}"
            }, status=500)
    except Exception as e:
        return web.json_response({"error": f"Email verification error: {e}"}, status=500)

    return web.json_response({"ok": True, "email": email_addr, "config": config_path})


# ---------------------------------------------------------------------------
# System Check — deterministic diagnostics and repair. No model involved.
# ---------------------------------------------------------------------------

@require_auth_csrf
async def handle_api_stop(request):
    """Emergency stop: cancel every run and agent, whichever channel started it."""
    result = core.stop_all_runs()
    return web.json_response({"ok": True, **result})


@require_auth
async def handle_api_raid_status(request):
    """Current raid mode state, for the panel/dashboard toggle buttons."""
    user_id = _get_web_user_id(request)
    return web.json_response({"ok": True, "raid": db.get_raid_mode(user_id)})


@require_auth_csrf
async def handle_api_raid_toggle(request):
    """Toggle raid mode: lifts subagent limits and primes swarm orchestration."""
    user_id = _get_web_user_id(request)
    enabled = db.set_raid_mode(user_id, not db.get_raid_mode(user_id))
    return web.json_response({
        "ok": True,
        "raid": enabled,
        "message": raid_status_text(enabled),
    })


@require_auth
async def handle_api_diagnostics_run(request):
    """Run every check. Read-only: changes nothing."""
    try:
        report = await asyncio.wait_for(diagnostics.run_all(), timeout=180)
    except asyncio.TimeoutError:
        return web.json_response({"error": "Diagnostics timed out after 180s."}, status=504)
    except Exception as e:
        logger.exception("Diagnostics run failed")
        return web.json_response({"error": f"Diagnostics failed: {e}"}, status=500)
    return web.json_response(report)


@require_auth
async def handle_api_diagnostics_repairs(request):
    return web.json_response({"ok": True, "repairs": diagnostics.list_repairs()})


@require_auth_csrf
async def handle_api_diagnostics_repair(request):
    """Apply one repair by id. Destructive repairs require confirm=true."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    repair_id = str(body.get("repair", "")).strip()
    confirm = bool(body.get("confirm", False))
    if not repair_id:
        return web.json_response({"error": "repair id is required"}, status=400)

    try:
        result = await asyncio.wait_for(
            diagnostics.run_repair(repair_id, confirm_destructive=confirm), timeout=300
        )
    except asyncio.TimeoutError:
        return web.json_response({"error": f"Repair '{repair_id}' timed out."}, status=504)
    except Exception as e:
        logger.exception("Repair failed")
        return web.json_response({"error": f"Repair failed: {e}"}, status=500)

    if result.get("needs_confirmation"):
        return web.json_response(result, status=409)
    if not result.get("ok"):
        return web.json_response(result, status=400)

    load_dotenv(dotenv_path=ENV_FILE, override=True)
    return web.json_response(result)


@require_auth_csrf
async def handle_api_diagnostics_autorepair(request):
    """Apply every safe repair for a failing check, then re-run the checks."""
    try:
        body = await request.json()
    except Exception:
        body = {}

    confirm = bool(body.get("confirm_destructive", False))

    try:
        result = await asyncio.wait_for(
            diagnostics.run_auto_repair(confirm_destructive=confirm), timeout=600
        )
    except asyncio.TimeoutError:
        return web.json_response({"error": "Auto-repair timed out."}, status=504)
    except Exception as e:
        logger.exception("Auto-repair failed")
        return web.json_response({"error": f"Auto-repair failed: {e}"}, status=500)

    load_dotenv(dotenv_path=ENV_FILE, override=True)
    return web.json_response(result)


@require_auth
async def handle_api_onboarding_google(request):
    """Save Google API key and OAuth credentials during onboarding."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    api_key = str(body.get("api_key", "")).strip()
    client_id = str(body.get("oauth_client_id", "")).strip()
    client_secret = str(body.get("oauth_client_secret", "")).strip()
    apps_script_url = str(body.get("apps_script_url", "")).strip()

    if not api_key and not client_id:
        return web.json_response({"ok": True})

    env_vars = _read_env_file()
    if api_key:
        env_vars["GOOGLE_API_KEY"] = api_key
    if client_id:
        env_vars["GOOGLE_OAUTH_CLIENT_ID"] = client_id
    if client_secret:
        env_vars["GOOGLE_OAUTH_CLIENT_SECRET"] = client_secret
    if apps_script_url:
        env_vars["GOOGLE_APPS_SCRIPT_URL"] = apps_script_url

    _write_env_file(env_vars)

    load_dotenv(dotenv_path=ENV_FILE, override=True)
    return web.json_response({"ok": True})


@require_auth_csrf
async def handle_api_onboarding_whatsapp(request):
    """Save WhatsApp credentials during onboarding. Supports cloud and personal modes."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    mode = str(body.get("mode", "cloud")).strip().lower()
    env_vars = _read_env_file()

    if mode == "personal":
        env_vars["WHATSAPP_MODE"] = "personal"
        env_vars["WHATSAPP_PERSONAL_ENABLED"] = "true"
        # Disable cloud mode to avoid conflicts
        env_vars["WHATSAPP_ENABLED"] = "false"
    else:
        token = str(body.get("token", "")).strip()
        phone_number_id = str(body.get("phone_number_id", "")).strip()
        verify_token = str(body.get("verify_token", "")).strip()

        if not token or not phone_number_id or not verify_token:
            return web.json_response({"error": "All three WhatsApp fields are required."}, status=400)

        env_vars["WHATSAPP_TOKEN"] = token
        env_vars["WHATSAPP_PHONE_NUMBER_ID"] = phone_number_id
        env_vars["WHATSAPP_VERIFY_TOKEN"] = verify_token
        env_vars["WHATSAPP_ENABLED"] = "true"
        env_vars["WHATSAPP_MODE"] = "cloud"
        env_vars["WHATSAPP_PERSONAL_ENABLED"] = "false"

    _write_env_file(env_vars)

    load_dotenv(dotenv_path=ENV_FILE, override=True)
    return web.json_response({"ok": True})


async def handle_api_onboarding_discord(request):
    """Save Discord bot credentials during onboarding."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    token = str(body.get("token", "")).strip()
    application_id = str(body.get("application_id", "")).strip()

    if not token or not application_id:
        return web.json_response({"error": "Both Discord fields are required."}, status=400)

    env_vars = _read_env_file()
    env_vars["DISCORD_TOKEN"] = token
    env_vars["DISCORD_APPLICATION_ID"] = application_id
    env_vars["DISCORD_ENABLED"] = "true"

    _write_env_file(env_vars)

    load_dotenv(dotenv_path=ENV_FILE, override=True)
    return web.json_response({"ok": True})


async def handle_api_onboarding_bland(request):
    """Save Bland.ai credentials during onboarding."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    api_key = str(body.get("api_key", "")).strip()

    if not api_key:
        return web.json_response({"error": "Bland API key is required."}, status=400)

    env_vars = _read_env_file()
    env_vars["BLAND_API_KEY"] = api_key
    env_vars["BLAND_ENABLED"] = "true"

    _write_env_file(env_vars)

    load_dotenv(dotenv_path=ENV_FILE, override=True)
    return web.json_response({"ok": True})


async def handle_api_talos_hardware(request):
    """Detect hardware capabilities for the TALOS voice agent."""
    import platform
    info = {
        "platform": platform.system(),
        "processor": platform.processor() or platform.machine(),
        "cpu_count": os.cpu_count() or 1,
        "has_cuda": False,
        "has_mps": False,
        "vram_gb": 0,
        "ram_gb": 0,
        "recommended_stt": "tiny.en",
        "recommended_tts": "piper",
        "recommended_llm": "qwen2.5:1.5b",
        "profile": "cpu",
    }

    # RAM
    try:
        import shutil
        total, used, free = shutil.disk_usage("/")
        # Use psutil-like approach via /proc/meminfo on Linux
        if platform.system() == "Linux":
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemTotal"):
                        kb = int(line.split()[1])
                        info["ram_gb"] = round(kb / 1024 / 1024, 1)
                        break
        elif platform.system() == "Darwin":
            import subprocess
            out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
            info["ram_gb"] = round(int(out) / 1024**3, 1)
    except Exception:
        pass

    # GPU detection
    try:
        import torch
        if torch.cuda.is_available():
            info["has_cuda"] = True
            vram = torch.cuda.get_device_properties(0).total_mem / 1024**3
            info["vram_gb"] = round(vram, 1)
            if vram >= 4:
                info["recommended_stt"] = "small.en"
                info["recommended_tts"] = "kokoro"
                info["recommended_llm"] = "qwen2.5:7b"
                info["profile"] = "gpu"
            else:
                info["recommended_stt"] = "base.en"
                info["recommended_tts"] = "piper"
                info["recommended_llm"] = "qwen2.5:3b"
                info["profile"] = "gpu-low"
        elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            info["has_mps"] = True
            info["recommended_stt"] = "small.en"
            info["recommended_tts"] = "kokoro"
            info["recommended_llm"] = "qwen2.5:7b"
            info["profile"] = "mps"
    except ImportError:
        pass

    # CPU-only sizing
    if info["profile"] == "cpu":
        if (info["cpu_count"] or 1) >= 4 and info["ram_gb"] >= 8:
            info["recommended_stt"] = "base.en"
            info["recommended_llm"] = "qwen2.5:3b"

    return web.json_response(info)


async def handle_api_onboarding_talos(request):
    """Save TALOS voice agent settings during onboarding."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    enabled = str(body.get("enabled", False)).lower() in ("1", "true", "on", "yes")

    env_vars = _read_env_file()
    env_vars["TALOS_VOICE_ENABLED"] = "true" if enabled else "false"

    if enabled:
        if body.get("stt_model"):
            env_vars["TALOS_STT_MODEL"] = str(body["stt_model"]).strip()
        if body.get("tts_backend"):
            env_vars["TALOS_TTS_BACKEND"] = str(body["tts_backend"]).strip()
        if body.get("llm_model"):
            env_vars["TALOS_LLM_MODEL"] = str(body["llm_model"]).strip()
        if body.get("llm_host"):
            env_vars["TALOS_LLM_HOST"] = str(body["llm_host"]).strip()
        if body.get("websocket_port"):
            env_vars["TALOS_WEBSOCKET_PORT"] = str(body["websocket_port"]).strip()

    _write_env_file(env_vars)
    load_dotenv(dotenv_path=ENV_FILE, override=True)
    return web.json_response({"ok": True})


async def handle_api_bland_call(request):
    """Initiate an outbound phone call via Bland.ai."""
    if not _check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    phone = str(body.get("phone_number", "")).strip()
    if not phone:
        return web.json_response({"error": "phone_number is required."}, status=400)

    import bland_bot
    result = await bland_bot.initiate_call(
        phone_number=phone,
        agent_id=body.get("agent_id"),
        from_number=body.get("from_number"),
        custom_data=body.get("custom_data"),
    )
    return web.json_response(result)


async def handle_api_bland_call_status(request):
    """Get status of a Bland.ai call."""
    if not _check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)

    call_id = request.match_info.get("call_id", "")
    if not call_id:
        return web.json_response({"error": "call_id is required."}, status=400)

    import bland_bot
    result = await bland_bot.get_call_status(call_id)
    return web.json_response(result)


async def handle_api_bland_call_end(request):
    """End an active Bland.ai call."""
    if not _check_auth(request):
        return web.json_response({"error": "Unauthorized"}, status=401)

    call_id = request.match_info.get("call_id", "")
    if not call_id:
        return web.json_response({"error": "call_id is required."}, status=400)

    import bland_bot
    result = await bland_bot.end_call(call_id)
    return web.json_response(result)


def _serve_auth_page(request, template_name: str, **extra_vars):
    """Serve an authenticated HTML page with a fresh CSRF token."""
    csrf = generate_csrf()
    template_vars = {"BOT_NAME": BOT_NAME, "CSRF_TOKEN": csrf}
    template_vars.update(extra_vars)
    response = web.Response(
        text=render_template(template_name, **template_vars),
        content_type="text/html",
    )
    response.set_cookie(
        CSRF_COOKIE, csrf, max_age=CSRF_MAX_AGE,
        httponly=True, secure=_is_secure(request), samesite="Strict", path="/",
    )
    return response


async def handle_dashboard(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.HTTPFound("/")
    if needs_onboarding():
        return web.HTTPFound("/onboarding")
    return _serve_auth_page(request, "dashboard.html")


async def handle_activity(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.HTTPFound("/")
    if needs_onboarding():
        return web.HTTPFound("/onboarding")
    return _serve_auth_page(request, "activity.html")


async def handle_api_activity_history(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.json_response({"error": "unauthorized"}, status=401)
    tracker = activity_tracker.get_tracker()
    return web.json_response(tracker.get_recent(200))


async def handle_api_activity_stream(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.Response(status=401, text="unauthorized")
    resp = web.StreamResponse(
        status=200,
        headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
    await resp.prepare(request)
    tracker = activity_tracker.get_tracker()
    queue = await tracker.subscribe()
    try:
        while True:
            try:
                evt = await asyncio.wait_for(queue.get(), timeout=30)
                data = json.dumps(evt, separators=(",", ":"))
                await resp.write(f"data: {data}\n\n".encode())
            except asyncio.TimeoutError:
                await resp.write(b": ping\n\n")
    except (asyncio.CancelledError, ConnectionResetError):
        pass
    finally:
        await tracker.unsubscribe(queue)
    return resp


async def handle_panel(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.HTTPFound("/")
    if needs_onboarding():
        return web.HTTPFound("/onboarding")
    return _serve_auth_page(request, "panel.html")


@require_auth
async def handle_api_panel_popups(request):
    """Pending agent popups for open Panel tabs (poll endpoint)."""
    return web.json_response({"ok": True, "popups": panel_popups.hub.pending_list()})


async def handle_api_panel_popup_content(request):
    """Popup HTML as its own same-origin page, so the panel can render it in an
    iframe without CSP or blob: trouble. The 48-bit random popup id is the
    capability; popups are short-lived display content."""
    popup_id = request.match_info.get("popup_id", "")
    html = panel_popups.hub.get_html(popup_id)
    if html is None:
        return web.Response(status=404, text="popup is gone")
    return web.Response(text=html, content_type="text/html")


async def handle_api_qr(request):
    """Tiny local QR generator: returns a PNG for ?data=... . Unauthenticated —
    it only encodes the given text, nothing private — and it must work from
    inside sandboxed popup iframes. PNG (not SVG) on purpose: old iOS 12
    Safari renders plain PNG images reliably but is flaky with SVG in <img>."""
    data = str(request.query.get("data", "")).strip()
    scale = request.query.get("scale", "8")
    try:
        scale = max(1, min(int(scale), 16))
    except ValueError:
        scale = 8
    if not data:
        return web.json_response({"error": "data query parameter is required"}, status=400)
    if len(data) > 1000:
        return web.json_response({"error": "data too long (max 1000 chars)"}, status=400)
    try:
        import segno
        buf = io.BytesIO()
        segno.make(data, error="m").save(buf, kind="png", scale=scale, border=2)
        png = buf.getvalue()
    except Exception as e:
        return web.json_response({"error": f"QR generation failed: {e}"}, status=500)
    return web.Response(
        body=png,
        content_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@require_auth
async def handle_api_whatsapp_personal_qr(request):
    """Return WhatsApp Personal QR status and image for the settings UI."""
    import whatsapp_personal_bot
    status = whatsapp_personal_bot.get_qr_status()
    return web.json_response(status)


@require_auth_csrf
async def handle_api_panel_popup_respond(request):
    """Answer a pending confirm popup from a Panel tab. First answer wins."""
    body = request._json_body if isinstance(request._json_body, dict) else {}
    result = panel_popups.hub.respond(str(body.get("popup_id", "")), str(body.get("answer", "")))
    if not result.get("ok"):
        return web.json_response(result, status=409)
    return web.json_response(result)


@require_auth_csrf
async def handle_api_panel_popup_dismiss(request):
    """Dismiss a pending popup (e.g. an HTML card) from a Panel tab."""
    body = request._json_body if isinstance(request._json_body, dict) else {}
    result = panel_popups.hub.dismiss(str(body.get("popup_id", "")))
    if not result.get("ok"):
        return web.json_response(result, status=409)
    return web.json_response(result)


async def handle_api_tasks(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.json_response({"error": "unauthorized"}, status=401)
    return web.json_response({"ok": True, "tasks": db.list_all_cron_jobs()})


async def handle_api_homeassistant_status(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.json_response({"error": "unauthorized"}, status=401)
    return web.json_response(await homeassistant.get_status())


async def handle_api_homeassistant_states(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.json_response({"error": "unauthorized"}, status=401)
    return web.json_response(await homeassistant.get_states())


@require_auth_csrf
async def handle_api_homeassistant_service(request):
    body = request._json_body if isinstance(request._json_body, dict) else {}
    result = await homeassistant.call_service(
        body.get("domain", ""),
        body.get("service", ""),
        body.get("entity_id", ""),
        body.get("data") if isinstance(body.get("data"), dict) else None,
    )
    return web.json_response(result)


async def handle_keys(request):
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.HTTPFound("/")
    return _serve_auth_page(request, "keys.html")


def _read_env_keys():
    env_vars = _read_env_file()
    keys = []
    for mk in MANAGED_KEYS:
        keys.append({
            "env_key": mk["env_key"],
            "label": mk["label"],
            "icon": mk["icon"],
            "is_set": bool(env_vars.get(mk["env_key"], "").strip()),
        })
    return keys


@require_auth
async def handle_api_keys_get(request):
    return web.json_response(_read_env_keys())


@require_auth
async def handle_api_csrf(request):
    cleanup_csrf()
    token = generate_csrf()
    response = web.json_response({
        "ok": True,
        "csrf_token": token,
        "expires_in": CSRF_MAX_AGE,
    })
    # Keep the cookie in sync too, so any client reading it stays fresh.
    response.set_cookie(CSRF_COOKIE, token, max_age=CSRF_MAX_AGE, path="/")
    return response


@require_auth_csrf
async def handle_api_keys_post(request):
    body = request._json_body

    env_vars = _read_env_file()

    for mk in MANAGED_KEYS:
        ek = mk["env_key"]
        if ek in body and body[ek].strip():
            val = body[ek].strip()
            if "****" in val and len(val) < 20:
                continue
            env_vars[ek] = val

    _write_env_file(env_vars)

    load_dotenv(dotenv_path=ENV_FILE, override=True)
    AI.reload_clients()
    import websearch
    websearch.reload_client()

    return web.json_response({"ok": True, "keys": _read_env_keys()})


async def handle_login(request):
    ip = get_client_ip(request)

    if is_rate_limited(ip):
        security_logger.warning(f"RATE_LIMITED ip={ip}")
        return web.json_response(
            {"error": "Too many failed attempts. Try again later."},
            status=429
        )

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    csrf_token = body.get("csrf_token", "")
    if not validate_csrf(csrf_token):
        security_logger.warning(f"CSRF_FAILURE ip={ip}")
        return web.json_response({"error": "Invalid or expired session. Refresh the page."}, status=403)

    username = body.get("username", "")
    password = body.get("password", "")

    if not username or not password:
        return web.json_response({"error": "Username and password required."}, status=400)

    # Account-level lockout survives IP rotation (botnets, proxies).
    if user_is_locked_out(str(username)):
        security_logger.warning(f"ACCOUNT_LOCKED username={username}")
        return web.json_response(
            {"error": "Too many failed attempts. Try again later."},
            status=429,
        )

    stored_user, stored_hash = load_credentials()

    if not stored_user or not stored_hash:
        return web.json_response({"error": "No account exists yet. Go to /signup first."}, status=400)

    user_match = hmac.compare_digest(username, stored_user)
    pass_match = False
    if user_match:
        try:
            pass_match = bcrypt.checkpw(password.encode("utf-8"), stored_hash.encode("utf-8"))
        except Exception:
            pass_match = False

    if not user_match or not pass_match:
        record_failed_attempt(ip, username)
        record_user_failure(str(username))
        # Slow every failed attempt down a little beyond bcrypt's own cost.
        await asyncio.sleep(0.6)
        return web.json_response({"error": "Invalid username or password."}, status=401)

    login_attempts.pop(ip, None)
    login_user_failures.pop(str(username), None)
    log_successful_login(ip, username)
    session_token = create_session(username)
    response = web.json_response({"ok": True})
    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=_is_secure(request),
        samesite="Strict",
        path="/",
    )
    response.set_cookie(CSRF_COOKIE, "", max_age=0, path="/")
    return response


@require_auth
async def handle_logout(request):
    token = request.cookies.get(SESSION_COOKIE)
    ip = get_client_ip(request)
    username = ""
    if token and token in sessions:
        username = sessions[token].get("username", "")
    if token:
        destroy_session(token)
    log_logout(ip, username)
    response = web.json_response({"ok": True})
    response.set_cookie(
        SESSION_COOKIE,
        "",
        max_age=0,
        httponly=True,
        secure=_is_secure(request),
        samesite="Strict",
        path="/",
    )
    return response


@require_auth
async def handle_status(request):
    ts_ok, ts_detail = check_tailscale()
    fn_ok, fn_detail = check_funnel()
    venv_ok, venv_detail = check_venv()
    creds_ok, creds_detail = check_credentials()

    uptime = ""
    if start_time:
        elapsed = int(time.time() - start_time)
        h, m, s = elapsed // 3600, (elapsed % 3600) // 60, elapsed % 60
        uptime = f"{h:02d}:{m:02d}:{s:02d}"

    bot_online = _telegram_runtime_app is not None
    bot_detail = "online" if bot_online else "web-only"

    return web.json_response({
        "bot": {"ok": bot_online, "detail": bot_detail},
        "tailscale": {"ok": ts_ok, "detail": ts_detail},
        "funnel": {"ok": fn_ok, "detail": fn_detail},
        "venv": {"ok": venv_ok, "detail": venv_detail},
        "credentials": {"ok": creds_ok, "detail": creds_detail},
        "uptime": uptime,
    })


@require_auth
async def handle_api_system(request):
    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, system_stats.snapshot)
    return web.json_response(data)


@require_auth
async def handle_settings(request):
    return _serve_auth_page(request, "settings.html")


@require_auth
async def handle_tools(request):
    return _serve_auth_page(request, "tools.html")


@require_auth
async def handle_community_page(request):
    worker_token = env_vars.get("CLAISTORE_WORKER_AUTH_TOKEN", "")
    return _serve_auth_page(request, "community.html", WORKER_AUTH_TOKEN=worker_token)


@require_auth
async def handle_docs_page(request):
    return _serve_auth_page(request, "docs.html")


async def handle_g2_page(_request):
    """The pairing page's old address. It is a section of Settings now."""
    return web.HTTPFound("/settings#g2")


async def handle_companion_page(request):
    if not validate_session(request.cookies.get(SESSION_COOKIE)):
        # The companion app opens this page to be approved: come back to it.
        return web.HTTPFound(f"/?next={quote(request.path_qs, safe='')}")
    return _serve_auth_page(request, "companion.html")


@require_auth
async def handle_projects_page(request):
    return _serve_auth_page(request, "projects.html")


_SECRET_KEYS = frozenset({
    "TELEGRAM_BOT_TOKEN", "ZHIPUAI_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY", "NVIDIA_API_KEY", "CEREBRAS_API_KEY", "GROQ_API_KEY", "QWEN_API_KEY", "OPENROUTER_API_KEY",
    "MISTRAL_API_KEY", "OTHER_API_KEY", "GOOGLE_API_KEY", "GOOGLE_OAUTH_CLIENT_SECRET",
    "CLAISTORE_GITHUB_TOKEN", "CLAISTORE_WORKER_AUTH_TOKEN", "HOMEASSISTANT_TOKEN", "JEV_API_KEY",
})


def _is_masked_secret(value: str) -> bool:
    return "****" in value and len(value) < 20


def _mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "****"
    return value[:4] + "****" + value[-4:]


@require_auth
async def handle_api_settings_get(request):
    env_vars = _read_env_file()
    result = {
        "BOT_NAME": env_vars.get("BOT_NAME", ""),
        "WEB_PORT": env_vars.get("WEB_PORT", "8080"),
        "MAIN_MODEL": env_vars.get("MAIN_MODEL", ""),
        "IMAGE_MODEL": env_vars.get("IMAGE_MODEL", ""),
        "FAST_MODEL": env_vars.get("FAST_MODEL", ""),
        "FALLBACK_MODEL": env_vars.get("FALLBACK_MODEL", ""),
        "USER_FALLBACK_MODEL": "",
        "GOOGLE_OAUTH_CLIENT_ID": env_vars.get("GOOGLE_OAUTH_CLIENT_ID", ""),
        "GOOGLE_OAUTH_REDIRECT_URI": env_vars.get("GOOGLE_OAUTH_REDIRECT_URI", ""),
        "GOOGLE_APPS_SCRIPT_URL": env_vars.get("GOOGLE_APPS_SCRIPT_URL", ""),
        "GOOGLE_OAUTH_SCOPES": env_vars.get("GOOGLE_OAUTH_SCOPES", ""),
        "HIMALAYA_BIN": env_vars.get("HIMALAYA_BIN", ""),
        "HIMALAYA_CONFIG": env_vars.get("HIMALAYA_CONFIG", ""),
        "HIMALAYA_DEFAULT_ACCOUNT": env_vars.get("HIMALAYA_DEFAULT_ACCOUNT", ""),
        "WHATSAPP_TOKEN": env_vars.get("WHATSAPP_TOKEN", ""),
        "WHATSAPP_PHONE_NUMBER_ID": env_vars.get("WHATSAPP_PHONE_NUMBER_ID", ""),
        "WHATSAPP_VERIFY_TOKEN": env_vars.get("WHATSAPP_VERIFY_TOKEN", ""),
        "WHATSAPP_ENABLED": env_vars.get("WHATSAPP_ENABLED", "0"),
        "WHATSAPP_MODE": env_vars.get("WHATSAPP_MODE", ""),
        "WHATSAPP_PERSONAL_ENABLED": env_vars.get("WHATSAPP_PERSONAL_ENABLED", "0"),
        "WHATSAPP_PERSONAL_HEADLESS": env_vars.get("WHATSAPP_PERSONAL_HEADLESS", "1"),
        "DISCORD_TOKEN": env_vars.get("DISCORD_TOKEN", ""),
        "DISCORD_APPLICATION_ID": env_vars.get("DISCORD_APPLICATION_ID", ""),
        "DISCORD_ENABLED": env_vars.get("DISCORD_ENABLED", "0"),
        "BLAND_API_KEY": env_vars.get("BLAND_API_KEY", ""),
        "BLAND_ENABLED": env_vars.get("BLAND_ENABLED", "0"),
        "TALOS_VOICE_ENABLED": env_vars.get("TALOS_VOICE_ENABLED", "0"),
        "TALOS_STT_MODEL": env_vars.get("TALOS_STT_MODEL", ""),
        "TALOS_TTS_BACKEND": env_vars.get("TALOS_TTS_BACKEND", ""),
        "TALOS_LLM_MODEL": env_vars.get("TALOS_LLM_MODEL", ""),
        "TALOS_LLM_HOST": env_vars.get("TALOS_LLM_HOST", "http://localhost:11434"),
        "TALOS_WEBSOCKET_PORT": env_vars.get("TALOS_WEBSOCKET_PORT", "8765"),
        "PIPER_VOICE": env_vars.get("PIPER_VOICE", "en_US-lessac-medium"),
        "CLIENT_BASE_URL": env_vars.get("CLIENT_BASE_URL", "https://api.z.ai/api/coding/paas/v4"),
        "NVIDIA_BASE_URL": env_vars.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
        "CEREBRAS_BASE_URL": env_vars.get("CEREBRAS_BASE_URL", "https://api.cerebras.ai/v1"),
        "GROQ_BASE_URL": env_vars.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        "QWEN_BASE_URL": env_vars.get("QWEN_BASE_URL", "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"),
        "OPENROUTER_BASE_URL": env_vars.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        "MISTRAL_BASE_URL": env_vars.get("MISTRAL_BASE_URL", "https://api.mistral.ai/v1"),
        "OLLAMA_BASE_URL": env_vars.get("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
        "OTHER_BASE_URL": env_vars.get("OTHER_BASE_URL", ""),
        "OTHER_TIMEOUT_S": env_vars.get("OTHER_TIMEOUT_S", ""),
        "OTHER_REASONING_EFFORT": env_vars.get("OTHER_REASONING_EFFORT", ""),
        "OLLAMA_MODEL": env_vars.get("OLLAMA_MODEL", ""),
        "OLLAMA_NUM_CTX": env_vars.get("OLLAMA_NUM_CTX", ""),
        "OLLAMA_TEMPERATURE": env_vars.get("OLLAMA_TEMPERATURE", ""),
        "OLLAMA_MAX_TOKENS": env_vars.get("OLLAMA_MAX_TOKENS", ""),
        "OLLAMA_KEEP_ALIVE": env_vars.get("OLLAMA_KEEP_ALIVE", ""),
        "OLLAMA_TIMEOUT_S": env_vars.get("OLLAMA_TIMEOUT_S", ""),
        "OTA_CHANNEL": env_vars.get("OTA_CHANNEL", "stable"),
        "MAX_TOOL_ROUNDS": env_vars.get("MAX_TOOL_ROUNDS", "40"),
        "MAX_TOOL_CALLS_PER_ROUND": env_vars.get("MAX_TOOL_CALLS_PER_ROUND", "30"),
        "MAX_COMMAND_TIMEOUT": env_vars.get("MAX_COMMAND_TIMEOUT", "300"),
        "MAX_WORKFLOW_STEPS": env_vars.get("MAX_WORKFLOW_STEPS", "30"),
        "MAX_SUBAGENT_TOOL_ROUNDS": env_vars.get("MAX_SUBAGENT_TOOL_ROUNDS", "20"),
        "MAX_SUBAGENT_TOOL_CALLS_PER_ROUND": env_vars.get("MAX_SUBAGENT_TOOL_CALLS_PER_ROUND", "25"),
        "MAX_CONTEXT_CHARS": env_vars.get("MAX_CONTEXT_CHARS", "200000"),
        "MAX_TASK_CONTINUATIONS": env_vars.get("MAX_TASK_CONTINUATIONS", "6"),
        "MAX_TOOL_RESULT_CHARS": env_vars.get("MAX_TOOL_RESULT_CHARS", "12000"),
        "MAX_RUN_CONTEXT_CHARS": env_vars.get("MAX_RUN_CONTEXT_CHARS", "160000"),
        "BACKGROUND_SUBAGENT_MAX": env_vars.get("BACKGROUND_SUBAGENT_MAX", "4"),
        "MODEL_CALL_TIMEOUT_S": env_vars.get("MODEL_CALL_TIMEOUT_S", "300"),
        "HOMEASSISTANT_URL": env_vars.get("HOMEASSISTANT_URL", ""),
        "HOMEASSISTANT_ENABLED": env_vars.get("HOMEASSISTANT_ENABLED", "1"),
        "TALOS_STUCK_ENABLED": env_vars.get("TALOS_STUCK_ENABLED", "1"),
        "TALOS_STUCK_CHECK_INTERVAL_S": env_vars.get("TALOS_STUCK_CHECK_INTERVAL_S", "10"),
        "TALOS_STUCK_THRESHOLD_S": env_vars.get("TALOS_STUCK_THRESHOLD_S", "90"),
        "TALOS_STUCK_MAX_INTERVENTIONS": env_vars.get("TALOS_STUCK_MAX_INTERVENTIONS", "2"),
        "TALOS_STUCK_CANCEL_S": env_vars.get("TALOS_STUCK_CANCEL_S", "600"),
        "TALOS_STUCK_AUTO_RETRY": env_vars.get("TALOS_STUCK_AUTO_RETRY", "1"),
        "TALOS_PROGRESS_ENABLED": env_vars.get("TALOS_PROGRESS_ENABLED", "1"),
        "TALOS_PROGRESS_SILENCE_THRESHOLD_S": env_vars.get("TALOS_PROGRESS_SILENCE_THRESHOLD_S", "90"),
        "TALOS_PROGRESS_MIN_GAP_S": env_vars.get("TALOS_PROGRESS_MIN_GAP_S", "300"),
        "TALOS_PROGRESS_MAX_AUTO_UPDATES": env_vars.get("TALOS_PROGRESS_MAX_AUTO_UPDATES", "60"),
        "ORCHESTRATOR_TIMEOUT_ENABLED": env_vars.get("ORCHESTRATOR_TIMEOUT_ENABLED", "1"),
        "MAX_ORCHESTRATOR_WALL_TIMEOUT_S": env_vars.get("MAX_ORCHESTRATOR_WALL_TIMEOUT_S", "1800"),
        "MAX_SUBAGENT_WALL_TIMEOUT_S": env_vars.get("MAX_SUBAGENT_WALL_TIMEOUT_S", "900"),
        "CLAISTORE_GITHUB_REPO": env_vars.get("CLAISTORE_GITHUB_REPO", ""),
        "CLAISTORE_GITHUB_TOKEN": env_vars.get("CLAISTORE_GITHUB_TOKEN", ""),
        "CLAISTORE_GITHUB_BRANCH": env_vars.get("CLAISTORE_GITHUB_BRANCH", "main"),
        "CLAISTORE_WORKER_AUTH_TOKEN": env_vars.get("CLAISTORE_WORKER_AUTH_TOKEN", ""),
        "LAYA_ENABLED": env_vars.get("LAYA_ENABLED", "1"),
        "LAYA_PROVIDER": env_vars.get("LAYA_PROVIDER", "auto"),
        "LAYA_MODEL": env_vars.get("LAYA_MODEL", "laya"),
        "LAYA_BASE_URL": env_vars.get("LAYA_BASE_URL", ""),
        "JEV_BASE_URL": env_vars.get("JEV_BASE_URL", ""),
        "LAYA_TIMEOUT_S": env_vars.get("LAYA_TIMEOUT_S", "5"),
        "LAYA_AUTO_PULL": env_vars.get("LAYA_AUTO_PULL", "1"),
        "LAYA_CONFIDENCE_MIN": env_vars.get("LAYA_CONFIDENCE_MIN", "0.75"),
        "LAYA_EMAIL_TRIAGE": env_vars.get("LAYA_EMAIL_TRIAGE", "1"),
        "LAYA_MEMORY_RERANK": env_vars.get("LAYA_MEMORY_RERANK", "1"),
        "LAYA_CONTEXT_COMPACT": env_vars.get("LAYA_CONTEXT_COMPACT", "1"),
        "LAYA_MODEL_TRIAGE": env_vars.get("LAYA_MODEL_TRIAGE", "1"),
        "LAYA_BROWSER_AUTO": env_vars.get("LAYA_BROWSER_AUTO", "1"),
    }
    # Per-user fallback model from DB
    try:
        web_user_id = _get_web_user_id(request)
        user_fallback = db.get_fallback_model(web_user_id)
        if user_fallback:
            result["USER_FALLBACK_MODEL"] = user_fallback
    except Exception:
        logger.exception("Could not load per-user fallback model")
    for key in _SECRET_KEYS:
        result[key] = _mask_secret(env_vars.get(key, ""))
    return web.json_response(result)


@require_auth
async def handle_api_context_usage(request):
    env_vars = _read_env_file()
    threshold = max(10000, _read_env_int(env_vars, "MAX_CONTEXT_CHARS", 120000))

    user_id = _get_web_user_id(request)
    history_limit = max(db.HISTORY_WINDOW * 3, 80)
    history = db.get_history(user_id, limit=history_limit)

    system = AI._build_system(user_id, "", include_memories=False)
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.extend(history)

    if hasattr(AI, "_estimate_messages_chars"):
        used_chars = int(AI._estimate_messages_chars(messages))
    else:
        used_chars = sum(len(str(m.get("content", ""))) + len(str(m.get("role", ""))) for m in messages)

    percent = 0.0
    if threshold > 0:
        percent = round((used_chars / threshold) * 100.0, 1)

    state = "safe"
    if percent >= 90:
        state = "critical"
    elif percent >= 70:
        state = "warning"

    return web.json_response({
        "ok": True,
        "threshold_chars": threshold,
        "used_chars": used_chars,
        "remaining_chars": max(0, threshold - used_chars),
        "percent": percent,
        "state": state,
        "history_messages": len(history),
        "summary_present": bool(db.get_summary(user_id)),
    })


@require_auth
async def handle_api_updates_check(request):
    channel = str(request.query.get("channel", "")).strip()
    try:
        status = ota_update.check_for_updates()
    except Exception as exc:
        status = {
            "ok": False,
            "enabled": True,
            "channel": channel or "stable",
            "install_mode": "unknown",
            "current_version": ota_update.current_version(),
            "update_available": False,
            "can_apply": False,
            "apply_message": "",
            "rollback_available": False,
            "error": f"Could not load OTA status: {exc}",
        }

    # Add rollback info (check_for_updates() does not return it).
    # Enforce OTA_ENABLED kill switch: if OTA is disabled, never advertise
    # a rollback even when metadata exists on disk.
    if not status.get("enabled", True):
        status["rollback_available"] = False
    else:
        try:
            rollback_meta = ota_update._load_rollback_metadata()
        except Exception:
            rollback_meta = None

        if rollback_meta:
            status["rollback_available"] = True
            status["rollback_tag"] = rollback_meta.get("tag", "")
            status["rollback_timestamp"] = rollback_meta.get("timestamp", "")
        else:
            status["rollback_available"] = False

    http_status = 200 if status.get("ok") else 502
    return web.json_response(status, status=http_status)


@require_auth
async def handle_api_auto_update(request):
    """GET/POST for the daily auto-update toggle (crontab + config flag)."""
    from pathlib import Path
    import shutil, subprocess

    config_path = Path(os.environ.get("CLAI_CONFIG", Path.home() / ".config" / "clai-talos" / "env"))
    cron_marker = "# clai-talos-auto-update"

    def _read_config() -> dict:
        cfg = {}
        if config_path.is_file():
            for line in config_path.read_text().splitlines():
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip()
        return cfg

    def _write_config(cfg: dict) -> None:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        seen = set()
        if config_path.is_file():
            for line in config_path.read_text().splitlines():
                stripped = line.strip()
                if "=" in stripped and not stripped.startswith("#"):
                    k = stripped.split("=", 1)[0].strip()
                    if k in cfg:
                        lines.append(f"{k}={cfg[k]}")
                        seen.add(k)
                        continue
                lines.append(line)
        for k, v in cfg.items():
            if k not in seen:
                lines.append(f"{k}={v}")
        config_path.write_text("\n".join(lines) + "\n")

    def _cron_has_entry() -> bool:
        try:
            out = subprocess.check_output(["crontab", "-l"], stderr=subprocess.DEVNULL, text=True)
            return cron_marker in out
        except Exception:
            return False

    def _set_cron(enable: bool, script_path: str) -> bool:
        try:
            existing = subprocess.check_output(["crontab", "-l"], stderr=subprocess.DEVNULL, text=True)
        except Exception:
            existing = ""
        lines = [l for l in existing.splitlines() if cron_marker not in l]
        if enable:
            lines.append(f"0 1 * * * {script_path} {cron_marker}")
        new_cron = "\n".join(lines) + "\n" if lines else ""
        proc = subprocess.run(["crontab", "-"], input=new_cron, text=True, capture_output=True)
        return proc.returncode == 0

    if request.method == "GET":
        cfg = _read_config()
        enabled = cfg.get("AUTO_UPDATE", "false").lower() == "true"
        install_dir = cfg.get("INSTALL_DIR", "")
        script = str(Path(install_dir) / "scripts" / "auto_update.sh") if install_dir else ""
        return web.json_response({
            "ok": True,
            "enabled": enabled,
            "cron_active": _cron_has_entry(),
            "script": script,
            "config_path": str(config_path),
        })

    # POST
    try:
        body = request._json_body if isinstance(request._json_body, dict) else {}
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid request."}, status=400)

    enable = str(body.get("enabled", "")).strip().lower() in ("1", "true", "on", "yes")
    cfg = _read_config()
    cfg["AUTO_UPDATE"] = "true" if enable else "false"
    _write_config(cfg)

    install_dir = cfg.get("INSTALL_DIR", "")
    script = str(Path(install_dir) / "scripts" / "auto_update.sh") if install_dir else ""

    if enable and script and Path(script).is_file():
        _set_cron(True, script)
    elif not enable:
        _set_cron(False, "")

    return web.json_response({
        "ok": True,
        "enabled": enable,
        "cron_active": _cron_has_entry(),
    })


@require_auth_csrf
async def handle_api_updates_apply(request):
    body = request._json_body if isinstance(request._json_body, dict) else {}
    channel = str(body.get("channel", "")).strip()

    # Defer the restart so this handler can finish and flush the "ok" JSON
    # first — restarting synchronously used to kill the process mid-response,
    # which the browser showed as "update failed" even when it worked.
    result = ota_update.apply_update(defer_restart=True)
    http_status = 200 if result.get("ok") else 400

    if result.get("ok") and result.get("restart_scheduled"):
        async def _restart_after_response() -> None:
            # Give aiohttp time to write the response to the socket.
            await asyncio.sleep(1.0)
            if not ota_update.schedule_restart(delay_s=0.5):
                # No clai CLI: hard-exit and let the service manager bring us back.
                await asyncio.sleep(2.0)
                os._exit(0)

        asyncio.create_task(_restart_after_response())

    return web.json_response(result, status=http_status)


@require_auth_csrf
async def handle_api_updates_rollback(request):
    from aiohttp import web
    import ota_update

    # Enforce OTA_ENABLED kill switch on the rollback path.
    if os.getenv("OTA_ENABLED", "1") == "0":
        return web.json_response({"ok": False, "error": "OTA updates are disabled"})

    result = ota_update.rollback_update(defer_restart=True)

    if result.get("ok") and result.get("restart_scheduled"):
        async def _restart_after_response() -> None:
            await asyncio.sleep(1.0)
            if not ota_update.schedule_restart(delay_s=0.5):
                await asyncio.sleep(2.0)
                os._exit(0)

        asyncio.create_task(_restart_after_response())

    return web.json_response(result)


@require_auth_csrf
async def handle_api_settings_post(request):
    global BOT_NAME

    body = request._json_body

    env_vars = _read_env_file()

    _TEXT_KEYS = [
        "BOT_NAME", "TELEGRAM_BOT_TOKEN", "WEB_PORT",
        "ZHIPUAI_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "NVIDIA_API_KEY", "CEREBRAS_API_KEY", "GROQ_API_KEY", "QWEN_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY", "OTHER_API_KEY",
        "GOOGLE_API_KEY", "GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET",
        "GOOGLE_OAUTH_REDIRECT_URI", "GOOGLE_APPS_SCRIPT_URL", "GOOGLE_OAUTH_SCOPES",
        "HIMALAYA_BIN", "HIMALAYA_CONFIG", "HIMALAYA_DEFAULT_ACCOUNT",
        "WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_VERIFY_TOKEN",
        "WHATSAPP_MODE",
        "DISCORD_TOKEN", "DISCORD_APPLICATION_ID",
        "BLAND_API_KEY",
        "TALOS_STT_MODEL", "TALOS_TTS_BACKEND", "TALOS_LLM_MODEL", "TALOS_LLM_HOST", "TALOS_WEBSOCKET_PORT",
        "PIPER_VOICE", "CLIENT_BASE_URL", "NVIDIA_BASE_URL", "CEREBRAS_BASE_URL", "GROQ_BASE_URL", "QWEN_BASE_URL", "OPENROUTER_BASE_URL", "MISTRAL_BASE_URL", "OLLAMA_BASE_URL", "OTHER_BASE_URL", "OLLAMA_MODEL",
        "OLLAMA_NUM_CTX", "OLLAMA_TEMPERATURE", "OLLAMA_MAX_TOKENS", "OLLAMA_KEEP_ALIVE", "OLLAMA_KEEP_WARM", "OLLAMA_TIMEOUT_S",
        "OTHER_TIMEOUT_S",
        "OTHER_REASONING_EFFORT",
        "OTA_CHANNEL", "TALOS_LAZY_TOOLS",
        "CLAISTORE_GITHUB_REPO", "CLAISTORE_GITHUB_TOKEN", "CLAISTORE_GITHUB_BRANCH", "CLAISTORE_WORKER_AUTH_TOKEN",
        "HOMEASSISTANT_URL", "HOMEASSISTANT_TOKEN",
        "LAYA_PROVIDER", "LAYA_MODEL", "LAYA_LOCAL_MODEL", "LAYA_JEV_MODEL", "LAYA_TIMEOUT_S",
    ]

    # On/off switches, stored as "1"/"0" so they survive the flat .env format.
    _BOOL_KEYS = [
        "HOMEASSISTANT_ENABLED", "WHATSAPP_ENABLED", "WHATSAPP_PERSONAL_ENABLED",
        "WHATSAPP_PERSONAL_HEADLESS", "DISCORD_ENABLED", "BLAND_ENABLED",
        "TALOS_VOICE_ENABLED", "TALOS_STUCK_ENABLED", "ORCHESTRATOR_TIMEOUT_ENABLED",
        "TALOS_PROGRESS_ENABLED",
        "LAYA_ENABLED", "LAYA_AUTO_PULL", "LAYA_AUTO_INSTALL", "LAYA_AUTO_UPDATE_OLLAMA",
        "LAYA_EMAIL_TRIAGE", "LAYA_MEMORY_RERANK",
        "LAYA_CONTEXT_COMPACT", "LAYA_MODEL_TRIAGE", "LAYA_BROWSER_AUTO",
    ]

    for key in _BOOL_KEYS:
        if key in body:
            env_vars[key] = "1" if str(body[key]).strip().lower() in ("1", "true", "on", "yes") else "0"

    _is_masked = _is_masked_secret

    _MODEL_KEYS = ["MAIN_MODEL", "IMAGE_MODEL", "FAST_MODEL", "FALLBACK_MODEL"]

    for key in _MODEL_KEYS:
        if key in body:
            value = str(body[key]).strip()
            if value:
                env_vars[key] = value
            elif key in env_vars:
                del env_vars[key]

    # Decision-model keys: empty clears them (they all have code defaults), and
    # a masked JEV_API_KEY keeps the stored secret instead of overwriting it.
    for key in ("LAYA_BASE_URL", "JEV_BASE_URL", "JEV_API_KEY"):
        if key in body:
            value = str(body[key]).strip()
            if not value:
                env_vars.pop(key, None)
            elif key == "JEV_API_KEY" and _is_masked(value):
                continue
            else:
                env_vars[key] = value

    if "LAYA_PROVIDER" in body:
        laya_provider = str(body["LAYA_PROVIDER"]).strip().lower() or "auto"
        if laya_provider not in {"auto", "ollama", "jev", "custom", "local"}:
            return web.json_response(
                {"error": "LAYA_PROVIDER must be one of auto, ollama, jev, custom, local."},
                status=400,
            )
        env_vars["LAYA_PROVIDER"] = laya_provider

    if "LAYA_LOCAL_MODEL" in body:
        local_model = str(body["LAYA_LOCAL_MODEL"]).strip().lower() or "english"
        if local_model not in {"english", "multilingual", "typed-decisions"}:
            return web.json_response(
                {"error": "LAYA_LOCAL_MODEL must be one of english, multilingual, typed-decisions."},
                status=400,
            )
        env_vars["LAYA_LOCAL_MODEL"] = local_model

    if "LAYA_CONFIDENCE_MIN" in body:
        raw = str(body["LAYA_CONFIDENCE_MIN"]).strip()
        if raw:
            try:
                val = float(raw)
            except ValueError:
                return web.json_response({"error": "LAYA_CONFIDENCE_MIN must be a number between 0 and 1."}, status=400)
            if not (0.0 <= val <= 1.0):
                return web.json_response({"error": "LAYA_CONFIDENCE_MIN must be between 0 and 1."}, status=400)
            env_vars["LAYA_CONFIDENCE_MIN"] = str(val)

    if "LAYA_TIMEOUT_S" in body:
        raw = str(body["LAYA_TIMEOUT_S"]).strip()
        if raw:
            try:
                val = int(float(raw))
            except ValueError:
                return web.json_response({"error": "LAYA_TIMEOUT_S must be a number."}, status=400)
            if not (1 <= val <= 300):
                return web.json_response({"error": "LAYA_TIMEOUT_S must be between 1 and 300."}, status=400)
            env_vars["LAYA_TIMEOUT_S"] = str(val)

    for key in _TEXT_KEYS:
        if key in body and body[key].strip():
            if key in _SECRET_KEYS and _is_masked(body[key].strip()):
                continue
            env_vars[key] = body[key].strip()

    if "OTA_CHANNEL" in env_vars:
        ota_channel = str(env_vars.get("OTA_CHANNEL", "")).strip().lower()
        if ota_channel not in {"stable", "prerelease"}:
            return web.json_response(
                {"error": "OTA_CHANNEL must be either stable or prerelease."},
                status=400,
            )
        env_vars["OTA_CHANNEL"] = ota_channel

    _INT_KEYS = [
        ("MAX_TOOL_ROUNDS", 1, 1000000),
        ("MAX_TOOL_CALLS_PER_ROUND", 1, 1000000),
        ("MAX_COMMAND_TIMEOUT", 5, 86400),
        ("MAX_WORKFLOW_STEPS", 1, 1000000),
        ("MAX_SUBAGENT_TOOL_ROUNDS", 1, 1000000),
        ("MAX_SUBAGENT_TOOL_CALLS_PER_ROUND", 1, 1000000),
        ("MAX_CONTEXT_CHARS", 10000, 100000000),
        ("MAX_TASK_CONTINUATIONS", 0, 1000),
        ("MAX_TOOL_RESULT_CHARS", 1000, 1000000),
        ("MAX_RUN_CONTEXT_CHARS", 10000, 100000000),
        ("BACKGROUND_SUBAGENT_MAX", 1, 32),
        ("MODEL_CALL_TIMEOUT_S", 30, 3600),
        ("TALOS_STUCK_CHECK_INTERVAL_S", 5, 86400),
        ("TALOS_STUCK_THRESHOLD_S", 30, 86400),
        ("TALOS_STUCK_MAX_INTERVENTIONS", 1, 100),
        ("TALOS_STUCK_CANCEL_S", 60, 86400),
        ("TALOS_STUCK_AUTO_RETRY", 0, 10),
        ("TALOS_PROGRESS_CHECK_INTERVAL_S", 5, 86400),
        ("TALOS_PROGRESS_SILENCE_THRESHOLD_S", 20, 86400),
        ("TALOS_PROGRESS_MIN_GAP_S", 30, 86400),
        ("TALOS_PROGRESS_MAX_AUTO_UPDATES", 0, 1000),
        ("MAX_ORCHESTRATOR_WALL_TIMEOUT_S", 60, 86400),
        ("MAX_SUBAGENT_WALL_TIMEOUT_S", 30, 86400),
    ]

    for key, lo, hi in _INT_KEYS:
        if key in body:
            raw = str(body[key]).strip()
            if raw:
                try:
                    val = int(raw)
                    if val < lo or val > hi:
                        return web.json_response(
                            {"error": f"{key} must be between {lo} and {hi}."},
                            status=400,
                        )
                    env_vars[key] = str(val)
                except ValueError:
                    return web.json_response(
                        {"error": f"{key} must be a valid integer."},
                        status=400,
                    )

    _write_env_vars(env_vars)
    saved_main_model = str(env_vars.get("MAIN_MODEL", "")).strip()
    laya_decisions.invalidate_availability()
    if saved_main_model:
        try:
            db.set_model_for_all(saved_main_model)
        except Exception:
            logger.exception("Could not sync main model to user settings")

    # Per-user fallback model (stored in DB)
    if "FALLBACK_MODEL" in body:
        try:
            web_user_id = _get_web_user_id(request)
            fallback = str(body.get("FALLBACK_MODEL", "")).strip()
            if fallback:
                db.set_fallback_model(web_user_id, fallback)
            else:
                db.set_fallback_model(web_user_id, None)
        except Exception:
            logger.exception("Could not save per-user fallback model")

    AI.reload_clients()

    new_bot_name = str(env_vars.get("BOT_NAME", "")).strip()
    if new_bot_name:
        BOT_NAME = new_bot_name

    telegram_token = str(env_vars.get("TELEGRAM_BOT_TOKEN", "")).strip()
    if telegram_token:
        start_result = await _start_telegram_runtime(telegram_token)
        if not start_result.get("ok"):
            detail = str(start_result.get("error", "Unknown startup error"))
            return web.json_response(
                {
                    "error": f"Settings were saved, but Telegram failed to start: {detail}",
                },
                status=502,
            )
        return web.json_response({"ok": True, "telegram": start_result})

    await _stop_telegram_runtime()

    return web.json_response({"ok": True})


@require_auth
async def handle_api_models(request):
    return web.json_response({
        "main_models": model_router.list_provider_models(),
        "image_models": model_router.list_image_models(),
        "all_models": model_router.list_models_with_provider(),
    })


@require_auth
async def handle_api_models_fetch(request):
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)
    provider = str(body.get("provider", "")).strip()
    api_key = str(body.get("api_key", "")).strip()
    base_url = str(body.get("base_url", "")).strip()
    if not provider:
        return web.json_response({"error": "Provider is required."}, status=400)
    # The settings page only ever holds masked keys, so a masked (or missing)
    # key means "use the one already saved" rather than "no key". The "other"
    # provider may legitimately have no key at all (local servers), so an
    # empty key is allowed there once the saved one is checked.
    if provider != "ollama" and (not api_key or _is_masked_secret(api_key)):
        stored = _read_env_file().get(PROVIDER_ENV_KEYS.get(provider, ""), "").strip()
        if stored:
            api_key = stored
        elif provider != "other":
            return web.json_response({"error": "Provider and API key are required."}, status=400)
        else:
            api_key = ""
    if provider == "other" and not (base_url or _read_env_file().get("OTHER_BASE_URL", "").strip()):
        return web.json_response({"error": "Add the Base URL of your endpoint first."}, status=400)
    result = model_router.fetch_provider_models(provider, api_key, base_url=base_url)
    return web.json_response(result)


def _write_env_vars(env_vars: dict) -> None:
    _write_env_file(env_vars)
    load_dotenv(dotenv_path=ENV_FILE, override=True)


@require_auth
async def handle_api_ollama_status(request):
    base_url = request.query.get("base_url", "") or None
    status = await ollama_setup.get_status(base_url)
    env_vars = _read_env_file()
    status["config"] = {
        "OLLAMA_BASE_URL": env_vars.get("OLLAMA_BASE_URL", ollama_setup.DEFAULT_BASE_URL),
        "OLLAMA_MODEL": env_vars.get("OLLAMA_MODEL", ""),
        "OLLAMA_NUM_CTX": env_vars.get("OLLAMA_NUM_CTX", ""),
        "OLLAMA_TEMPERATURE": env_vars.get("OLLAMA_TEMPERATURE", ""),
        "OLLAMA_MAX_TOKENS": env_vars.get("OLLAMA_MAX_TOKENS", ""),
        "OLLAMA_KEEP_ALIVE": env_vars.get("OLLAMA_KEEP_ALIVE", ""),
        "OLLAMA_TIMEOUT_S": env_vars.get("OLLAMA_TIMEOUT_S", ""),
    }
    return web.json_response(status)


@require_auth
async def handle_api_ollama_model_info(request):
    model_name = request.query.get("model", "").strip()
    if not model_name:
        return web.json_response({"error": "Model name is required."}, status=400)
    return web.json_response(await ollama_setup.show_model(model_name, request.query.get("base_url") or None))


_LAYA_FEATURE_SETTINGS_KEYS = {
    "email_triage": "LAYA_EMAIL_TRIAGE",
    "memory_rerank": "LAYA_MEMORY_RERANK",
    "context_compact": "LAYA_CONTEXT_COMPACT",
    "model_triage": "LAYA_MODEL_TRIAGE",
    "browser_auto": "LAYA_BROWSER_AUTO",
}


@require_auth
async def handle_api_laya_status(request):
    """Config, provider health, and live operation progress for the decision-model card."""
    env_vars = _read_env_file()
    force = str(request.query.get("force", "")).strip().lower() in {"1", "true", "yes"}
    result = await laya_decisions.availability(force=force)
    result["config"] = {
        "LAYA_ENABLED": env_vars.get("LAYA_ENABLED", "1"),
        "LAYA_PROVIDER": env_vars.get("LAYA_PROVIDER", "auto"),
        "LAYA_MODEL": env_vars.get("LAYA_MODEL", "laya"),
        "LAYA_LOCAL_MODEL": env_vars.get("LAYA_LOCAL_MODEL", "english"),
        "LAYA_JEV_MODEL": env_vars.get("LAYA_JEV_MODEL", "jev-1"),
        "LAYA_BASE_URL": env_vars.get("LAYA_BASE_URL", ""),
        "JEV_BASE_URL": env_vars.get("JEV_BASE_URL", laya_decisions.DEFAULT_JEV_BASE_URL),
        "JEV_API_KEY": _mask_secret(env_vars.get("JEV_API_KEY", "")),
        "LAYA_TIMEOUT_S": env_vars.get("LAYA_TIMEOUT_S", "5"),
        "LAYA_AUTO_PULL": env_vars.get("LAYA_AUTO_PULL", "1"),
        "LAYA_AUTO_INSTALL": env_vars.get("LAYA_AUTO_INSTALL", "1"),
        "LAYA_AUTO_UPDATE_OLLAMA": env_vars.get("LAYA_AUTO_UPDATE_OLLAMA", "1"),
        "LAYA_CONFIDENCE_MIN": env_vars.get("LAYA_CONFIDENCE_MIN", "0.75"),
    }
    result["features"] = {
        feature: laya_decisions.feature_enabled(feature)
        for feature in _LAYA_FEATURE_SETTINGS_KEYS
    }
    result["last_failure"] = laya_decisions.last_failure()
    result["pull"] = laya_decisions.pull_progress()
    result["operation"] = laya_decisions.operation_state()
    return web.json_response(result)


@require_auth_csrf
async def handle_api_laya_test(request):
    """Run one real typed decision and return the answer with latency."""
    result = await laya_decisions.test_decision()
    return web.json_response(result, status=200 if result.get("ok") else 502)


@require_auth_csrf
async def handle_api_laya_install(request):
    """Pull the laya decision model via Ollama, streaming progress as NDJSON."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    model_name = str(body.get("model_name", "")).strip() or laya_decisions.laya_model()

    # Never run two downloads at once: the background self-healer may already
    # be pulling this model after a status probe.
    if not laya_decisions.claim_laya_pull():
        return web.json_response(
            {"error": "The decision model is already downloading — watch its progress on this card."},
            status=409,
        )

    env_vars = _read_env_file()
    base_url = env_vars.get("OLLAMA_BASE_URL", ollama_setup.DEFAULT_BASE_URL)
    status = await ollama_setup.get_status(base_url)
    if not status.get("reachable"):
        return web.json_response({"error": status.get("error") or "Could not reach the Ollama server."}, status=400)

    version = str(status.get("version", ""))
    parsed = laya_decisions._parse_version(version)
    if parsed is not None and parsed < laya_decisions.MIN_OLLAMA_VERSION:
        upgrade_hint = (
            " Use the Upgrade Ollama button (Settings -> Decision Model) — TALOS can upgrade it for you."
            if laya_decisions.ollama_auto_update_enabled()
            else " Upgrade from https://ollama.com, or enable LAYA_AUTO_UPDATE_OLLAMA."
        )
        return web.json_response({"error": (
            f"Ollama {version} is installed, but the laya decision model needs Ollama 0.40.0+ "
            f"(the /v1/systemone endpoint).{upgrade_hint}"
        )}, status=400)

    already_installed = any(
        m.get("name", "") == model_name or m.get("name", "").split(":")[0] == model_name
        for m in status.get("models", [])
    )

    laya_decisions.mark_pull_requested(model_name)
    laya_decisions.set_operation_progress(
        "pull", percent=0,
        message=(
            f"{model_name} is already downloaded — verifying."
            if already_installed
            else f"Downloading {model_name} (~850 MB) from the Ollama library."
        ),
    )

    resp = web.StreamResponse(
        status=200,
        headers={
            "Content-Type": "application/x-ndjson",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
    await resp.prepare(request)

    async def send(event: dict) -> None:
        await resp.write((json.dumps(event, separators=(",", ":")) + "\n").encode())

    await send({
        "stage": "start",
        "model": model_name,
        "already_installed": already_installed,
        "message": (
            f"{model_name} is already downloaded — verifying."
            if already_installed
            else f"Downloading {model_name} (~850 MB) from the Ollama library."
        ),
    })

    failed = ""
    try:
        async for event in ollama_setup.pull_model(model_name, base_url):
            if event.get("stage") == "error":
                failed = str(event.get("error", "Pull failed."))
                laya_decisions.set_operation_progress("pull", error=failed, done=True)
                await send(event)
                break
            pct = event.get("percent")
            laya_decisions.set_operation_progress(
                "pull", percent=pct if isinstance(pct, (int, float)) else None,
                message=str(event.get("message") or f"Downloading {model_name}..."),
            )
            await send(event)
    except (asyncio.CancelledError, ConnectionResetError):
        return resp

    if failed:
        await send({"stage": "finished", "ok": False, "error": failed})
        return resp

    ollama_setup.forget_model_info()
    laya_decisions.set_operation_progress("pull", percent=100, message=f"{model_name} installed.", done=True)
    laya_decisions.invalidate_availability()
    await send({
        "stage": "finished",
        "ok": True,
        "model": model_name,
        "message": f"{model_name} is installed. The decision layer will use it on the next call.",
    })
    return resp


@require_auth_csrf
async def handle_api_ollama_upgrade(request):
    """Upgrade the local Ollama installation, streaming progress as NDJSON.

    Used by the Decision Model settings card when Ollama is too old for
    /v1/systemone. On success the laya model is pulled automatically so the
    whole decision layer comes alive without touching a terminal.
    """
    # One upgrade at a time: the background self-healer may already be running
    # one (and two concurrent installers would corrupt the install).
    if not laya_decisions.claim_ollama_upgrade():
        return web.json_response(
            {"error": "An Ollama upgrade is already running — watch its progress on this card."},
            status=409,
        )

    resp = web.StreamResponse(
        status=200,
        headers={
            "Content-Type": "application/x-ndjson",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
    await resp.prepare(request)

    async def send(event: dict) -> None:
        await resp.write((json.dumps(event, separators=(",", ":")) + "\n").encode())

    await send({"stage": "start", "message": "Checking how Ollama is installed..."})
    laya_decisions.set_operation_progress("upgrade_ollama", message="Checking how Ollama is installed...")

    model_name = laya_decisions.laya_model()
    failed = ""
    try:
        async for event in ollama_setup.upgrade_ollama(min_version=".".join(str(p) for p in laya_decisions.MIN_OLLAMA_VERSION)):
            if event.get("stage") == "error":
                failed = str(event.get("error", "Upgrade failed."))
                laya_decisions.set_operation_progress("upgrade_ollama", error=failed, done=True)
                await send(event)
                break
            if event.get("stage") in {"progress", "start", "done"}:
                pct = event.get("percent")
                laya_decisions.set_operation_progress(
                    "upgrade_ollama", percent=pct if isinstance(pct, (int, float)) else None,
                    message=str(event.get("message") or "Upgrading Ollama..."),
                )
            await send(event)
    except (asyncio.CancelledError, ConnectionResetError):
        return resp

    if failed:
        await send({"stage": "finished", "ok": False, "error": failed})
        return resp

    # Upgrade done — pull the decision model so the layer is immediately usable.
    env_vars = _read_env_file()
    base_url = env_vars.get("OLLAMA_BASE_URL", ollama_setup.DEFAULT_BASE_URL)
    status = await ollama_setup.get_status(base_url)
    installed = {
        str(m.get("name", "")) for m in status.get("models", [])
    }
    already = any(
        name == model_name or name.split(":")[0] == model_name for name in installed
    )
    if not already:
        laya_decisions.set_operation_progress(
            "pull", percent=0, message=f"Pulling the {model_name} decision model (~850 MB)..."
        )
        await send({"stage": "progress", "message": f"Pulling the {model_name} decision model (~850 MB)..."})
        try:
            async for event in ollama_setup.pull_model(model_name, base_url):
                if event.get("stage") == "error":
                    laya_decisions.set_operation_progress(
                        "pull", error=str(event.get("error", "pull failed")), done=True
                    )
                    await send({
                        "stage": "finished",
                        "ok": True,
                        "message": f"Ollama upgraded, but pulling {model_name} failed: {event.get('error')}",
                    })
                    return resp
                pct = event.get("percent")
                laya_decisions.set_operation_progress(
                    "pull", percent=pct if isinstance(pct, (int, float)) else None,
                    message=str(event.get("message") or f"Downloading {model_name}..."),
                )
                await send(event)
        except (asyncio.CancelledError, ConnectionResetError):
            return resp

    ollama_setup.forget_model_info()
    laya_decisions.set_operation_progress(
        "pull", percent=100, message=f"{model_name} ready.", done=True
    )
    laya_decisions.invalidate_availability()
    await send({
        "stage": "finished",
        "ok": True,
        "message": f"Ollama upgraded and {model_name} ready. The decision model is now active.",
    })
    return resp


_OLLAMA_ADVANCED_KEYS = {
    "OLLAMA_NUM_CTX": (256, 1048576),
    "OLLAMA_MAX_TOKENS": (16, 1048576),
    "OLLAMA_TIMEOUT_S": (30, 3600),
}


def _collect_ollama_settings(body: dict) -> tuple[dict, str]:
    """Validate the optional Ollama tuning fields. Returns (env updates, error)."""
    updates: dict[str, str] = {}

    base_url = str(body.get("base_url", "")).strip()
    if base_url:
        updates["OLLAMA_BASE_URL"] = base_url

    keep_alive = str(body.get("keep_alive", "")).strip()
    if keep_alive:
        updates["OLLAMA_KEEP_ALIVE"] = keep_alive

    temperature = str(body.get("temperature", "")).strip()
    if temperature:
        try:
            value = float(temperature)
        except ValueError:
            return {}, "Temperature must be a number."
        if not 0.0 <= value <= 2.0:
            return {}, "Temperature must be between 0 and 2."
        updates["OLLAMA_TEMPERATURE"] = str(value)

    key_by_field = {
        "num_ctx": "OLLAMA_NUM_CTX",
        "max_tokens": "OLLAMA_MAX_TOKENS",
        "timeout_s": "OLLAMA_TIMEOUT_S",
    }
    for field, env_key in key_by_field.items():
        raw = str(body.get(field, "")).strip()
        if not raw:
            continue
        try:
            value = int(raw)
        except ValueError:
            return {}, f"{field} must be a whole number."
        lo, hi = _OLLAMA_ADVANCED_KEYS[env_key]
        if not lo <= value <= hi:
            return {}, f"{field} must be between {lo} and {hi}."
        updates[env_key] = str(value)

    return updates, ""


@require_auth_csrf
async def handle_api_ollama_setup(request):
    """Pull an Ollama model, streaming progress to the browser as NDJSON."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)

    model_name = str(body.get("model_name", "")).strip()
    if not model_name:
        return web.json_response({"error": "Model name is required."}, status=400)

    advanced, error = _collect_ollama_settings(body)
    if error:
        return web.json_response({"error": error}, status=400)

    set_as_main = bool(body.get("set_as_main", True))

    env_vars = _read_env_file()
    env_vars.update(advanced)
    base_url = env_vars.get("OLLAMA_BASE_URL", ollama_setup.DEFAULT_BASE_URL)

    status = await ollama_setup.get_status(base_url)
    if not status["reachable"]:
        return web.json_response({"error": status["error"] or "Could not reach the Ollama server."}, status=400)

    resp = web.StreamResponse(
        status=200,
        headers={
            "Content-Type": "application/x-ndjson",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
    await resp.prepare(request)

    async def send(event: dict) -> None:
        await resp.write((json.dumps(event, separators=(",", ":")) + "\n").encode())

    already_installed = any(m["name"] == model_name for m in status["models"])
    await send({
        "stage": "start",
        "model": model_name,
        "server_version": status["version"],
        "already_installed": already_installed,
        "message": (
            f"Model {model_name} is already downloaded — verifying."
            if already_installed
            else f"Downloading {model_name} from the Ollama library."
        ),
    })

    failed = ""
    try:
        async for event in ollama_setup.pull_model(model_name, base_url):
            if event.get("stage") == "error":
                failed = str(event.get("error", "Pull failed."))
                await send(event)
                break
            await send(event)
    except (asyncio.CancelledError, ConnectionResetError):
        return resp

    if failed:
        await send({"stage": "finished", "ok": False, "error": failed})
        return resp

    await send({"stage": "configuring", "message": "Saving configuration."})

    env_vars["OLLAMA_MODEL"] = model_name
    if set_as_main:
        env_vars["MAIN_MODEL"] = "ollama/" + model_name
    _write_env_vars(env_vars)

    if set_as_main:
        try:
            db.set_model_for_all("ollama/" + model_name)
        except Exception:
            logger.exception("Could not sync main model to user settings")
    AI.reload_clients()

    info = await ollama_setup.show_model(model_name, base_url)
    await send({
        "stage": "finished",
        "ok": True,
        "model": model_name,
        "main_model": "ollama/" + model_name if set_as_main else "",
        "info": info,
        "message": f"{model_name} is ready and set as your main model." if set_as_main
                   else f"{model_name} is ready.",
    })
    return resp


@require_auth
async def handle_api_google_status(request):
    status = google_integration.get_status()
    status["redirect_uri"] = _google_redirect_uri(request)
    return web.json_response(status)


@require_auth
async def handle_api_google_connect(request):
    _cleanup_google_oauth_pending()
    redirect_uri = _google_redirect_uri(request)
    flow = google_integration.start_oauth_flow(redirect_uri=redirect_uri)
    if "error" in flow:
        return web.json_response(flow, status=400)

    state = flow["state"]
    session_token = request.cookies.get(SESSION_COOKIE, "")
    google_oauth_pending[state] = {
        "created": time.time(),
        "code_verifier": flow["code_verifier"],
        "redirect_uri": redirect_uri,
        "session_token": session_token,
    }
    return web.json_response({
        "ok": True,
        "auth_url": flow["auth_url"],
        "redirect_uri": redirect_uri,
        "scopes": flow.get("scopes", []),
    })


async def handle_google_oauth_callback(request):
    _cleanup_google_oauth_pending()

    error = str(request.query.get("error", "")).strip()
    if error:
        html = (
            "<html><body><h2>Google connection failed</h2>"
            f"<p>Error: {error}</p>"
            "<p>Go back to Settings and try again.</p></body></html>"
        )
        return web.Response(text=html, content_type="text/html", status=400)

    code = str(request.query.get("code", "")).strip()
    state = str(request.query.get("state", "")).strip()
    pending = google_oauth_pending.pop(state, None)

    if not code or not state or not pending:
        html = (
            "<html><body><h2>Google connection failed</h2>"
            "<p>Invalid or expired OAuth state.</p>"
            "<p>Go back to Settings and click Connect Google again.</p></body></html>"
        )
        return web.Response(text=html, content_type="text/html", status=400)

    expected_session = str(pending.get("session_token", ""))
    current_session = str(request.cookies.get(SESSION_COOKIE, ""))
    if expected_session and current_session and expected_session != current_session:
        html = (
            "<html><body><h2>Google connection failed</h2>"
            "<p>Session mismatch detected. Please retry from your current dashboard session.</p></body></html>"
        )
        return web.Response(text=html, content_type="text/html", status=403)

    result = await google_integration.exchange_code_for_tokens(
        code=code,
        code_verifier=str(pending.get("code_verifier", "")),
        redirect_uri=str(pending.get("redirect_uri", "")),
    )
    if "error" in result:
        detail = str(result.get("detail", result.get("error", "Unknown error")))
        html = (
            "<html><body><h2>Google connection failed</h2>"
            f"<p>{detail}</p>"
            "<p>Check your OAuth Client ID, secret, and redirect URI in Settings.</p></body></html>"
        )
        return web.Response(text=html, content_type="text/html", status=400)

    html = (
        "<html><body><h2>Google connected</h2>"
        "<p>You can close this tab and return to TALOS Settings.</p>"
        "<script>setTimeout(function(){ window.close(); }, 1200);</script>"
        "</body></html>"
    )
    return web.Response(text=html, content_type="text/html")


@require_auth
async def handle_api_google_disconnect(request):
    return web.json_response(google_integration.disconnect())


@require_auth
async def handle_api_google_test(request):
    result = await google_integration.test_connection()
    if "error" in result:
        return web.json_response(result, status=400)

    status = google_integration.get_status()
    response = {
        "ok": True,
        "google": result,
        "status": status,
    }

    if status.get("has_apps_script_url"):
        ping = await google_integration.execute_apps_script("__ping__", {"source": "dashboard_test"})
        response["apps_script"] = ping
        if "error" in ping:
            response["warning"] = "Google linked, but Apps Script ping failed."

    return web.json_response(response)


@require_auth_csrf
async def handle_api_chat(request):
    body = request._json_body

    text = str(body.get("message", "")).strip()
    attachment = body.get("attachment")
    if not text and not attachment:
        logging.warning(f"handle_api_chat: empty message, body keys={list(body.keys())}")
        return web.json_response({"error": "message or attachment is required"}, status=400)

    user_id = _get_web_user_id(request)
    command_events = _handle_web_model_command(user_id, text)
    if command_events is not None and not attachment:
        return web.json_response({"ok": True, "events": command_events})

    events: list[dict] = []

    # A pending panel confirm also asks here in chat: if this message is the
    # answer, resolve it instead of interrupting the waiting run.
    if text and not attachment:
        answered = panel_popups.answer_from_text(text)
        if answered is not None:
            events.append({"type": "text", "text": f"Answered: {str(answered.get('answer', '')).upper()}."})
            return web.json_response({"ok": True, "answered": True, "events": events})

    upload_info = None
    if attachment:
        upload_info = _save_web_upload(attachment)
        if "error" in upload_info:
            return web.json_response({"error": upload_info["error"]}, status=400)

        if upload_info.get("is_image"):
            events.append(_to_image_event(upload_info["path"], caption=f"Attached file: {upload_info['name']}"))
        else:
            events.append({
                "type": "text",
                "text": f"Attached file: {upload_info['name']} ({upload_info['relative_path']})",
            })

        upload_note = (
            "Uploaded file details:\n"
            f"- name: {upload_info['name']}\n"
            f"- path: {upload_info['relative_path']}\n"
            f"- mime: {upload_info['mime']}\n"
            f"- bytes: {upload_info['bytes']}\n"
            "Use tools like read_file or browser tools on this path when relevant."
        )
        text = (text + "\n\n" + upload_note).strip() if text else upload_note

    responded = False

    def add_event(event: dict) -> None:
        # Background agents report long after this request has its response.
        if responded:
            _add_web_late_event(user_id, event)
        else:
            events.append(event)

    send_func = _build_web_send_func(add_event)
    lock = _get_web_chat_lock(user_id)

    if lock.locked():
        # A run is already active for this user, and their new message outranks
        # it: stop the run and its background swarm COMPLETELY (the cancelled
        # run acknowledges), then this message is executed as a fresh turn
        # right after the old one unwinds.
        stopped = core.interrupt_user_run(user_id)
        if stopped["run_stopped"] or stopped["agents_stopped"]:
            events.append({
                "type": "text",
                "text": "Stopping the current task — starting on your new message.",
            })

    async with lock:
        try:
            await core.process_message(user_id, text, send_func)
        except Exception as e:
            security_logger.exception("Web chat execution failed")
            events.append({"type": "error", "text": "Execution failed. Check logs for details."})

    responded = True
    return web.json_response({"ok": True, "events": events})


@require_auth
async def handle_api_chat_late(request):
    """Messages that arrived after their request ended. `after` confirms receipt."""
    try:
        after = int(request.query.get("after", "0"))
    except ValueError:
        return web.json_response({"error": "after must be a number"}, status=400)
    user_id = _get_web_user_id(request)
    waiting = [e for e in web_late_events.get(user_id, []) if e["id"] > after]
    web_late_events[user_id] = waiting
    return web.json_response({"ok": True, "events": waiting})


@require_auth
async def handle_api_tools_get(request):
    config_file = app_paths.tools_config_path()
    enabled_tools = {}

    if os.path.isfile(config_file):
        try:
            with open(config_file, "r") as f:
                enabled_tools = json.load(f)
        except Exception:
            pass

    all_tools = {
        "execute_command": True,
        "execute_workflow": True,
        "schedule_cron": True,
        "list_cron": True,
        "remove_cron": True,
        "save_memory": True,
        "search_memories": True,
        "list_memories": True,
        "delete_memory": True,
        "update_memory": True,
        "set_model_prefs": True,
        "laya_decide": True,
        "web_search": True,
        "scrape_url": True,
        "google_execute": True,
        "email_execute": True,
        "pa_system": True,
        "panel_popup": True,
        "glasses_show": True,
        "companion_execute": True,
        "browser_start_chrome_debug": True,
        "browser_connect": True,
        "browser_run": True,
        "browser_auto": True,
        "browser_state": True,
        "browser_disconnect": True,
        "read_file": True,
        "write_file": True,
        "edit_file": True,
        "spreadsheet_execute": True,
        "docx_execute": True,
        "create_tool": True,
        "list_dynamic_tools": True,
        "delete_tool": True,
        "spawn_subagent": True,
        "send_telegram_message": True,
        "send_voice_message": True,
        "send_telegram_photo": True,
        "send_telegram_screenshot": True,
        "create_project": True,
        "list_projects": True,
    }

    for tool_id in all_tools:
        if tool_id not in enabled_tools:
            enabled_tools[tool_id] = True

    # Add dynamic tools from registry (including Claistore-installed skills)
    try:
        dynamic_tools_list = dynamic_tools.list_tools()
        for tool in dynamic_tools_list:
            tool_id = tool.get("name")
            if tool_id and tool_id not in enabled_tools:
                enabled_tools[tool_id] = True
    except Exception:
        pass

    return web.json_response(enabled_tools)


@require_auth_csrf
async def handle_api_tools_post(request):
    body = request._json_body

    config_file = app_paths.tools_config_path()

    with open(config_file, "w") as f:
        json.dump(body, f, indent=2)

    return web.json_response({"ok": True})


@require_auth
async def handle_api_tools_dynamic(request):
    """Return metadata for all dynamic tools (including Claistore-installed skills)."""
    try:
        dynamic_tools_list = dynamic_tools.list_tools()
        result = {}
        for tool in dynamic_tools_list:
            name = tool.get("name")
            if name:
                result[name] = {
                    "name": tool.get("name", name),
                    "desc": tool.get("description", ""),
                    "category": "dynamic",
                    "dangerous": tool.get("dangerous", False),
                }
        return web.json_response(result)
    except Exception as e:
        logger.exception("Failed to list dynamic tools")
        return web.json_response({"error": str(e)}, status=500)


@require_auth
async def handle_api_community_get(request):
    # ClaiStore Worker (always-on, independent of bot)
    worker_url = "https://claistore.nerfgunredusebook.workers.dev"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{worker_url.rstrip('/')}/api/items") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if data.get("ok"):
                        builtin_entries = _community_builtin_public_entries()
                        worker_items = data.get("items", [])
                        return web.json_response({
                            "ok": True,
                            "items": builtin_entries + [_community_public_entry(item) for item in worker_items],
                            "source": "worker",
                        })
    except Exception:
        logger.debug("ClaiStore Worker unreachable, falling back")

    # Fetch from Claistore (GitHub) if configured, otherwise fall back to local
    if claistore_is_configured():
        try:
            claistore_items = await claistore_fetch_index()
            builtin_entries = _community_builtin_public_entries()
            return web.json_response({
                "ok": True,
                "items": builtin_entries + [_community_public_entry(item) for item in claistore_items],
                "source": "claistore",
            })
        except Exception as e:
            logger.exception("Failed to fetch from Claistore, falling back to local")
            # Fall through to local

    items = _read_community_index()
    builtin_entries = _community_builtin_public_entries()
    return web.json_response({
        "ok": True,
        "items": builtin_entries + [_community_public_entry(item) for item in items],
        "source": "local",
    })


@require_auth_csrf
async def handle_api_community_upload(request):
    body = request._json_body if isinstance(request._json_body, dict) else {}
    attachment = body.get("attachment")

    if not isinstance(attachment, dict):
        return web.json_response({"error": "attachment is required."}, status=400)

    file_name = _sanitize_upload_filename(str(attachment.get("name", "community-tool.zip")))
    ext = os.path.splitext(file_name)[1].lower()
    if ext not in COMMUNITY_HUB_ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(COMMUNITY_HUB_ALLOWED_EXTENSIONS))
        return web.json_response({"error": f"Unsupported file type. Allowed: {allowed}"}, status=400)

    try:
        mime, content = _decode_data_url(str(attachment.get("data_url", "")))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)

    openclaw_import = _import_openclaw_compatibility(file_name, content)

    size = len(content)
    if size <= 0:
        return web.json_response({"error": "Uploaded file is empty."}, status=400)
    if size > COMMUNITY_HUB_MAX_UPLOAD_BYTES:
        return web.json_response(
            {
                "error": (
                    f"File too large ({size} bytes). "
                    f"Limit is {COMMUNITY_HUB_MAX_UPLOAD_BYTES} bytes."
                )
            },
            status=400,
        )

    session = sessions.get(request.cookies.get(SESSION_COOKIE, ""), {})
    uploader = _sanitize_text_field(session.get("username", "community"), fallback="community", max_len=120)

    now = datetime.now(timezone.utc)
    item_id = secrets.token_hex(8)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    stored_name = f"{stamp}_{item_id}_{file_name}"

    # Build item metadata
    item = {
        "id": item_id,
        "name": _sanitize_text_field(body.get("name", "Untitled Tool"), fallback="Untitled Tool", max_len=120),
        "kind": _sanitize_text_field(body.get("kind", "tool"), fallback="tool", max_len=24).lower(),
        "description": _sanitize_text_field(body.get("description", ""), max_len=360),
        "author": _sanitize_text_field(body.get("author", ""), max_len=120),
        "uploader": uploader,
        "file_name": file_name,
        "stored_name": stored_name,
        "size_bytes": size,
        "mime": _sanitize_text_field(mime, fallback="application/octet-stream", max_len=120),
        "uploaded_at": now.isoformat(),
        "downloads": 0,
    }

    # If Claistore is configured, publish to GitHub
    if claistore_is_configured():
        try:
            # For skills, use the content as markdown/skill file
            # For other types, we'll still store locally but also publish metadata
            skill_content = content.decode("utf-8", errors="ignore") if isinstance(content, bytes) else str(content)
            await claistore_publish_skill(item_id, item, skill_content)
            return web.json_response({
                "ok": True,
                "item": _community_public_entry(item),
                "source": "claistore",
            })
        except Exception as e:
            logger.exception("Failed to publish to Claistore, falling back to local")
            # Fall through to local storage

    # Local storage fallback
    os.makedirs(COMMUNITY_HUB_PACKAGES_DIR, exist_ok=True)
    try:
        saved_path = _community_file_path(stored_name)
    except ValueError:
        return web.json_response({"error": "Invalid upload name."}, status=400)

    with open(saved_path, "wb") as f:
        f.write(content)

    items = _read_community_index()
    items.insert(0, item)
    stale_items = items[COMMUNITY_HUB_MAX_ITEMS:]
    items = items[:COMMUNITY_HUB_MAX_ITEMS]

    try:
        _write_community_index(items)
    except Exception:
        try:
            os.remove(saved_path)
        except Exception:
            pass
        return web.json_response({"error": "Failed to save upload metadata."}, status=500)

    for stale in stale_items:
        stale_name = _sanitize_upload_filename(stale.get("stored_name", ""))
        if not stale_name:
            continue
        try:
            stale_path = _community_file_path(stale_name)
            if os.path.isfile(stale_path):
                os.remove(stale_path)
        except Exception:
            continue

    response_payload = {
        "ok": True,
        "item": _community_public_entry(item),
    }
    if openclaw_import.get("detected"):
        response_payload["openclaw_import"] = openclaw_import
    return web.json_response(response_payload)


@require_auth
async def handle_api_claistore_test(request):
    """Test Claistore GitHub configuration."""
    try:
        body = request._json_body if isinstance(request._json_body, dict) else {}
        repo = body.get("repo", "").strip()
        token = body.get("token", "").strip()
        branch = body.get("branch", "main").strip()

        if not repo or not token:
            return web.json_response({"ok": False, "error": "Repository and token are required"}, status=400)

        # Test using the claistore module with the provided credentials
        result = await claistore_test_connection(repo=repo, token=token, branch=branch)
        return web.json_response(result)
    except Exception as e:
        logger.exception("Claistore test failed")
        return web.json_response({"ok": False, "error": str(e)}, status=500)


@require_auth
async def handle_api_community_download(request):
    item_id = _sanitize_text_field(request.match_info.get("item_id", ""), max_len=64)
    if not item_id:
        return web.json_response({"error": "Not found."}, status=404)

    builtin = _resolve_builtin_community_item(item_id)
    if builtin is not None:
        builtin_item, payload = builtin
        response = web.Response(body=payload)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Disposition"] = (
            f'attachment; filename="{_sanitize_upload_filename(builtin_item.get("file_name", "download.bin"))}"'
        )
        mime = _sanitize_text_field(builtin_item.get("mime", ""), max_len=120)
        if mime:
            response.headers["Content-Type"] = mime
        return response

    # Try local community index first
    items = _read_community_index()
    found_idx = None
    found_item = None
    for idx, item in enumerate(items):
        if item.get("id") == item_id:
            found_idx = idx
            found_item = item
            break

    if found_item is not None and found_idx is not None:
        try:
            file_path = _community_file_path(found_item.get("stored_name", ""))
        except ValueError:
            return web.json_response({"error": "Not found."}, status=404)

        if not os.path.isfile(file_path):
            return web.json_response({"error": "File not found."}, status=404)

        items[found_idx]["downloads"] = max(0, int(items[found_idx].get("downloads", 0) or 0)) + 1
        try:
            _write_community_index(items)
        except Exception:
            pass

        response = web.FileResponse(file_path)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Disposition"] = f'attachment; filename="{_sanitize_upload_filename(found_item.get("file_name", "download.bin"))}"'
        mime = _sanitize_text_field(found_item.get("mime", ""), max_len=120)
        if mime:
            response.content_type = mime
        return response

    # Try Claistore (GitHub) if configured
    if claistore_is_configured():
        try:
            content, metadata = await claistore_read_skill_file(item_id)
            if content is not None:
                # Serve the skill content from GitHub
                response = web.Response(body=content.encode("utf-8"))
                response.headers["Cache-Control"] = "no-store"
                file_name = metadata.get("file_name", f"{item_id}.md") if metadata else f"{item_id}.md"
                response.headers["Content-Disposition"] = f'attachment; filename="{_sanitize_upload_filename(file_name)}"'
                mime = metadata.get("mime", "text/markdown") if metadata else "text/markdown"
                response.headers["Content-Type"] = mime
                return response
        except Exception as e:
            logger.exception("Failed to download from Claistore")
            return web.json_response({"error": f"Claistore download failed: {e}"}, status=500)

    return web.json_response({"error": "Not found."}, status=404)


@require_auth_csrf
async def handle_api_community_install(request):
    item_id = _sanitize_text_field(request.match_info.get("item_id", ""), max_len=64)
    if not item_id:
        return web.json_response({"error": "Not found."}, status=404)

    item: dict | None = None
    payload: bytes | None = None

    builtin = _resolve_builtin_community_item(item_id)
    if builtin is not None:
        item, payload = builtin
    else:
        # Try local community index first
        items = _read_community_index()
        found_item = None
        for entry in items:
            if entry.get("id") == item_id:
                found_item = entry
                break

        if found_item is not None:
            try:
                source_path = _community_file_path(found_item.get("stored_name", ""))
            except ValueError:
                return web.json_response({"error": "Not found."}, status=404)

            if not os.path.isfile(source_path):
                return web.json_response({"error": "File not found."}, status=404)

            try:
                with open(source_path, "rb") as f:
                    payload = f.read()
            except Exception:
                return web.json_response({"error": "Failed to read package."}, status=500)

            item = found_item
        else:
            # Try Claistore (GitHub) if configured
            if claistore_is_configured():
                try:
                    content, metadata = await claistore_read_skill_file(item_id)
                    if content is not None:
                        # Get the file name from metadata or default
                        file_name = metadata.get("file_name", f"{item_id}.md") if metadata else f"{item_id}.md"
                        payload = content.encode("utf-8")
                        # Create item from metadata or minimal info
                        item = metadata if metadata else {
                            "id": item_id,
                            "name": item_id,
                            "file_name": file_name,
                            "mime": "text/markdown"
                        }
                except Exception as e:
                    logger.exception("Failed to read from Claistore for install")
                    return web.json_response({"error": f"Claistore read failed: {e}"}, status=500)

    if not item or payload is None:
        return web.json_response({"error": "Not found."}, status=404)

    safe_file_name = _sanitize_upload_filename(item.get("file_name", "community-package.bin"))
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    stored_name = f"{stamp}_{item_id}_{safe_file_name}"

    os.makedirs(COMMUNITY_HUB_INSTALLED_DIR, exist_ok=True)
    install_path = os.path.join(COMMUNITY_HUB_INSTALLED_DIR, stored_name)
    try:
        with open(install_path, "wb") as f:
            f.write(payload)
    except Exception as exc:
        return web.json_response({"error": f"Failed to install package on server: {exc}"}, status=500)

    openclaw_import = _import_openclaw_compatibility(safe_file_name, payload)

    installed_skill_doc = ""
    tool_registration = None
    lower_name = safe_file_name.lower()
    if not openclaw_import.get("detected") and lower_name.endswith((".md", ".txt")):
        docs_dir = app_paths.dynamic_tools_docs_dir()
        os.makedirs(docs_dir, exist_ok=True)
        stem = os.path.splitext(safe_file_name)[0]
        doc_name = _normalize_openclaw_identifier(stem, prefix="community_skill")
        doc_path = os.path.join(docs_dir, f"{doc_name}.md")
        try:
            decoded = payload.decode("utf-8", errors="replace")
            with open(doc_path, "w", encoding="utf-8") as f:
                f.write(decoded.rstrip() + "\n")
            installed_skill_doc = doc_name

            # Try to register as a dynamic tool if frontmatter is present
            tool_registration = _install_skill_as_tool(safe_file_name, decoded)
        except Exception:
            installed_skill_doc = ""

    rel_install_path = os.path.relpath(install_path, app_paths.data_root()).replace("\\", "/")
    response_payload = {
        "ok": True,
        "message": "Installed on server.",
        "installed_path": rel_install_path,
        "item": _community_public_entry(item),
        "openclaw_import": openclaw_import,
    }
    if installed_skill_doc:
        response_payload["skill_doc"] = installed_skill_doc
    if tool_registration:
        response_payload["tool_registration"] = tool_registration
    return web.json_response(response_payload)


@require_auth_csrf
async def handle_api_reload(request):
    try:
        load_dotenv(dotenv_path=ENV_FILE, override=True)
        AI.reload_clients()
        import websearch
        websearch.reload_client()
        return web.json_response({"ok": True})
    except Exception:
        return web.json_response({"error": "Reload failed."}, status=500)


@require_auth_csrf
async def handle_api_restart(request):
    try:
        if app_paths.is_frozen():
            subprocess.Popen([sys.executable])
            sys.exit(0)
        target_script = os.path.join(SOURCE_DIR, "telegram_bot.py")
        if sys.platform == "win32":
            subprocess.Popen([sys.executable, target_script])
            sys.exit(0)
        else:
            os.execv(sys.executable, [sys.executable, target_script])
        return web.json_response({"ok": True})
    except Exception:
        return web.json_response({"error": "Restart failed."}, status=500)


async def handle_call_page(request):
    """Serve the voice call web UI."""
    # Check authentication
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        return web.HTTPFound("/login")

    # Read the call.html template
    call_html_path = os.path.join(WEB_DIR, "call.html")
    try:
        with open(call_html_path, "r", encoding="utf-8") as f:
            html_content = f.read()
        return web.Response(text=html_content, content_type="text/html")
    except Exception as e:
        logger.error(f"Failed to load call.html: {e}")
        return web.Response(text="Call page not available", status=500)


async def handle_webrtc_signaling(request):
    """WebSocket endpoint for WebRTC signaling - delegates to webrtc_audio module."""
    # Check authentication
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.close(code=4001, message=b'Authentication required')
        return ws

    # Get username from session
    session = sessions.get(token)
    username = session.get('username') if session else None

    if not username:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.close(code=4001, message=b'Authentication required')
        return ws

    # Store username in request for webrtc_audio to access
    request['username'] = username

    # Delegate to webrtc_audio module
    return await webrtc_audio.handle_webrtc_signaling(request)


async def handle_incoming_call_ws(request):
    """WebSocket endpoint for incoming call notifications - delegates to webrtc_audio module."""
    # Check authentication
    token = request.cookies.get(SESSION_COOKIE)
    if not validate_session(token):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.close(code=4001, message=b'Authentication required')
        return ws

    # Get username from session
    session = sessions.get(token)
    username = session.get('username') if session else None

    if not username:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.close(code=4001, message=b'Authentication required')
        return ws

    # Store username in request for webrtc_audio to access
    request['username'] = username

    # Delegate to webrtc_audio module
    return await webrtc_audio.handle_incoming_call_ws(request)


def _ollama_models_to_keep_warm() -> list[str]:
    """The Ollama models TALOS is actually configured to use, if any."""
    main_model = os.getenv("MAIN_MODEL", "").strip()
    candidates = [main_model]
    try:
        candidates.extend(db.list_active_models())
    except Exception:
        logger.debug("Could not read per-user models for Ollama warm-up", exc_info=True)

    names: list[str] = []
    for model in candidates:
        model = (model or "").strip()
        if not model:
            continue
        provider, model_id = model_router.resolve_model(model)
        if provider == "ollama" and model_id and model_id not in names:
            names.append(model_id)

    # Nothing configured yet (fresh install mid-onboarding): fall back to the
    # model the Ollama setup step picked, so it is warm when the user first asks.
    if not names and not main_model:
        fallback = os.getenv("OLLAMA_MODEL", "").strip()
        if fallback:
            names.append(fallback)
    return names


async def main():
    global start_time
    start_time = time.time()

    cron_stop = asyncio.Event()
    warm_stop = asyncio.Event()

    db.init()
    memory.init()
    gateway.init()
    load_credentials()

    @web.middleware
    async def security_headers_middleware(request, handler):
        response = await handler(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Popup content is the one page the Panel legitimately embeds in an
        # iframe. DENY blocks even same-origin framing (Firefox refuses to
        # show it, Safari renders nothing), so that path gets SAMEORIGIN —
        # still refuses embedding from any other site.
        if request.path.startswith("/api/panel/popups/content/"):
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
        else:
            response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
        if _is_secure(request):
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        # Pages carry session-scoped CSRF tokens and APIs return private data;
        # never let a proxy or the browser cache them.
        path = request.path
        if not path.startswith("/static") and not path.startswith("/projects"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "img-src 'self' data:; connect-src 'self' wss: ws:; "
            "font-src 'self' https://fonts.gstatic.com; frame-src 'self' blob: data:"
        )
        return response

    web_app = web.Application(
        client_max_size=12 * 1024 * 1024,
        middlewares=[security_headers_middleware],
    )
    web_app.router.add_get("/", handle_root)
    web_app.router.add_get("/signup", handle_signup)
    web_app.router.add_post("/api/signup", handle_api_signup)
    web_app.router.add_get("/onboarding", handle_onboarding)
    web_app.router.add_post("/api/onboarding/telegram", handle_api_onboarding_telegram)
    web_app.router.add_get("/api/onboarding/tailscale", handle_api_onboarding_tailscale)
    web_app.router.add_post("/api/onboarding/model", handle_api_onboarding_model)
    web_app.router.add_post("/api/onboarding/gemini", handle_api_onboarding_gemini)
    web_app.router.add_post("/api/onboarding/email", handle_api_onboarding_email)
    web_app.router.add_post("/api/onboarding/google", handle_api_onboarding_google)
    web_app.router.add_post("/api/onboarding/whatsapp", handle_api_onboarding_whatsapp)
    web_app.router.add_post("/api/onboarding/discord", handle_api_onboarding_discord)
    web_app.router.add_post("/api/onboarding/bland", handle_api_onboarding_bland)
    web_app.router.add_post("/api/onboarding/talos", handle_api_onboarding_talos)
    web_app.router.add_get("/api/talos/hardware", handle_api_talos_hardware)
    web_app.router.add_post("/api/bland/call", handle_api_bland_call)
    web_app.router.add_get("/api/bland/call/{call_id}", handle_api_bland_call_status)
    web_app.router.add_post("/api/bland/call/{call_id}/end", handle_api_bland_call_end)
    web_app.router.add_get("/dashboard", handle_dashboard)
    web_app.router.add_get("/activity", handle_activity)
    web_app.router.add_get("/keys", handle_keys)
    web_app.router.add_get("/settings", handle_settings)
    web_app.router.add_get("/tools", handle_tools)
    web_app.router.add_get("/claistore", handle_community_page)
    web_app.router.add_get("/community", handle_community_page)
    web_app.router.add_get("/docs", handle_docs_page)
    web_app.router.add_get("/projects", handle_projects_page)
    web_app.router.add_get("/panel", handle_panel)
    web_app.router.add_get("/api/panel/popups", handle_api_panel_popups)
    web_app.router.add_get("/api/panel/popups/content/{popup_id}", handle_api_panel_popup_content)
    web_app.router.add_post("/api/panel/popups/respond", handle_api_panel_popup_respond)
    web_app.router.add_post("/api/panel/popups/dismiss", handle_api_panel_popup_dismiss)
    web_app.router.add_get("/api/qr", handle_api_qr)
    web_app.router.add_get("/api/whatsapp-personal/qr", handle_api_whatsapp_personal_qr)
    web_app.router.add_get("/api/tasks", handle_api_tasks)
    web_app.router.add_get("/api/homeassistant/status", handle_api_homeassistant_status)
    web_app.router.add_get("/api/homeassistant/states", handle_api_homeassistant_states)
    web_app.router.add_post("/api/homeassistant/service", handle_api_homeassistant_service)
    web_app.router.add_post("/login", handle_login)
    web_app.router.add_post("/logout", handle_logout)
    web_app.router.add_get("/api/status", handle_status)
    web_app.router.add_get("/api/system", handle_api_system)
    web_app.router.add_get("/api/csrf", handle_api_csrf)
    web_app.router.add_get("/api/keys", handle_api_keys_get)
    web_app.router.add_post("/api/keys", handle_api_keys_post)
    web_app.router.add_get("/api/settings", handle_api_settings_get)
    web_app.router.add_post("/api/settings", handle_api_settings_post)
    web_app.router.add_get("/api/updates/check", handle_api_updates_check)
    web_app.router.add_get("/api/updates/auto-update", handle_api_auto_update)
    web_app.router.add_post("/api/updates/auto-update", handle_api_auto_update)
    web_app.router.add_post("/api/updates/apply", handle_api_updates_apply)
    web_app.router.add_post("/api/updates/rollback", handle_api_updates_rollback)
    web_app.router.add_get("/api/context-usage", handle_api_context_usage)
    web_app.router.add_get("/api/google/status", handle_api_google_status)
    web_app.router.add_post("/api/google/connect", handle_api_google_connect)
    web_app.router.add_get("/oauth/google/callback", handle_google_oauth_callback)
    web_app.router.add_post("/api/google/disconnect", handle_api_google_disconnect)
    web_app.router.add_post("/api/google/test", handle_api_google_test)
    web_app.router.add_get("/api/tools", handle_api_tools_get)
    web_app.router.add_post("/api/tools", handle_api_tools_post)
    web_app.router.add_get("/api/tools/dynamic", handle_api_tools_dynamic)
    web_app.router.add_get("/api/community", handle_api_community_get)
    web_app.router.add_post("/api/community/upload", handle_api_community_upload)
    web_app.router.add_post("/api/claistore/test", handle_api_claistore_test)
    web_app.router.add_get("/api/community/download/{item_id}", handle_api_community_download)
    web_app.router.add_post("/api/community/install/{item_id}", handle_api_community_install)
    web_app.router.add_get("/api/models", handle_api_models)
    web_app.router.add_post("/api/models/fetch", handle_api_models_fetch)
    web_app.router.add_post("/api/ollama/setup", handle_api_ollama_setup)
    web_app.router.add_get("/api/ollama/status", handle_api_ollama_status)
    web_app.router.add_get("/api/ollama/model-info", handle_api_ollama_model_info)
    web_app.router.add_get("/api/laya/status", handle_api_laya_status)
    web_app.router.add_post("/api/laya/test", handle_api_laya_test)
    web_app.router.add_post("/api/laya/install", handle_api_laya_install)
    web_app.router.add_post("/api/ollama/upgrade", handle_api_ollama_upgrade)
    web_app.router.add_get("/api/raid/status", handle_api_raid_status)
    web_app.router.add_post("/api/raid/toggle", handle_api_raid_toggle)
    web_app.router.add_post("/api/stop", handle_api_stop)
    web_app.router.add_post("/api/chat", handle_api_chat)
    web_app.router.add_get("/api/chat/late", handle_api_chat_late)
    web_app.router.add_get("/api/activity/history", handle_api_activity_history)
    web_app.router.add_get("/api/activity/stream", handle_api_activity_stream)
    web_app.router.add_get("/api/diagnostics/run", handle_api_diagnostics_run)
    web_app.router.add_get("/api/diagnostics/repairs", handle_api_diagnostics_repairs)
    web_app.router.add_post("/api/diagnostics/repair", handle_api_diagnostics_repair)
    web_app.router.add_post("/api/diagnostics/autorepair", handle_api_diagnostics_autorepair)
    web_app.router.add_post("/api/reload", handle_api_reload)
    web_app.router.add_post("/api/restart", handle_api_restart)
    web_app.router.add_get("/call", handle_call_page)
    web_app.router.add_get("/api/webrtc", handle_webrtc_signaling)
    web_app.router.add_get("/api/incoming-call", handle_incoming_call_ws)
    web_app.router.add_static("/static", STATIC_DIR)
    gateway.setup_routes(web_app, auth_decorator=require_auth)
    mobile_api.setup_routes(
        web_app,
        require_auth=require_auth,
        require_auth_csrf=require_auth_csrf,
        read_env=_read_env_file,
        write_env=_write_env_file,
        request_origin=_request_origin,
    )
    web_app.router.add_get("/companion", handle_companion_page)
    companion_api.setup_routes(
        web_app,
        require_auth=require_auth,
        require_auth_csrf=require_auth_csrf,
        request_origin=_request_origin,
        bot_name=lambda: BOT_NAME,
    )
    web_app.router.add_get("/g2", handle_g2_page)
    g2_api.setup_routes(
        web_app,
        require_auth=require_auth,
        require_auth_csrf=require_auth_csrf,
        read_env=_read_env_file,
        request_origin=_request_origin,
    )
    watch_api.setup_routes(
        web_app,
        require_auth=require_auth,
        require_auth_csrf=require_auth_csrf,
        request_origin=_request_origin,
    )
    whatsapp_bot.setup_routes(web_app)
    whatsapp_personal_bot.start()
    discord_bot.start_gateway()

    runner = web.AppRunner(web_app)
    await runner.setup()

    site = web.TCPSite(runner, "0.0.0.0", WEB_PORT)
    try:
        await site.start()
    except OSError as exc:
        err_no = getattr(exc, "errno", None)
        if err_no == 10048 or "10048" in str(exc):
            print(f"[fail] Port {WEB_PORT} is already in use.")
            print("[info] Another TALOS instance is likely already running.")
            print(f"[info] Open http://localhost:{WEB_PORT} or stop the other instance and restart.")
            await runner.cleanup()
            return
        raise

    ts_ip = get_tailscale_ip()
    ts_hostname = get_tailscale_hostname()

    # Re-assert HTTPS on every start. Tailscale's serve config is per-node state
    # that a reinstall, a `serve reset`, or a fresh machine will not have, and
    # silently falling back to plain HTTP is exactly the failure we are fixing.
    https_ok, https_mode = False, "off"
    if TAILSCALE_HTTPS_MODE != "off":
        state = tailscale_https_state()
        https_ok, https_mode = state["ok"], state["mode"]
        if state["ok"]:
            print(f"[ok] Tailscale HTTPS: {state['detail']}")
        elif not state["configured"] and check_tailscale()[0]:
            enabled, message = enable_tailscale_https()
            print(f"[{'ok' if enabled else 'warn'}] Tailscale HTTPS: {message}")
            state = tailscale_https_state()
            https_ok, https_mode = state["ok"], state["mode"]
        elif state["detail"]:
            # Configured but broken: say so rather than silently serving HTTP.
            print(f"[warn] Tailscale HTTPS: {state['detail']}")

    fn_ok, _ = check_funnel()
    print(f"Web dashboard: http://localhost:{WEB_PORT}")
    if ts_hostname and https_ok:
        scope = "Public URL" if https_mode == "funnel" else "Tailnet URL"
        print(f"{scope}:    https://{ts_hostname}")
    elif ts_hostname and fn_ok:
        print(f"Public URL:    https://{ts_hostname}")
    elif ts_hostname:
        print(f"Tailscale:     http://{ts_hostname}:{WEB_PORT}")
    elif ts_ip:
        print(f"Tailscale:     http://{ts_ip}:{WEB_PORT}")

    print("Running. Press Ctrl+C to stop.")

    if BOT_TOKEN:
        startup = await _start_telegram_runtime(BOT_TOKEN)
        if startup.get("ok"):
            print("Telegram bot online.")
        else:
            print(f"Failed to connect to Telegram on startup: {startup.get('error', 'unknown error')}")
            print("Continuing in web-only mode. Set a valid token in onboarding/settings to auto-start Telegram.")
    else:
        print("No Telegram token configured. Running web-only mode.")
        print("Complete onboarding at the dashboard to connect Telegram.")

    if whatsapp_bot.is_configured():
        print("WhatsApp bot online (Cloud API webhook).")
    elif whatsapp_personal_bot.is_configured():
        print("WhatsApp personal mode active (QR auth via WhatsApp Web).")
    else:
        print("WhatsApp not configured. Set WHATSAPP_TOKEN/WHATSAPP_PHONE_NUMBER_ID/WHATSAPP_VERIFY_TOKEN/WHATSAPP_ENABLED to enable.")

    if discord_bot.is_configured():
        print("Discord bot online (Gateway WebSocket).")
    else:
        print("Discord not configured. Set DISCORD_TOKEN/DISCORD_APPLICATION_ID/DISCORD_ENABLED to enable.")

    cron_task = asyncio.create_task(cron_jobs.cron_loop(cron_stop))
    auth_maintenance_task = asyncio.create_task(
        _auth_maintenance_loop()
    )
    warm_task = asyncio.create_task(
        ollama_setup.keep_warm_loop(warm_stop, _ollama_models_to_keep_warm)
    )

    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        cron_stop.set()
        cron_task.cancel()
        auth_maintenance_task.cancel()
        warm_stop.set()
        warm_task.cancel()
        await _stop_telegram_runtime()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
