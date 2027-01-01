"""Apple Watch and iPhone app API: talk to Clai, and see what it is doing.

The iPhone app holds the token and makes every request, its own and the
watch's, because Tailscale runs on the phone and not on the watch.

Endpoints for the app (bearer token, except pairing):
    POST /api/watch/pair     {code, name} -> {token}
    GET  /api/watch/status   -> what Clai is doing and its latest answer
    POST /api/watch/message  {text}
    POST /api/watch/prompt   {id, answer}   answer: yes | no
    POST /api/watch/stop

Endpoints for the Companion page (session + CSRF):
    GET  /api/watch/devices, POST /api/watch/pair-code, POST /api/watch/remove

Activity comes from the feed g2_api collects. It covers every run, whether it
was started from Telegram, the dashboard, the glasses or the watch.
"""

import hmac
import re
import secrets
import time

from aiohttp import web

import db
import g2_api
import mobile_api

VERSION = "0.1.0"  # the same in watch-app/Clai.xcodeproj (MARKETING_VERSION)
DOWNLOAD_URL = f"https://github.com/VynavinV/Clai_TALOS/releases/download/watch-v{VERSION}/Clai-Watch.ipa"
MAX_STEPS = 8

_pair: dict = {}


def _init_db() -> None:
    with db._conn() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS watch_tokens (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   name TEXT NOT NULL,
                   token_hash TEXT NOT NULL UNIQUE,
                   created_at TEXT NOT NULL DEFAULT (datetime('now')),
                   last_used TEXT
               )"""
        )


def redeem(code: str, name: str) -> str | None:
    """Swap the code for a token. It works once, and wrong guesses burn it."""
    if not _pair or time.monotonic() > _pair["expires"]:
        return None
    _pair["attempts"] += 1
    ok = hmac.compare_digest(_pair["code"], re.sub(r"\D", "", code))
    if ok or _pair["attempts"] >= g2_api.PAIR_MAX_ATTEMPTS:
        _pair.clear()
    if not ok:
        return None
    token = secrets.token_urlsafe(32)
    with db._conn() as conn:
        conn.execute("INSERT INTO watch_tokens (name, token_hash) VALUES (?, ?)", (name.strip()[:60] or "iPhone", g2_api._hash(token)))
    return token


def _token_valid(token: str) -> bool:
    with db._conn() as conn:
        return conn.execute(
            "UPDATE watch_tokens SET last_used = datetime('now') WHERE token_hash = ?", (g2_api._hash(token),)
        ).rowcount > 0


def status() -> dict:
    """Small enough for a watch: the current run's latest steps, and the latest answer."""
    state = g2_api.feed.snapshot()
    items = list(g2_api.feed.items.values())
    start = next((i for i in range(len(items) - 1, -1, -1) if items[i]["kind"] == "you"), -1)
    steps = [
        {"id": i["id"], "text": i["text"][-200:], "state": "error" if i["kind"] == "error" else i.get("state", "")}
        for i in items[start + 1:] if i["kind"] in ("tool", "text", "error")
    ]
    if not state["busy"]:  # only why it failed, if it did
        steps = steps[-1:] if items and items[-1]["kind"] == "error" else []
    running = [a for a in state["agents"] if a["status"] == "running"]
    return {
        "ok": True,
        "busy": state["busy"],
        "line": (running[0]["line"] if running else "Working") if state["busy"] else "",
        "asked": items[start]["text"][:200] if start >= 0 else "",
        "steps": steps[-MAX_STEPS:],
        "answer": next((i["text"] for i in reversed(items) if i["kind"] == "answer" and i["agent"] == "orchestrator"), ""),
        "prompts": [{k: p[k] for k in ("id", "title", "text", "yes_label", "no_label")} for p in state["prompts"]],
    }


def _app_route(handler, needs_token: bool = True):
    async def wrapped(request):
        blocked = mobile_api._enforce_https_guard(request)
        if blocked is not None:
            return blocked
        if needs_token and not _token_valid(request.headers.get("Authorization", "").removeprefix("Bearer ").strip()):
            return g2_api._error("This iPhone is not connected.", 401)
        return await handler(request)

    return wrapped


async def handle_pair(request):
    body = await g2_api._body(request)
    token = redeem(str(body.get("code", "")), str(body.get("name", "")))
    if token is None:
        return g2_api._error("Wrong or expired code. Get a new one on the Companion page.", 403)
    return web.json_response({"ok": True, "token": token})


async def handle_status(_request):
    return web.json_response(status())


async def handle_message(request):
    return await g2_api.handle_message(request, g2_api.FROM_WATCH)


async def handle_prompt(request):
    return await g2_api.handle_prompt(request, "watch")


async def handle_stop(request):
    return await g2_api.handle_stop(request, "watch")


async def handle_devices(_request):
    with db._conn() as conn:
        rows = conn.execute("SELECT id, name, last_used FROM watch_tokens ORDER BY id DESC").fetchall()
    return web.json_response({"ok": True, "download": DOWNLOAD_URL, "devices": [dict(r) for r in rows]})


async def handle_remove(request):
    with db._conn() as conn:
        count = conn.execute("DELETE FROM watch_tokens WHERE id = ?", (request._json_body.get("id"),)).rowcount
    return web.json_response({"ok": count > 0})


def setup_routes(app: web.Application, *, require_auth, require_auth_csrf, request_origin) -> None:
    _init_db()

    async def handle_pair_code(request):
        _pair.update(code=f"{secrets.randbelow(10**8):08d}", expires=time.monotonic() + g2_api.PAIR_CODE_TTL_S, attempts=0)
        return web.json_response({"ok": True, "code": _pair["code"], "server": request_origin(request)})

    app.router.add_get("/api/watch/devices", require_auth(handle_devices))
    app.router.add_post("/api/watch/pair-code", require_auth_csrf(handle_pair_code))
    app.router.add_post("/api/watch/remove", require_auth_csrf(handle_remove))

    app.router.add_post("/api/watch/pair", _app_route(handle_pair, needs_token=False))
    app.router.add_get("/api/watch/status", _app_route(handle_status))
    app.router.add_post("/api/watch/message", _app_route(handle_message))
    app.router.add_post("/api/watch/prompt", _app_route(handle_prompt))
    app.router.add_post("/api/watch/stop", _app_route(handle_stop))
