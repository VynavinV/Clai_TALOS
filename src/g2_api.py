"""Even G2 glasses API: live agent feed, voice, prompts, and stop.

This is its own integration. The Meta glasses app uses /api/mobile and its own
tokens; the G2 app uses /api/g2 and the g2_tokens table, and neither can use
the other's credentials.

Endpoints for the G2 app (bearer token, except pairing):
    POST /api/g2/pair        {code}           -> {token}
    GET  /api/g2/feed        ?since&sig&wait  -> long-poll: items, agents, prompts
    POST /api/g2/message     {text, mode}     mode: replace | add
    POST /api/g2/dictate     ?id&from&final  new PCM s16le 16 kHz mono -> {text}
    POST /api/g2/transcribe  the whole recording at once (app 0.1.0)
    POST /api/g2/prompt      {id, answer}     answer: yes | no
    POST /api/g2/stop
    GET  /api/g2/card        ?id&page         -> picture tiles of a card
    GET  /api/g2/home                         -> smart home devices
    POST /api/g2/home        {id}             switch one, or run a scene

For the Even app itself, which sends no login. The packed app carries a key in
the address instead (see _ext_key):
    GET  /api/g2/ext/{key}/widget             -> the dashboard widget
    POST /api/g2/ext/{key}/notify {receivedIds} -> the next alert

Endpoints for the Even G2 section of Settings (session + CSRF):
    GET  /api/g2/devices, POST /api/g2/pair-code, POST /api/g2/devices/revoke
    GET  /api/g2/ext-key, POST /api/g2/ext-key (a new one)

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
import time

from aiohttp import web

import activity_tracker
import AI
import core
import db
import g2_cards
import homeassistant
import interrupt_hub
import mobile_api
import panel_popups
import speech_to_text

logger = logging.getLogger("talos.g2")

PAIR_CODE_TTL_S = 600
PAIR_MAX_ATTEMPTS = 5
MAX_MESSAGE_CHARS = 4000
MAX_AUDIO_BYTES = speech_to_text.BYTES_PER_S * 130
DICTATION_IDLE_S = 120
MAX_DICTATIONS = 4
MAX_ITEM_CHARS = 1500
MAX_WAIT_S = 25.0
AGENT_LINGER_S = 300
# The app asks for news at least this often while it is open.
ONLINE_S = 45
# Runs shorter than this finish while you are still looking.
ALERT_AFTER_S = 60
# Marks a request spoken on the glasses, so Clai knows what the user sees.
FROM_GLASSES = "[From my Even G2 glasses] "
FROM_WATCH = "[From my Apple Watch or iPhone] "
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
    text = re.sub(r"^\s*[-*+]\s+", "• ", text, flags=re.M)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# What a tool is doing, in the words you'd use, and the argument worth showing.
_STEPS = {
    "web_search": ("Search the web", ("query",)),
    "scrape_url": ("Read page", ("url",)),
    "read_file": ("Read", ("path",)),
    "write_file": ("Write", ("path",)),
    "edit_file": ("Edit", ("path",)),
    "email_execute": ("Email", ("action", "query", "subject")),
    "google_execute": ("Google", ("action", "query")),
    "homeassistant_execute": ("Smart home", ("action", "entity_id")),
    "send_telegram_message": ("Message you", ("message", "text")),
    "send_telegram_photo": ("Send photo", ("caption", "path")),
    "send_telegram_document": ("Send file", ("caption", "path")),
    "send_telegram_screenshot": ("Send screenshot", ("caption",)),
    "send_voice_message": ("Send voice message", ("text",)),
    "search_memories": ("Search memory", ("query",)),
    "save_memory": ("Remember", ("content", "text")),
    "schedule_cron": ("Schedule", ("name",)),
    "panel_popup": ("Ask you", ("question", "title")),
    "subagent_status": ("Check on agents", ()),
    "glasses_show": ("Show on glasses", ("title",)),
    "companion_execute": ("On your computer", ("action", "command", "app", "target", "path")),
}


def tool_step(tool: str, args: dict) -> tuple[str, str]:
    """("Search the web", "even g2 sdk")"""
    args = args or {}
    label, keys = _STEPS.get(tool, (tool.removesuffix("_execute").replace("_", " ").capitalize(), tuple(args)))
    values = [re.sub(r"\s+", " ", str(args.get(k) or "")).strip() for k in keys]
    detail = " ".join(v for v in values if v)
    # Paths and addresses: the end of one and the site of the other say it all.
    detail = re.sub(r"https?://(?:www\.)?([^/\s]+)\S*", r"\1", detail)
    if tool in ("read_file", "write_file", "edit_file"):
        detail = detail.rsplit("/", 1)[-1]
    return label, plain(detail, 160)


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
        self._open_steps: dict[str, list[tuple[str, int]]] = {}
        self._max = max_items
        self.cards: collections.OrderedDict[str, dict] = collections.OrderedDict()
        self.alerts = g2_cards.Alerts()
        self.last_poll = 0.0
        self._waiters: set[asyncio.Event] = set()

    # -- writing ------------------------------------------------------------

    def _wake(self) -> None:
        for event in self._waiters:
            event.set()

    def push(self, agent: str, kind: str, text: str, ts: float | None = None, **fields) -> dict:
        self.seq += 1
        item = {"id": self.seq, "n": self.seq, "agent": agent, "kind": kind,
                "text": str(text)[:MAX_ITEM_CHARS], "ts": ts or time.time(), **fields}
        self.items[item["id"]] = item
        while len(self.items) > self._max:
            self.items.popitem(last=False)
        self._wake()
        return item

    def _update(self, item: dict, **fields) -> None:
        self.seq += 1
        item.update(n=self.seq, **fields)
        self._wake()

    def _step(self, agent: str, tool: str, label: str, detail: str, ts: float) -> None:
        item = self.push(agent, "tool", f"{label} {detail}".strip(), ts, label=label, detail=detail, state="running", out="")
        self._open_steps.setdefault(agent, []).append((tool, item["id"]))

    def _finish_step(self, agent: str, tool: str, ok: bool, out: str, ts: float) -> None:
        """A result belongs to the oldest unfinished call of the same tool."""
        steps = self._open_steps.get(agent, [])
        match = next((s for s in steps if s[0] == tool), None)
        item = self.items.get(match[1]) if match else None
        if match:
            steps.remove(match)
        if item is not None:
            self._update(item, state="ok" if ok else "error", out=out)
        elif not ok:
            self.push(agent, "error", out, ts)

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
        self._update(item, text=(item["text"] + text)[-MAX_ITEM_CHARS:])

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
            said = str(event.get("detail", ""))
            if not said.startswith(core.FOLLOWUP_PREFIX):
                self.push(agent, "you", plain(said.removeprefix(FROM_GLASSES).removeprefix(FROM_WATCH)), ts)
        elif kind in ("thinking", "reasoning"):
            self._touch(agent, ts, "running", "Thinking", parent)
            self._wake()
            return
        elif kind == "command":
            self._touch(agent, ts, "running", "Run", parent)
            self._step(agent, "execute_command", "Run", plain(extra.get("command", ""), 300), ts)
        elif kind == "tool":
            if extra.get("tool"):
                label, detail = tool_step(extra["tool"], extra.get("tool_args") or {})
                self._touch(agent, ts, "running", label, parent)
                self._step(agent, extra["tool"], label, detail, ts)
        elif kind == "spawn":
            self._step(agent, "spawn_subagent", "Start agent", plain(event.get("detail", ""), 160), ts)
        elif kind == "result":
            ok, line = result_line(extra.get("text", ""))
            self._finish_step(agent, extra.get("tool", ""), ok, line, ts)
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
                    self._update(item, kind="answer", text=answer)
                else:
                    self.push(agent, "answer", answer, ts)
            if agent == "orchestrator":
                self._announce(ts, answer)
            self._touch(agent, ts, "done", "Finished", parent)
            self._open_steps.pop(agent, None)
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

    @property
    def online(self) -> bool:
        return time.time() - self.last_poll < ONLINE_S

    def _announce(self, ts: float, answer: str) -> None:
        """A long run finished while the app was closed."""
        run = self.agents.get("orchestrator")
        if self.online or not run or ts - run["started"] < ALERT_AFTER_S:
            return
        request = next((i["text"] for i in reversed(self.items.values()) if i["kind"] == "you"), "")
        self.alerts.add(f"done-{self.boot}-{self.seq}", "Clai finished", "\n".join(filter(None, (request[:120], answer[:400]))))

    # -- cards ----------------------------------------------------------------

    def show(self, card: dict, alert: bool = False) -> dict:
        """Add a card, or replace the one with the same id."""
        self.seq += 1
        card = {**card, "id": card["id"] or f"card-{self.seq}", "n": self.seq, "ts": time.time(), "alert": alert}
        before = self.cards.pop(card["id"], None)
        # A card being redrawn keeps its old picture until the new one is ready.
        old = before["tiles"] if before and card["kind"] == before["kind"] == "html" else []
        card["tiles"] = card.get("tiles") or old
        card["pages"] = len(card["tiles"])
        self.cards[card["id"]] = card
        while len(self.cards) > g2_cards.MAX_CARDS:
            self.cards.popitem(last=False)
        if alert and not self.online:
            self.alerts.add(f"card-{self.boot}-{self.seq}", card["title"], f"{card['text'] or 'Clai has something to show you.'}")
        self._wake()
        return card

    def clear_card(self, card_id: str = "") -> int:
        gone = [card_id] if card_id in self.cards else [] if card_id else list(self.cards)
        for key in gone:
            del self.cards[key]
        if gone:
            self.seq += 1
            self._wake()
        return len(gone)

    async def draw_card(self, card: dict) -> None:
        """Pictures follow a moment after the card's text."""
        try:
            tiles = await g2_cards.draw(card)
        except Exception as exc:
            logger.warning("could not draw a %s card: %s", card["kind"], str(exc)[:300])
            self.seq += 1
            text = "This picture couldn't be drawn." if card["text"] == "Drawing…" else card["text"]
            card.update(n=self.seq, text=text, tiles=[], pages=0)
            self._wake()
            return
        if self.cards.get(card["id"]) is card:  # not replaced meanwhile
            self.seq += 1
            card.update(n=self.seq, tiles=tiles, pages=len(tiles))
            self._wake()

    def cards_since(self, cursor: int) -> list[dict]:
        return [{k: v for k, v in c.items() if k not in ("tiles", "html", "points", "zoom")} for c in self.cards.values() if c["n"] > cursor]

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
                    return {"ok": True, "boot": self.boot, "seq": self.seq, "items": self.since(cursor),
                            "cards": self.cards_since(cursor), "card_ids": list(self.cards), "home": _home_ready(), **state}
                try:
                    # Prompts and stops don't pass through ingest(): recheck.
                    await asyncio.wait_for(event.wait(), min(remaining, 1.0))
                except asyncio.TimeoutError:
                    pass
        finally:
            self._waiters.discard(event)


feed = Feed()


_speech_warmed = False


async def _warm_speech() -> None:
    """Load the speech model once glasses connect, so the first words of the
    first dictation don't wait for it."""
    global _speech_warmed
    if _speech_warmed:
        return
    _speech_warmed = True
    try:
        await asyncio.to_thread(speech_to_text._load_engine)
    except Exception as exc:
        logger.warning("speech model not ready: %s", exc)


_background: set[asyncio.Task] = set()


def _spawn(work) -> None:
    task = asyncio.create_task(work)
    _background.add(task)
    task.add_done_callback(_background.discard)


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
    async def tidy():
        while True:
            await asyncio.sleep(60)
            await g2_cards.close_idle_browser()

    tasks = [asyncio.create_task(_collect()), asyncio.create_task(tidy())]
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await g2_cards.close_browser()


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
        conn.execute("CREATE TABLE IF NOT EXISTS g2_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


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


async def _run(user_id: int, text: str, source: str) -> None:
    send = build_send_func(user_id)
    lock = core.get_user_run_lock(user_id)
    if lock.locked():
        core.interrupt_user_run(user_id)
    async with lock:
        try:
            await core.process_message(user_id, source + text, send)
        except Exception:
            logger.exception("G2 run failed")
            feed.push("orchestrator", "error", "That failed. Check the TALOS logs.")


async def handle_pair(request):
    body = await _body(request)
    token = redeem_pair_code(str(body.get("code", "")), str(body.get("name", "Even G2")))
    if token is None:
        return _error("Wrong or expired code. Get a new one under Settings, Even G2.", 403)
    return web.json_response({"ok": True, "token": token})


async def handle_feed(request):
    try:
        cursor = int(request.query.get("since", "0"))
        wait_s = min(max(float(request.query.get("wait", "20")), 0.0), MAX_WAIT_S)
    except ValueError:
        return _error("since and wait must be numbers", 400)
    feed.last_poll = time.time()
    if request.query.get("boot") != feed.boot:
        cursor = 0  # TALOS restarted (or first poll): old cursors mean nothing
        wait_s = 0
        _spawn(_warm_speech())
    return web.json_response(await feed.wait(cursor, request.query.get("sig", ""), wait_s))


async def handle_message(request, source: str = FROM_GLASSES):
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

    _spawn(_run(user_id, text, source))
    return web.json_response({"ok": True, "result": "started"}, status=202)


_dictations: dict[str, dict] = {}


def _new_dictation() -> speech_to_text.Dictation:
    # Naming the assistant stops "Hey Clai" from being heard as "Hey Clay".
    return speech_to_text.Dictation(hint="Hey Clai, can you help me with this?")


async def _speech(work):
    """Run a transcription off the event loop, with errors the app can show."""
    try:
        return web.json_response({"ok": True, "text": await asyncio.to_thread(work)})
    except speech_to_text.SpeechToTextUnavailable as exc:
        return _error(str(exc), 503)
    except Exception:
        logger.exception("G2 transcription failed")
        return _error("Transcription failed. Check the TALOS logs.", 500)


async def handle_dictate(request):
    """One step of a live dictation: append new audio, return the text so far.

    `from` is where this audio starts, so a request the phone retries after a
    dropped connection doesn't add the same words twice.
    """
    now = time.monotonic()
    for key in [k for k, d in _dictations.items() if now - d["used"] > DICTATION_IDLE_S]:
        del _dictations[key]
    session_id = request.query.get("id", "")
    try:
        start = int(request.query.get("from", "0"))
    except ValueError:
        start = -1
    if not re.fullmatch(r"[\w-]{8,64}", session_id) or start < 0:
        return _error("id and from are required", 400)

    audio = await request.read()
    session = _dictations.get(session_id)
    if session is None:
        if start:
            return _error("That recording was lost. Try again.", 409)
        while len(_dictations) >= MAX_DICTATIONS:
            del _dictations[min(_dictations, key=lambda k: _dictations[k]["used"])]
        session = _dictations[session_id] = {"live": _new_dictation(), "lock": asyncio.Lock(), "used": now}
    session["used"] = now
    final = request.query.get("final") == "1"
    async with session["lock"]:
        pcm = session["live"].pcm
        if start > len(pcm):
            return _error("That recording was lost. Try again.", 409)
        if start + len(audio) > MAX_AUDIO_BYTES:
            return _error("That recording is too long.", 413)
        pcm[start:] = audio
        response = await _speech(lambda: session["live"].text(final))
    if final:
        _dictations.pop(session_id, None)
    return response


async def handle_transcribe(request):
    pcm = await request.read()
    if len(pcm) > MAX_AUDIO_BYTES:
        return _error("That recording is too long.", 413)
    dictation = _new_dictation()
    dictation.pcm.extend(pcm)
    return await _speech(lambda: dictation.text(final=True))


async def handle_prompt(request, via: str = "glasses"):
    body = await _body(request)
    result = panel_popups.hub.respond(str(body.get("id", "")), str(body.get("answer", "")), via=via)
    return web.json_response(result, status=200 if result.get("ok") else 409)


async def handle_stop(_request, via: str = "glasses"):
    result = core.stop_all_runs()
    if result["run_stopped"] or result["agents_stopped"]:
        feed.push("orchestrator", "error", f"Stopped from the {via}.")
    return web.json_response({"ok": True, **result})


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------

def _paired() -> bool:
    with db._conn() as conn:
        return conn.execute("SELECT 1 FROM g2_tokens WHERE revoked = 0 LIMIT 1").fetchone() is not None


async def show_tool(args: dict) -> dict:
    """The glasses_show tool."""
    if str(args.get("action") or "show").strip().lower() == "clear":
        return {"status": "cleared", "cards": feed.clear_card(str(args.get("id") or "").strip())}
    if not _paired():
        return {"error": "No Even G2 glasses are paired. The user can pair them under Settings, Even G2."}
    try:
        card = g2_cards.make_card(args)
    except ValueError as exc:
        return {"error": str(exc)}
    if card["kind"] in ("number", "line"):
        card["tiles"] = await g2_cards.draw(card)  # takes a few milliseconds
    card = feed.show(card, alert=args.get("alert") is True)
    if card["kind"] == "html":
        _spawn(feed.draw_card(card))
    if feed.online:
        return {"status": "shown", "id": card["id"], "note": "On the glasses now. Send the same id to update it in place."}
    return {"status": "saved", "id": card["id"], "note": "The glasses app is closed. The card is waiting under Cards."
            + (" An alert was queued." if card["alert"] else " Use alert=true if they should be told right away.")}


def mirror_popup(popup: dict) -> None:
    """A Panel card, redrawn for the glasses."""
    if not _paired():
        return
    # Made for a tablet, so it is laid out narrower and enlarged.
    card = {**g2_cards.make_card({"id": f"panel-{popup['id']}", "kind": "html", "title": popup["title"],
                                  "html": popup["html"], "text": popup.get("text")}), "zoom": 1.25}
    _spawn(feed.draw_card(feed.show(card)))


async def handle_card(request):
    card = feed.cards.get(request.query.get("id", ""))
    page = request.query.get("page", "0")
    if card is None or not page.isdecimal() or int(page) >= len(card["tiles"]):
        return _error("That card is gone.", 404)
    return web.json_response({"ok": True, "tiles": card["tiles"][int(page)]})


# ---------------------------------------------------------------------------
# Smart home
# ---------------------------------------------------------------------------

_HOME_DOMAINS = ("light", "scene", "switch", "fan", "input_boolean", "script")
MAX_HOME_DEVICES = 60


def _home_ready() -> bool:
    return homeassistant.is_enabled() and homeassistant.is_configured()


async def _home_devices() -> dict:
    result = await homeassistant.get_states()
    if not result.get("ok"):
        return {"error": result.get("error") or "Home Assistant is not reachable."}
    devices = [
        {"id": e["entity_id"], "name": plain(e["name"], 60), "action": e["action"],
         "state": "" if e["action"] == "run" else "On" if e["state"] == "on" else "Off" if e["state"] == "off" else plain(e["state"], 20)}
        for e in result["entities"] if e["domain"] in _HOME_DOMAINS and (e["action"] == "run" or e["state"] not in ("unavailable", "unknown"))
    ]
    devices.sort(key=lambda d: (_HOME_DOMAINS.index(d["id"].split(".")[0]), d["name"].lower()))
    return {"ok": True, "devices": devices[:MAX_HOME_DEVICES]}


async def handle_home(request):
    result = await _home_devices()
    if request.method == "POST" and "error" not in result:
        wanted = (await _body(request)).get("id")
        device = next((d for d in result["devices"] if d["id"] == wanted), None)
        if device is None:
            return _error("That device isn't available.", 404)
        # Say which way instead of "toggle": a repeated request does no harm.
        service = "turn_off" if device["state"] == "On" else "turn_on"
        done = await homeassistant.call_service(device["id"].split(".")[0], service, device["id"])
        if not done.get("ok"):
            return _error(done.get("error") or "That didn't work.", 502)
        if device["action"] != "run":
            device["state"] = "Off" if service == "turn_off" else "On"
    return web.json_response(result, status=502 if "error" in result else 200)


# ---------------------------------------------------------------------------
# Dashboard widget and alerts, fetched by the Even app
# ---------------------------------------------------------------------------

def _ext_key(new: bool = False) -> str:
    """The Even app can't log in for a widget, so the address it was packed
    with holds a secret. It reads status text and alerts, nothing else."""
    with db._conn() as conn:
        row = None if new else conn.execute("SELECT value FROM g2_settings WHERE key = 'ext_key'").fetchone()
        if row:
            return row["value"]
        key = secrets.token_urlsafe(24)
        conn.execute("INSERT OR REPLACE INTO g2_settings (key, value) VALUES ('ext_key', ?)", (key,))
        return key


def _ext_route(handler):
    async def wrapped(request):
        response = mobile_api._enforce_https_guard(request)
        if response is None:
            ok = hmac.compare_digest(_hash(request.match_info["key"]), _hash(_ext_key()))
            response = await handler(request) if ok else _error("Not found", 404)
        response.headers["Cache-Control"] = "no-store"
        return response

    return wrapped


def widget_view() -> dict:
    """What the widget says, as finished text."""
    if not _paired():
        return {"status": "Not paired", "time": "", "detail": "Open Clai and pair your phone.", "last": "", "face": g2_cards.face("ready")}
    state = feed.snapshot()
    items = list(feed.items.values())
    running = [a for a in state["agents"] if a["status"] == "running"]
    request = next((i for i in reversed(items) if i["kind"] == "you"), None)
    answer = next((i for i in reversed(items) if i["kind"] == "answer" and i["agent"] == "orchestrator"), None)
    mood, status, detail = "ready", "Ready", ""
    if state["prompts"]:
        mood, status, detail = "asking", "Needs your answer", state["prompts"][0]["text"] or state["prompts"][0]["title"]
    elif state["busy"]:
        mood, status = "working", f"{len(running)} agents working" if len(running) > 1 else "Working"
        step = next((i for i in reversed(items) if i["kind"] == "tool" and i["state"] == "running"), None)
        detail = f"{step['label']} {step['detail']}" if step else request["text"] if request else ""
    elif request:
        detail = f"You: {request['text']}"
    last = answer["text"] if answer and not state["prompts"] else ""
    return {"status": status, "time": time.strftime("Updated %H:%M"), "detail": plain(detail, 110), "last": plain(last, 220).replace("\n", " "),
            "face": g2_cards.face(mood)}


async def handle_widget(_request):
    return web.json_response(await asyncio.to_thread(widget_view))


async def handle_notify(request):
    received = (await _body(request)).get("receivedIds")
    questions = [p for p in panel_popups.hub.pending_list() if p["kind"] == "confirm"]
    alert = feed.alerts.next(received if isinstance(received, list) else [], questions) if _paired() else None
    return web.json_response({"notification": {"available": True, **alert} if alert else {"available": False}})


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


async def handle_ext_key(request):
    return web.json_response({"ok": True, "key": _ext_key(new=request.method == "POST"), "server": _deps["request_origin"](request)})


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

    app.router.add_get("/api/g2/ext-key", require_auth(handle_ext_key))
    app.router.add_post("/api/g2/ext-key", require_auth_csrf(handle_ext_key))

    app.router.add_get("/api/g2/ext/{key}/widget", _ext_route(handle_widget))
    app.router.add_post("/api/g2/ext/{key}/notify", _ext_route(handle_notify))

    app.router.add_post("/api/g2/pair", _app_route(handle_pair, needs_token=False))
    app.router.add_get("/api/g2/feed", _app_route(handle_feed))
    app.router.add_post("/api/g2/message", _app_route(handle_message))
    app.router.add_post("/api/g2/dictate", _app_route(handle_dictate))
    app.router.add_post("/api/g2/transcribe", _app_route(handle_transcribe))
    app.router.add_post("/api/g2/prompt", _app_route(handle_prompt))
    app.router.add_post("/api/g2/stop", _app_route(handle_stop))
    app.router.add_get("/api/g2/card", _app_route(handle_card))
    app.router.add_get("/api/g2/home", _app_route(handle_home))
    app.router.add_post("/api/g2/home", _app_route(handle_home))
    for path in ("pair", "feed", "message", "dictate", "transcribe", "prompt", "stop", "card", "home"):
        app.router.add_route("OPTIONS", f"/api/g2/{path}", _preflight)
