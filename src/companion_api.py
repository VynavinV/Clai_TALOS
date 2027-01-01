"""Companion app API: lets Clai use the user's other computers.

The app (companion/) runs in the background on a Mac, Windows or Linux
computer and connects out to TALOS, so that computer opens no ports and needs
no admin rights. It runs as the logged-in user, which is what lets it open
links and apps on their screen as well as run commands.

Endpoints for the app (bearer token, except hello):
    GET  /api/companion/hello                  -> {talos, name}, to find TALOS
    POST /api/companion/pair   {name, platform} -> {url}: where to approve it
    GET  /api/companion/pair                   -> {status: waiting | approved}
    POST /api/companion/jobs   {running, info} -> long-poll: {jobs, cancel}
    POST /api/companion/result {id, result}
    POST /api/companion/leave                  the app was uninstalled

Endpoints for the dashboard's /companion page (session + CSRF):
    GET  /api/companion/devices
    GET  /api/companion/request?code=          -> who is asking
    POST /api/companion/approve {code}
    POST /api/companion/remove  {id}

The app makes up its own token and sends it with the pairing request. It means
nothing until someone logged in to the dashboard approves it, and only its hash
is stored.

The poll is level-triggered. Each one says which jobs the app is running; the
answer is whatever it should start or stop. A lost response is simply repeated.
"""

import asyncio
import base64
import binascii
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import time

from aiohttp import web

import activity_tracker
import app_paths
import db
import mobile_api
import terminal_tools

logger = logging.getLogger("talos.companion")

# The release the download links point to. Same number as in companion/main.go.
VERSION = "0.1.0"
RELEASE_URL = f"https://github.com/VynavinV/Clai_TALOS/releases/download/companion-v{VERSION}"
DOWNLOADS = {
    "macos": "Clai-Companion-macos.zip",
    "windows": "Clai-Companion-windows.exe",
    "linux": "clai-companion-linux-x64.tar.gz",
    "linux_arm": "clai-companion-linux-arm64.tar.gz",
}
PLATFORMS = {"darwin": "macOS", "windows": "Windows", "linux": "Linux"}

PAIR_TTL_S = 600
MAX_PENDING = 20
POLL_S = 25.0
# A sleeping laptop just goes quiet, so silence is the only sign of it.
ONLINE_S = 40.0
# Keeps the stuck-run watchdog from ending a run during a long command.
HEARTBEAT_S = 20.0
DEFAULT_TIMEOUT_S = 120
MAX_TIMEOUT_S = 600
# How long after its own time limit a command may take to report back.
GRACE_S = 30
# Files travel as base64 in one request, which the web server caps at 12 MB.
MAX_FILE_BYTES = 8 * 1024 * 1024

_deps: dict = {}


# ---------------------------------------------------------------------------
# Connected computers and their jobs
# ---------------------------------------------------------------------------

class Job:
    def __init__(self, action: str, args: dict):
        self.id = secrets.token_hex(8)
        self.wire = {"id": self.id, "action": action, "args": args}
        self.started = False
        self.result: asyncio.Future = asyncio.get_running_loop().create_future()


class Link:
    """One computer, as of its latest poll."""

    def __init__(self):
        self.jobs: dict[str, Job] = {}
        self.info: dict = {}
        self.last_seen = float("-inf")
        self.wake = asyncio.Event()

    @property
    def online(self) -> bool:
        return time.monotonic() - self.last_seen < ONLINE_S

    def finish(self, job_id: str, result: dict) -> bool:
        job = self.jobs.pop(job_id, None)
        if job is None or job.result.done():
            return False
        job.result.set_result(result)
        return True

    async def poll(self, running: set[str], wait_s: float) -> dict:
        self.last_seen = time.monotonic()
        # Each poll has its own event. An older poll whose connection died may
        # still be waiting: replacing the event ends it, and its outdated idea
        # of what is running is never acted on.
        self.wake.set()
        mine = self.wake = asyncio.Event()

        for job in list(self.jobs.values()):
            if job.id in running:
                job.started = True
            elif job.started:
                self.finish(job.id, {"error": "The companion app restarted before this finished."})

        deadline = time.monotonic() + wait_s
        while self.wake is mine:
            mine.clear()
            jobs = [job.wire for job in self.jobs.values() if job.id not in running]
            cancel = [job_id for job_id in running if job_id not in self.jobs]
            remaining = deadline - time.monotonic()
            if jobs or cancel or remaining <= 0:
                return {"jobs": jobs, "cancel": cancel}
            try:
                await asyncio.wait_for(mine.wait(), remaining)
            except asyncio.TimeoutError:
                pass
        return {"jobs": [], "cancel": []}

    async def call(self, name: str, action: str, args: dict, timeout_s: float, agent_id: str) -> dict:
        job = Job(action, args)
        self.jobs[job.id] = job
        self.wake.set()
        started = time.monotonic()
        try:
            while True:
                await asyncio.wait({job.result}, timeout=HEARTBEAT_S)
                if job.result.done():
                    return job.result.result()
                if not self.online:
                    return {"error": f"{name} went offline. " + (
                        "This had already started, so check whether it finished." if job.started else "Nothing was run.")}
                if time.monotonic() - started > timeout_s + GRACE_S:
                    return {"error": f"{name} didn't answer in time."}
                await activity_tracker.get_tracker().emit(
                    "working", agent_id, "Still working", f"{name}: {args.get('command') or action}"[:160])
        finally:
            # Also when the run is stopped: the app then stops the command.
            self.jobs.pop(job.id, None)
            self.wake.set()


_links: dict[int, Link] = {}
_pending: dict[str, dict] = {}  # token hash -> {name, platform, code, expires}


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def _init_db() -> None:
    with db._conn() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS companion_devices (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   name TEXT NOT NULL,
                   platform TEXT NOT NULL,
                   token_hash TEXT NOT NULL UNIQUE,
                   created_at TEXT NOT NULL DEFAULT (datetime('now')),
                   last_seen TEXT
               )"""
        )


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _devices() -> list[dict]:
    _init_db()  # prompts and the tool can come before the web server
    with db._conn() as conn:
        rows = conn.execute("SELECT id, name, platform, last_seen FROM companion_devices ORDER BY id").fetchall()
    devices = []
    for row in rows:
        link = _links.get(row["id"])
        devices.append({
            **dict(row), "system": PLATFORMS.get(row["platform"], row["platform"]),
            "online": bool(link and link.online), "info": link.info if link else {},
        })
    return devices


def _add_device(name: str, platform: str, token_hash: str) -> str:
    taken = {d["name"].lower() for d in _devices()}
    unique, number = name, 2
    while unique.lower() in taken:
        unique, number = f"{name} {number}", number + 1
    with db._conn() as conn:
        conn.execute("INSERT INTO companion_devices (name, platform, token_hash) VALUES (?, ?, ?)", (unique, platform, token_hash))
    return unique


def _remove_device(device_id: int) -> bool:
    with db._conn() as conn:
        removed = conn.execute("DELETE FROM companion_devices WHERE id = ?", (device_id,)).rowcount > 0
    link = _links.pop(device_id, None)
    if link:
        for job_id in list(link.jobs):
            link.finish(job_id, {"error": "This computer was removed."})
        link.wake.set()
    return removed


# ---------------------------------------------------------------------------
# The companion_execute tool
# ---------------------------------------------------------------------------

# Tool action -> (what the app calls it, arguments it needs)
_ACTIONS = {
    "run": ("run", ("command",)),
    "open": ("open", ()),
    "read_file": ("read", ("path",)),
    "write_file": ("write", ("path", "content")),
    "copy_from": ("fetch", ("path",)),
    "copy_to": ("store", ("path", "local_path")),
}


def _pick(wanted: str) -> tuple[dict | None, str]:
    """The computer meant by a name, or why there isn't one."""
    devices = _devices()
    if not devices:
        return None, "No computers are connected. The user can add one on the dashboard's Companion page."
    online = [d for d in devices if d["online"]]
    if wanted:
        found = [d for d in devices if d["name"].lower() == wanted.lower()] or [
            d for d in devices if wanted.lower() in f"{d['name']} {d['system']}".lower()]
        if len(found) > 1:
            found = [d for d in found if d["online"]] or found
        if len(found) != 1:
            return None, f"{'Several computers match' if found else 'No computer is called'} {wanted!r}. Known: " + ", ".join(d["name"] for d in devices)
        device = found[0]
    elif len(online) == 1:
        device = online[0]
    elif online:
        return None, "Say which computer. Connected: " + ", ".join(d["name"] for d in online)
    else:
        device = devices[0] if len(devices) == 1 else None
    if device is None or not device["online"]:
        who = device["name"] if device else "Every computer"
        return None, f"{who} is offline: asleep, off Tailscale, or the companion app is paused. Tell the user instead of retrying."
    return device, ""


def _save_copy(result: dict) -> dict:
    """Keep a file fetched from a computer and say where it is."""
    try:
        data = base64.b64decode(result.get("data") or "", validate=True)
    except (binascii.Error, ValueError):
        return {"error": "The file arrived damaged. Try again."}
    name = re.sub(r"[\x00-\x1f\\/:]", "_", str(result.get("name") or "")).strip(". ") or "file"
    folder = app_paths.data_path("logs", "companion", secrets.token_hex(4))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, "wb") as handle:
        handle.write(data)
    return {"local_path": path, "bytes": len(data)}


async def execute(tool_args: dict, agent_id: str = "orchestrator") -> dict:
    """The companion_execute tool."""
    args = {key: value for key, value in tool_args.items() if value is not None}
    action = str(args.pop("action", "")).strip().lower()
    wanted = str(args.pop("computer", "")).strip()
    if action == "list":
        return {"computers": [
            {"name": d["name"], "system": d["system"], "connected": d["online"], **{k: v for k, v in d["info"].items() if k != "version"}}
            for d in _devices()
        ]}
    if action not in _ACTIONS:
        return {"error": f"Unknown action {action!r}. Use list, {', '.join(_ACTIONS)}."}
    remote_action, needed = _ACTIONS[action]
    missing = [key for key in needed if not str(args.get(key, "")).strip() and not (key == "content" and key in args)]
    if missing:
        return {"error": f"{action} needs {' and '.join(missing)}."}
    if action == "open" and not (args.get("target") or args.get("app")):
        return {"error": "open needs a target, an app, or both."}

    device, problem = _pick(wanted)
    if device is None:
        return {"error": problem}

    try:
        timeout_s = max(1, min(int(args.pop("timeout_s", DEFAULT_TIMEOUT_S)), MAX_TIMEOUT_S))
    except (TypeError, ValueError):
        return {"error": "timeout_s must be a number of seconds."}
    args["timeout_s"] = timeout_s

    if action == "copy_to":
        local = os.path.expanduser(str(args.pop("local_path")))
        try:
            if os.path.getsize(local) > MAX_FILE_BYTES:
                return {"error": f"That file is over {MAX_FILE_BYTES // 1024 // 1024} MB. Use `tailscale file cp` instead."}
            with open(local, "rb") as handle:
                args["data"] = base64.b64encode(handle.read()).decode()
        except OSError as exc:
            return {"error": f"Could not read {local} on the TALOS machine: {exc.strerror or exc}"}
        args["name"] = os.path.basename(local)
    elif action == "copy_from":
        args["max_bytes"] = MAX_FILE_BYTES

    result = await _links[device["id"]].call(device["name"], remote_action, args, timeout_s, agent_id)
    if action == "copy_from" and "error" not in result:
        result = _save_copy(result)
    terminal_tools.audit_logger.info(json.dumps({
        "computer": device["name"], "action": action,
        **{k: str(args[k])[:2000] for k in ("command", "target", "app", "path") if k in args},
        "exit_code": result.get("exit_code"), "error": result.get("error"),
    }))
    return {"computer": device["name"], **result}


def prompt_context() -> str:
    """One line for the system prompt, or nothing if no computer was added."""
    devices = _devices()
    if not devices:
        return ""
    return "[Computers] The user's own computers, which you can use with companion_execute: " + ", ".join(
        f"{d['name']} ({d['system']}, {'connected' if d['online'] else 'offline'})" for d in devices)


# ---------------------------------------------------------------------------
# HTTP: the app's side
# ---------------------------------------------------------------------------

def _error(message: str, status: int):
    return web.json_response({"error": message}, status=status)


def _transport_guard(request):
    """HTTPS, or a network that is already private. Tailscale encrypts its own."""
    try:
        if ipaddress.ip_address(request.remote or "") in ipaddress.ip_network("100.64.0.0/10"):
            return None
    except (ValueError, TypeError):
        pass
    return mobile_api._enforce_https_guard(request)


def _bearer(request) -> str:
    """Hash of the app's token, or "" if it sent nothing that could be one."""
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    return _hash(token) if len(token) >= 32 else ""


def _app_route(handler):
    """Routes only an approved computer may use."""
    async def wrapped(request):
        blocked = _transport_guard(request)
        if blocked is not None:
            return blocked
        with db._conn() as conn:
            row = conn.execute("SELECT id, name FROM companion_devices WHERE token_hash = ?", (_bearer(request),)).fetchone()
        if row is None:
            return _error("This computer is not connected to Clai.", 401)
        try:
            body = await request.json()
        except ValueError:
            body = {}
        return await handler(row["id"], body if isinstance(body, dict) else {})

    return wrapped


async def handle_hello(_request):
    return web.json_response({"talos": True, "name": _deps["bot_name"]()})


def _expire_pending() -> None:
    now = time.monotonic()
    for key in [k for k, p in _pending.items() if p["expires"] < now]:
        del _pending[key]


async def handle_pair(request):
    """Ask to be approved. The token only starts to work once someone logged
    in to the dashboard says yes."""
    blocked = _transport_guard(request)
    if blocked is not None:
        return blocked
    token_hash = _bearer(request)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    if not token_hash or not isinstance(body, dict):
        return _error("A token is required.", 400)
    platform = str(body.get("platform", ""))
    if platform not in PLATFORMS:
        return _error("Unknown platform.", 400)
    name = re.sub(r"[\x00-\x1f]", "", str(body.get("name", ""))).strip()[:60] or PLATFORMS[platform]
    _expire_pending()
    _pending.pop(token_hash, None)
    while len(_pending) >= MAX_PENDING:
        del _pending[next(iter(_pending))]
    code = secrets.token_urlsafe(12)
    _pending[token_hash] = {"name": name, "platform": platform, "code": code, "expires": time.monotonic() + PAIR_TTL_S}
    return web.json_response({"ok": True, "url": f"/companion?code={code}"})


async def handle_pair_status(request):
    blocked = _transport_guard(request)
    if blocked is not None:
        return blocked
    token_hash = _bearer(request)
    with db._conn() as conn:
        approved = conn.execute("SELECT 1 FROM companion_devices WHERE token_hash = ?", (token_hash,)).fetchone()
    if approved:
        return web.json_response({"ok": True, "status": "approved"})
    _expire_pending()
    if token_hash in _pending:
        return web.json_response({"ok": True, "status": "waiting"})
    return _error("That request expired.", 404)


_INFO_KEYS = ("version", "user", "home", "shell")


async def handle_jobs(device_id: int, body: dict):
    link = _links.setdefault(device_id, Link())
    info = body.get("info")
    if isinstance(info, dict):
        link.info = {k: str(info[k])[:200] for k in _INFO_KEYS if info.get(k)}
    with db._conn() as conn:
        conn.execute("UPDATE companion_devices SET last_seen = datetime('now') WHERE id = ?", (device_id,))
    running = body.get("running")
    wait_s = POLL_S if body.get("wait", True) else 0
    return web.json_response(await link.poll({str(j) for j in running} if isinstance(running, list) else set(), wait_s))


async def handle_result(device_id: int, body: dict):
    link, result = _links.get(device_id), body.get("result")
    if not isinstance(result, dict):
        return _error("result must be an object", 400)
    # Not wanted any more is fine too: the run was stopped meanwhile.
    return web.json_response({"ok": bool(link and link.finish(str(body.get("id", "")), result))})


async def handle_leave(device_id: int, _body: dict):
    return web.json_response({"ok": _remove_device(device_id)})


# ---------------------------------------------------------------------------
# HTTP: the dashboard's side
# ---------------------------------------------------------------------------

async def handle_devices(_request):
    return web.json_response({
        "ok": True, "version": VERSION, "devices": _devices(),
        "downloads": {platform: f"{RELEASE_URL}/{file}" for platform, file in DOWNLOADS.items()},
    })


def _find_pending(code) -> tuple[str, dict] | tuple[None, None]:
    _expire_pending()
    return next(((key, p) for key, p in _pending.items() if p["code"] == code), (None, None))


async def handle_request(request):
    _, pending = _find_pending(request.query.get("code", ""))
    if pending is None:
        return _error("This request has expired. Open the companion app again.", 404)
    return web.json_response({"ok": True, "name": pending["name"], "system": PLATFORMS[pending["platform"]]})


async def handle_approve(request):
    token_hash, pending = _find_pending(request._json_body.get("code"))
    if pending is None:
        return _error("This request has expired. Open the companion app again.", 404)
    del _pending[token_hash]
    return web.json_response({"ok": True, "name": _add_device(pending["name"], pending["platform"], token_hash)})


async def handle_remove(request):
    device_id = request._json_body.get("id")
    return web.json_response({"ok": isinstance(device_id, int) and _remove_device(device_id)})


def _install_script(filename: str):
    async def handler(request):
        """The one-line installer, filled in with this TALOS's own address."""
        server = _deps["request_origin"](request)
        if not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d+)?|https?://\[[0-9A-Fa-f:]+\](:\d+)?", server):
            return web.Response(status=400, text="Unexpected address.\n")
        with open(os.path.join(app_paths.web_resource_dir(), filename), encoding="utf-8") as handle:
            script = handle.read()
        for key, value in {"SERVER": server, "RELEASE": RELEASE_URL, **{k.upper(): v for k, v in DOWNLOADS.items()}}.items():
            script = script.replace("{{" + key + "}}", value)
        return web.Response(text=script, content_type="text/plain", headers={"Cache-Control": "no-store"})

    return handler


def setup_routes(app: web.Application, *, require_auth, require_auth_csrf, request_origin, bot_name) -> None:
    _deps.update(request_origin=request_origin, bot_name=bot_name)
    _init_db()

    app.router.add_get("/companion/install.sh", _install_script("companion-install.sh"))
    app.router.add_get("/companion/install.ps1", _install_script("companion-install.ps1"))

    app.router.add_get("/api/companion/hello", handle_hello)
    app.router.add_get("/api/companion/pair", handle_pair_status)
    app.router.add_post("/api/companion/pair", handle_pair)
    app.router.add_post("/api/companion/jobs", _app_route(handle_jobs))
    app.router.add_post("/api/companion/result", _app_route(handle_result))
    app.router.add_post("/api/companion/leave", _app_route(handle_leave))

    app.router.add_get("/api/companion/devices", require_auth(handle_devices))
    app.router.add_get("/api/companion/request", require_auth(handle_request))
    app.router.add_post("/api/companion/approve", require_auth_csrf(handle_approve))
    app.router.add_post("/api/companion/remove", require_auth_csrf(handle_remove))
