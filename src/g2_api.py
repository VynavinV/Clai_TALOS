"""Even G2 glasses API: live agent feed, voice, prompts, and stop.

This is its own integration. The Meta glasses app uses /api/mobile and its own
tokens; the G2 app uses /api/g2 and the g2_tokens table, and neither can use
the other's credentials.

Endpoints for the G2 app (bearer token, except pairing):
    POST /api/g2/pair        {code}           -> {token}
    GET  /api/g2/feed        ?since&sig&wait  -> long-poll: items, agents, prompts
    POST /api/g2/message     {text, mode}     mode: replace | add
    POST /api/g2/transcribe  raw PCM s16le 16 kHz mono -> {text}
    POST /api/g2/prompt      {id, answer}     answer: yes | no
    POST /api/g2/stop

Endpoints for the dashboard's /g2 page (session + CSRF):
    GET  /api/g2/devices, POST /api/g2/pair-code, POST /api/g2/devices/revoke

The feed is a long-poll rather than a stream: the Even app moves the plugin to
a different WebView when the phone locks, and a cursor survives that move.
"""

import asyncio
import collections
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import tempfile
import time
import wave

from aiohttp import web

import activity_tracker
import AI
import core
import db
import interrupt_hub
import mobile_api
import panel_popups
import speech_to_text

logger = logging.getLogger("talos.g2")

PAIR_CODE_TTL_S = 600
PAIR_MAX_ATTEMPTS = 5
MAX_MESSAGE_CHARS = 4000
SAMPLE_RATE = 16000
MIN_AUDIO_BYTES = SAMPLE_RATE * 2 * 3 // 10  # 0.3 s
MAX_AUDIO_BYTES = SAMPLE_RATE * 2 * 90       # 90 s
MAX_ITEM_CHARS = 1500
MAX_WAIT_S = 25.0
AGENT_LINGER_S = 300
# Deltas arrive several times a second; the glasses can't redraw that fast.
COALESCE_S = 0.35

_deps: dict = {}


# ---------------------------------------------------------------------------
# Turning activity events into lines that read well on a 576 px display
# ---------------------------------------------------------------------------

_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_MARKS = re.compile(r"(\*\*|__|`{1,3}|^#{1,6}\s+)", re.M)


def plain(text: str, limit: int = MAX_ITEM_CHARS) -> str:
    """Strip markdown the glasses can't render and cap the length."""
    text = _MD_MARKS.sub("", _MD_LINK.sub(r"\1", str(text or "")))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def tool_line(tool: str, args: dict) -> str:
    """`browser open https://…`: the tool name and its first few values."""
    values = [re.sub(r"\s+", " ", str(v)).strip() for v in (args or {}).values()]
    detail = " ".join(v for v in values if v)
    return plain(f"{tool} {detail}", 200)


def result_line(text: str) -> tuple[bool, str]:
    """(ok, summary) for a tool result, which is usually a JSON object."""
    raw = str(text or "").strip()
    try:
        data = json.loads(raw)
    except ValueError:
        # Long results are cut off mid-JSON by the activity tracker.
        return not raw.startswith('{"error"'), plain(re.sub(r'[{}"]+', "", raw), 500)
    if isinstance(data, dict):
        if data.get("error"):
            return False, plain(data["error"], 500)
        for key in ("stdout", "text", "content", "result", "message", "output", "note", "status"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return True, plain(value, 500)
        parts = [f"{k}: {v}" for k, v in data.items() if isinstance(v, (str, int, float, bool)) and v != ""]
        return True, plain(", ".join(parts), 500) or "ok"
    if isinstance(data, list):
        return True, f"{len(data)} results"
    return True, plain(data, 500)


def agent_name(agent_id: str) -> str:
    """sub-research-1a2b3c -> research"""
    match = re.fullmatch(r"sub-(.+)-[0-9a-f]{6}", agent_id)
    return match.group(1) if match else ("Clai" if agent_id == "orchestrator" else agent_id)


class Feed:
    """Condensed activity, addressable by a monotonic cursor.

    An item keeps its `id` when it grows (streamed text) but gets a new `n`, so
    a client asking for everything after its cursor receives the update and
    replaces the item in place.
    """

    def __init__(self, max_items: int = 500):
        self.boot = secrets.token_hex(4)
        self.seq = 0
        self.items: collections.OrderedDict[int, dict] = collections.OrderedDict()
        self.agents: dict[str, dict] = {}
        self._open_text: dict[str, int] = {}
        self._max = max_items
        self._waiters: set[asyncio.Event] = set()

    # -- writing ------------------------------------------------------------

    def _wake(self) -> None:
        for event in self._waiters:
            event.set()

    def push(self, agent: str, kind: str, text: str, ts: float | None = None) -> dict:
        self.seq += 1
        item = {"id": self.seq, "n": self.seq, "agent": agent, "kind": kind,
                "text": str(text)[:MAX_ITEM_CHARS], "ts": ts or time.time()}
        self.items[item["id"]] = item
        while len(self.items) > self._max:
            self.items.popitem(last=False)
        self._wake()
        return item

    def _touch(self, agent_id: str, ts: float, status: str, line: str, parent: str = "") -> None:
        agent = self.agents.get(agent_id)
        if agent is None or (status == "running" and agent["status"] != "running"):
            agent = {"id": agent_id, "name": agent_name(agent_id), "parent": parent or "", "started": ts}
            self.agents[agent_id] = agent
        agent.update(status=status, line=line, last=ts)

    def _stream(self, agent: str, text: str, ts: float) -> None:
        item = self.items.get(self._open_text.get(agent, -1))
        if item is None:
            self._open_text[agent] = self.push(agent, "text", text, ts)["id"]
            return
        # Keep the end: that is the part still being written.
        item["text"] = (item["text"] + text)[-MAX_ITEM_CHARS:]
        self.seq += 1
        item["n"] = self.seq
        self._wake()

    def ingest(self, event: dict) -> None:
        kind, agent, ts = event["type"], event["agent"], event["ts"]
        extra = event.get("extra") or {}
        parent = extra.get("parent_agent", "")

        if kind == "stream":
            if extra.get("kind", "content") == "content":
                self._touch(agent, ts, "running", "Writing", parent)
                self._stream(agent, extra.get("text", ""), ts)
            return

        if kind == "receive":
            self._touch(agent, ts, "running", "Starting")
            self.push(agent, "you", plain(event.get("detail", "")), ts)
        elif kind in ("thinking", "reasoning"):
            self._touch(agent, ts, "running", "Thinking", parent)
            self._wake()
            return
        elif kind == "command":
            line = plain(extra.get("command", ""), 300)
            self._touch(agent, ts, "running", f"$ {line}"[:80], parent)
            self.push(agent, "tool", f"$ {line}", ts)
        elif kind == "tool":
            if extra.get("tool"):
                line = tool_line(extra["tool"], extra.get("tool_args") or {})
                self._touch(agent, ts, "running", line[:80], parent)
                self.push(agent, "tool", line, ts)
        elif kind == "spawn":
            self.push(agent, "tool", plain(f"started agent {event.get('detail', '')}", 200), ts)
        elif kind == "result":
            ok, line = result_line(extra.get("text", ""))
            self.push(agent, "ok" if ok else "error", line, ts)
        elif kind == "blocked":
            self.push(agent, "error", plain(event.get("detail", ""), 300), ts)
        elif kind == "error":
            self.push(agent, "error", plain(event.get("detail") or event.get("label", ""), 300), ts)
            if event.get("label", "").startswith("Subagent"):
                self._touch(agent, ts, "failed", "Failed", parent)
        elif kind == "done":
            answer = plain(extra.get("text", ""))
            if answer:
                item = self.items.get(self._open_text.get(agent, -1))
                if item is not None:
                    self.seq += 1
                    item.update(n=self.seq, kind="answer", text=answer)
                    self._wake()
                else:
                    self.push(agent, "answer", answer, ts)
            self._touch(agent, ts, "done", "Finished", parent)
        # Anything that isn't more streamed text closes the open paragraph.
        self._open_text.pop(agent, None)

    def reply(self, text: str) -> None:
        """Something sent to the user directly. The final answer already
        arrived through the activity feed, so don't show it twice."""
        text = plain(text)
        if not text:
            return
        for item in list(self.items.values())[-6:]:
            if item["kind"] == "answer" and item["text"][:400] == text[:400]:
                return
        self.push("orchestrator", "answer", text)

    # -- reading ------------------------------------------------------------

    def snapshot(self) -> dict:
        """Current agents and prompts. A stopped run never says "done", so
        whether anything is really running comes from core and AI."""
        run_active = any(not t.done() for t in core._ACTIVE_RUNS.values())
        now = time.time()
        for agent_id, agent in list(self.agents.items()):
            if agent["status"] == "running":
                background = AI._BACKGROUND_SUBAGENTS.get(agent_id)
                alive = background["status"] == "running" if background else run_active
                # A run registers itself just before its first event; allow for
                # that gap instead of flashing "stopped".
                if not alive and now - agent["last"] > 2:
                    agent.update(status="stopped", line="Stopped")
            elif now - agent["last"] > AGENT_LINGER_S:
                del self.agents[agent_id]
        prompts = [
            {k: p[k] for k in ("id", "title", "text", "yes_label", "no_label", "expires_ts")}
            for p in panel_popups.hub.pending_list() if p["kind"] == "confirm"
        ]
        agents = sorted(self.agents.values(), key=lambda a: (a["status"] != "running", a["started"]))
        busy = run_active or any(a["status"] == "running" for a in agents)
        sig = hashlib.sha1(json.dumps(
            [busy, [(a["id"], a["status"], a["line"]) for a in agents], [p["id"] for p in prompts]]
        ).encode()).hexdigest()[:12]
        return {"busy": busy, "agents": agents, "prompts": prompts, "sig": sig, "now": now}

    def since(self, cursor: int, limit: int = 200) -> list[dict]:
        fresh = [i for i in self.items.values() if i["n"] > cursor]
        return sorted(fresh, key=lambda i: i["id"])[-limit:]

    async def wait(self, cursor: int, sig: str, wait_s: float) -> dict:
        deadline = time.monotonic() + wait_s
        event = asyncio.Event()
        self._waiters.add(event)
        try:
            while True:
                event.clear()
                state = self.snapshot()
                remaining = deadline - time.monotonic()
                if self.seq > cursor or state["sig"] != sig or remaining <= 0:
                    if remaining > COALESCE_S and wait_s:
                        await asyncio.sleep(COALESCE_S)
                        state = self.snapshot()
                    return {"ok": True, "boot": self.boot, "seq": self.seq, "items": self.since(cursor), **state}
                try:
                    # Prompts and stops don't pass through ingest(): recheck.
                    await asyncio.wait_for(event.wait(), min(remaining, 1.0))
                except asyncio.TimeoutError:
                    pass
        finally:
            self._waiters.discard(event)


feed = Feed()


async def _collect() -> None:
    queue = await activity_tracker.get_tracker().subscribe()
    try:
        while True:
            event = await queue.get()
            try:
                feed.ingest(event)
            except Exception:
                logger.exception("could not add an event to the G2 feed")
    finally:
        await activity_tracker.get_tracker().unsubscribe(queue)


async def _collector_lifecycle(_app):
    task = asyncio.create_task(_collect())
    yield
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


# ---------------------------------------------------------------------------
# Pairing and tokens
# ---------------------------------------------------------------------------

_pair: dict = {}


def _init_db() -> None:
    with db._conn() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS g2_tokens (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   name TEXT NOT NULL,
                   token_hash TEXT NOT NULL UNIQUE,
                   created_at TEXT NOT NULL DEFAULT (datetime('now')),
                   last_used TEXT,
                   revoked INTEGER NOT NULL DEFAULT 0
               )"""
        )


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_pair_code() -> str:
    code = f"{secrets.randbelow(10**8):08d}"
    _pair.clear()
    _pair.update(hash=_hash(code), expires=time.monotonic() + PAIR_CODE_TTL_S, attempts=0)
    return code


def redeem_pair_code(code: str, name: str) -> str | None:
    """Swap a valid code for a token. A code works once, and a handful of
    wrong guesses burns it, which is what makes eight digits enough."""
    if not _pair or time.monotonic() > _pair["expires"]:
        return None
    _pair["attempts"] += 1
    ok = hmac.compare_digest(_pair["hash"], _hash(re.sub(r"\D", "", code)))
    if ok or _pair["attempts"] >= PAIR_MAX_ATTEMPTS:
        _pair.clear()
    if not ok:
        return None
    token = secrets.token_urlsafe(32)
    with db._conn() as conn:
        conn.execute("INSERT INTO g2_tokens (name, token_hash) VALUES (?, ?)", (name[:60] or "Even G2", _hash(token)))
    return token


def _token_valid(token: str) -> bool:
    if not token:
        return False
    with db._conn() as conn:
        return conn.execute(
            "UPDATE g2_tokens SET last_used = datetime('now') WHERE token_hash = ? AND revoked = 0", (_hash(token),)
        ).rowcount > 0


# ---------------------------------------------------------------------------
# HTTP plumbing
# ---------------------------------------------------------------------------

# The packaged app runs from the Even app's own origin. Requests carry a bearer
# token and never cookies, so any origin may ask; without the token it gets 401.
_CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Authorization, Content-Type",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Max-Age": "600",
}


def _error(message: str, status: int):
    return web.json_response({"error": message}, status=status)


def _app_route(handler, needs_token: bool = True):
    async def wrapped(request):
        response = mobile_api._enforce_https_guard(request)
        if response is None and needs_token:
            header = request.headers.get("Authorization", "")
            if not _token_valid(header.removeprefix("Bearer ").strip()):
                response = _error("This device is not paired.", 401)
        if response is None:
            response = await handler(request)
        response.headers.update(_CORS)
        return response

    return wrapped


async def _preflight(_request):
    return web.Response(status=204, headers=_CORS)


async def _body(request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

_run_tasks: set[asyncio.Task] = set()


def _telegram_bot():
    env = _deps["read_env"]()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token or str(env.get("G2_REPLY_TELEGRAM", "1")).strip().lower() in ("0", "false", "off", "no"):
        return None
    from telegram import Bot

    return Bot(token=token)


def build_send_func(user_id: int):
    """Replies go to the glasses. Telegram gets a copy, because links, photos
    and files can't be opened on the display. G2_REPLY_TELEGRAM=0 turns it off."""
    bot = _telegram_bot()

    async def send(message="", voice=False, photo_path=None, document_path=None, caption="", **_):
        text = str(caption or message or "").strip()
        path = photo_path or document_path
        if path:
            label = "photo" if photo_path else "file"
            feed.reply(f"[{label}{' sent to Telegram' if bot else ''}] {text}")
        else:
            feed.reply(text)
        if bot is None:
            return
        try:
            if path:
                with open(path, "rb") as handle:
                    if photo_path:
                        await bot.send_photo(chat_id=user_id, photo=handle, caption=text[:1024] or None)
                    else:
                        await bot.send_document(chat_id=user_id, document=handle, caption=text[:1024] or None)
            else:
                for i in range(0, len(text), 4096):
                    await bot.send_message(chat_id=user_id, text=text[i:i + 4096])
        except Exception as exc:
            logger.warning("Telegram copy of a G2 reply failed: %s", exc)

    return send


async def _run(user_id: int, text: str) -> None:
    send = build_send_func(user_id)
    lock = core.get_user_run_lock(user_id)
    if lock.locked():
        core.interrupt_user_run(user_id)
    async with lock:
        try:
            await core.process_message(user_id, text, send)
        except Exception:
            logger.exception("G2 run failed")
            feed.push("orchestrator", "error", "That failed. Check the TALOS logs.")


async def handle_pair(request):
    body = await _body(request)
    token = redeem_pair_code(str(body.get("code", "")), str(body.get("name", "Even G2")))
    if token is None:
        return _error("Wrong or expired code. Get a new one from the G2 page.", 403)
    return web.json_response({"ok": True, "token": token})


async def handle_feed(request):
    try:
        cursor = int(request.query.get("since", "0"))
        wait_s = min(max(float(request.query.get("wait", "20")), 0.0), MAX_WAIT_S)
    except ValueError:
        return _error("since and wait must be numbers", 400)
    if request.query.get("boot") != feed.boot:
        cursor = 0  # TALOS restarted (or first poll): old cursors mean nothing
        wait_s = 0
    return web.json_response(await feed.wait(cursor, request.query.get("sig", ""), wait_s))


async def handle_message(request):
    body = await _body(request)
    text = str(body.get("text", "")).strip()
    if not text:
        return _error("text is required", 400)
    if len(text) > MAX_MESSAGE_CHARS:
        return _error(f"text too long (max {MAX_MESSAGE_CHARS} characters)", 413)

    answered = panel_popups.answer_from_text(text)
    if answered is not None:
        return web.json_response({"ok": True, "result": "answered", "answer": answered.get("answer")})

    user_id = mobile_api.resolve_primary_user_id()
    if body.get("mode") == "add" and interrupt_hub.inject_message(user_id, text):
        feed.push("orchestrator", "you", plain(text))
        return web.json_response({"ok": True, "result": "added"})

    task = asyncio.create_task(_run(user_id, text))
    _run_tasks.add(task)
    task.add_done_callback(_run_tasks.discard)
    return web.json_response({"ok": True, "result": "started"}, status=202)


async def handle_transcribe(request):
    if (request.content_length or 0) > MAX_AUDIO_BYTES:
        return _error("That recording is too long.", 413)
    pcm = await request.read()
    if len(pcm) > MAX_AUDIO_BYTES:
        return _error("That recording is too long.", 413)
    if len(pcm) < MIN_AUDIO_BYTES:
        return web.json_response({"ok": True, "text": ""})
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        with wave.open(path, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            out.writeframes(pcm[: len(pcm) // 2 * 2])
        text = await speech_to_text.transcribe(path, language="en")
    except speech_to_text.SpeechToTextUnavailable as exc:
        return _error(str(exc), 503)
    except Exception:
        logger.exception("G2 transcription failed")
        return _error("Transcription failed. Check the TALOS logs.", 500)
    finally:
        os.unlink(path)
    return web.json_response({"ok": True, "text": text})


async def handle_prompt(request):
    body = await _body(request)
    result = panel_popups.hub.respond(str(body.get("id", "")), str(body.get("answer", "")), via="glasses")
    return web.json_response(result, status=200 if result.get("ok") else 409)


async def handle_stop(_request):
    result = core.stop_all_runs()
    if result["run_stopped"] or result["agents_stopped"]:
        feed.push("orchestrator", "error", "Stopped from the glasses.")
    return web.json_response({"ok": True, **result})


# ---------------------------------------------------------------------------
# Dashboard side
# ---------------------------------------------------------------------------

async def handle_devices(_request):
    with db._conn() as conn:
        rows = conn.execute(
            "SELECT id, name, created_at, last_used FROM g2_tokens WHERE revoked = 0 ORDER BY id DESC"
        ).fetchall()
    return web.json_response({"ok": True, "devices": [dict(r) for r in rows]})


async def handle_pair_code(request):
    return web.json_response({
        "ok": True, "code": new_pair_code(), "expires_s": PAIR_CODE_TTL_S, "server": _deps["request_origin"](request),
    })


async def handle_revoke(request):
    with db._conn() as conn:
        count = conn.execute(
            "UPDATE g2_tokens SET revoked = 1 WHERE id = ?", (request._json_body.get("id"),)
        ).rowcount
    return web.json_response({"ok": count > 0})


def setup_routes(app: web.Application, *, require_auth, require_auth_csrf, read_env, request_origin) -> None:
    _deps.update(read_env=read_env, request_origin=request_origin)
    _init_db()
    app.cleanup_ctx.append(_collector_lifecycle)

    app.router.add_get("/api/g2/devices", require_auth(handle_devices))
    app.router.add_post("/api/g2/pair-code", require_auth_csrf(handle_pair_code))
    app.router.add_post("/api/g2/devices/revoke", require_auth_csrf(handle_revoke))

    app.router.add_post("/api/g2/pair", _app_route(handle_pair, needs_token=False))
    app.router.add_get("/api/g2/feed", _app_route(handle_feed))
    app.router.add_post("/api/g2/message", _app_route(handle_message))
    app.router.add_post("/api/g2/transcribe", _app_route(handle_transcribe))
    app.router.add_post("/api/g2/prompt", _app_route(handle_prompt))
    app.router.add_post("/api/g2/stop", _app_route(handle_stop))
    for path in ("pair", "feed", "message", "transcribe", "prompt", "stop"):
        app.router.add_route("OPTIONS", f"/api/g2/{path}", _preflight)
