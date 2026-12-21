"""
Lightweight project gateway — serves static files from the projects directory.

No Express.js, no Node.js, no extra processes. Just aiohttp routes added
to the existing web server. The bot creates files with write_file, and
they're instantly accessible at /projects/<name>/.

Config lives in projects/gateway.json (auto-created on first run).
"""

import os
import json
import logging
import mimetypes
import html as html_mod
import sys
import time
import asyncio
from aiohttp import web

import app_paths

logger = logging.getLogger("talos.gateway")

_base_url: str | None = None


def _resolve_tailscale_bin() -> str | None:
    import shutil

    configured = str(os.getenv("TAILSCALE_BIN", "")).strip().strip('"')
    candidates: list[str] = [configured] if configured else []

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
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def _get_base_url() -> str:
    """Return the public base URL (Tailscale Funnel) or fall back to localhost."""
    global _base_url
    if _base_url is not None:
        return _base_url

    import subprocess

    # Try Tailscale hostname first
    tailscale_bin = _resolve_tailscale_bin()
    if tailscale_bin:
        try:
            result = subprocess.run(
                [tailscale_bin, "status", "--json"],
                capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                import json as _json
                data = _json.loads(result.stdout)
                dns_name = data.get("Self", {}).get("DNSName", "").rstrip(".")
                if dns_name:
                    # Check if funnel is active
                    fn = subprocess.run(
                        [tailscale_bin, "funnel", "status"],
                        capture_output=True, text=True, timeout=5
                    )
                    port = os.getenv("WEB_PORT", "8080")
                    if fn.returncode == 0 and port in fn.stdout:
                        _base_url = f"https://{dns_name}"
                        return _base_url
                    _base_url = f"http://{dns_name}:{port}"
                    return _base_url
        except Exception:
            pass

    port = os.getenv("WEB_PORT", "8080")
    _base_url = f"http://localhost:{port}"
    return _base_url


def get_full_url(path: str) -> str:
    """Build a full URL for a project path."""
    return f"{_get_base_url()}{path}"


# Default: projects/ inside the repo. Override with PROJECTS_DIR env var.
def _get_projects_dir() -> str:
    from_env = os.getenv("PROJECTS_DIR", "").strip()
    if from_env:
        return os.path.expanduser(from_env)
    return app_paths.projects_dir()


def _get_config_path() -> str:
    return os.path.join(_get_projects_dir(), "gateway.json")


def _load_config() -> dict:
    path = _get_config_path()
    if os.path.isfile(path):
        try:
            with open(path, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"projects": {}}


def _save_config(config: dict) -> None:
    path = _get_config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(config, f, indent=2)


# Persistent state file (survives restart within same projects dir)
_COOP_STATE_PATH = os.path.join(_get_projects_dir(), "coop_state.json")


def _load_coop_state() -> dict:
    """Load co-op state from persistent storage."""
    if os.path.isfile(_COOP_STATE_PATH):
        try:
            with open(_COOP_STATE_PATH, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"enabled": False, "peers": {}}


def _save_coop_state(state: dict) -> None:
    """Save co-op state to persistent storage."""
    os.makedirs(os.path.dirname(_COOP_STATE_PATH), exist_ok=True)
    with open(_COOP_STATE_PATH, "w") as f:
        json.dump(state, f, indent=2)


_heartbeat_task: asyncio.Task | None = None


def _start_coop_heartbeat() -> None:
    """Start the background co-op heartbeat task (1-minute ping)."""
    global _heartbeat_task
    if _heartbeat_task is not None:
        return
    _heartbeat_task = asyncio.ensure_future(_coop_heartbeat_loop())


def init() -> None:
    """Initialize gateway background tasks."""
    _start_coop_heartbeat()


async def _coop_heartbeat_loop() -> None:
    """Send POST /api/coop/ping every 60 seconds while co-op is enabled."""
    while True:
        await asyncio.sleep(60)
        async with _coop_lock:
            if not _coop_enabled:
                continue
        # Get our base URL to use as peer_id
        base_url = _get_base_url()
        peer_id = base_url  # Tailscale DNS + port combo
        async with _coop_lock:
            _coop_peers[peer_id] = time.time()
            _save_coop_state({"enabled": _coop_enabled, "peers": _coop_peers})


_task_queue: dict[str, dict] = {}  # task_id -> {"goal": str, "claimed_by": str | None, "claimed_at": float | None, "created_at": float}
_task_lock = asyncio.Lock()


def _start_coop_task_coordination() -> None:
    """No-op placeholder for task coordination startup. Peers are discovered via heartbeat."""
    pass


async def _coop_claim_task(task_id: str, peer_id: str) -> dict | None:
    """Try to claim a task. Returns task info if claimed, None if already claimed."""
    async with _task_lock:
        if task_id in _task_queue:
            task = _task_queue[task_id]
            if task.get("claimed_by") == peer_id:
                return task  # Already claimed by this peer
            if task.get("claimed_at") is None or time.time() - task.get("claimed_at", 0) > 300:
                # Last-write-wins: if not claimed in 5 min, or re-claim
                task["claimed_by"] = peer_id
                task["claimed_at"] = time.time()
                return task
            return None  # Already claimed by another peer (newer)
        # First claim
        _task_queue[task_id] = {
            "goal": "",
            "claimed_by": peer_id,
            "claimed_at": time.time(),
            "created_at": time.time(),
        }
        return _task_queue[task_id]


async def _coop_release_task(task_id: str, peer_id: str) -> None:
    """Release a task claim, allowing other peers to claim it."""
    async with _task_lock:
        if task_id in _task_queue and _task_queue[task_id].get("claimed_by") == peer_id:
            _task_queue[task_id]["claimed_by"] = None
            _task_queue[task_id]["claimed_at"] = None


async def _coop_list_tasks(peer_id: str) -> list[dict]:
    """List tasks visible to this peer (unclaimed or claimed by them)."""
    async with _task_lock:
        result = []
        for task_id, task in _task_queue.items():
            claimed = task.get("claimed_by")
            if claimed is None or claimed == peer_id:
                result.append({**task, "task_id": task_id})
        return result
    """Ensure the projects directory and config exist."""
    global _base_url
    _base_url = None  # Re-detect on next use
    projects_dir = _get_projects_dir()
    os.makedirs(projects_dir, exist_ok=True)
    config_path = _get_config_path()
    if not os.path.isfile(config_path):
        _save_config({"projects": {}})
    logger.info(f"Gateway projects dir: {projects_dir}")
    # Start co-op heartbeat task
    _start_coop_heartbeat()


def register_project(name: str, project_path: str | None = None, description: str = "") -> dict:
    """Register a project for serving. If no path given, uses projects/<name>/."""
    projects_dir = _get_projects_dir()
    if not project_path:
        project_path = os.path.join(projects_dir, name)

    project_path = os.path.expanduser(project_path)
    project_path = os.path.realpath(project_path)
    projects_dir_real = os.path.realpath(projects_dir)
    if not project_path.startswith(projects_dir_real + os.sep) and project_path != projects_dir_real:
        raise ValueError(f"Project path must be inside the projects directory")

    os.makedirs(project_path, exist_ok=True)

    config = _load_config()
    config["projects"][name] = {
        "path": project_path,
        "description": description,
    }
    _save_config(config)
    relative = f"/projects/{name}/"
    return {"registered": name, "path": project_path, "url": get_full_url(relative)}


def unregister_project(name: str) -> bool:
    config = _load_config()
    if name in config["projects"]:
        del config["projects"][name]
        _save_config(config)
        return True
    return False


def list_projects() -> list[dict]:
    config = _load_config()
    result = []
    for name, info in config["projects"].items():
        path = info.get("path", "")
        has_index = os.path.isfile(os.path.join(path, "index.html")) if path else False
        relative = f"/projects/{name}/"
        result.append({
            "name": name,
            "path": path,
            "description": info.get("description", ""),
            "has_index": has_index,
            "url": get_full_url(relative),
        })
    return result


def _resolve_project_file(name: str, file_path: str) -> str | None:
    """Resolve a file path within a project, preventing directory traversal."""
    config = _load_config()
    project = config.get("projects", {}).get(name)
    if not project:
        return None

    base = os.path.realpath(project["path"])
    if not file_path or file_path == "/":
        file_path = "index.html"

    # Strip leading slashes
    file_path = file_path.lstrip("/")

    resolved = os.path.realpath(os.path.join(base, file_path))

    # Directory traversal check
    if not resolved.startswith(base + os.sep) and resolved != base:
        return None

    if os.path.isfile(resolved):
        return resolved

    # Try index.html for directory requests
    if os.path.isdir(resolved):
        index = os.path.join(resolved, "index.html")
        if os.path.isfile(index):
            return index

    return None


# ---------------------------------------------------------------------------
# aiohttp route handlers
# ---------------------------------------------------------------------------

async def handle_projects_index(request):
    """GET /projects/ — list all registered projects as a simple HTML page."""
    projects = list_projects()

    if not projects:
        html = """<!DOCTYPE html><html><head><meta charset="utf-8">
        <title>Projects</title>
        <style>body{font-family:system-ui;background:#0a0a0f;color:#e0e0e0;padding:2rem;max-width:800px;margin:0 auto;}
        h1{color:#fff;} p{color:#666;}</style></head>
        <body><h1>Projects</h1><p>No projects yet. Ask the bot to create one.</p></body></html>"""
        return web.Response(text=html, content_type="text/html")

    items = []
    for p in projects:
        status = "ready" if p["has_index"] else "no index.html"
        safe_name = html_mod.escape(p["name"])
        safe_desc = html_mod.escape(p["description"]) if p["description"] else ""
        desc = f' — {safe_desc}' if safe_desc else ""
        items.append(
            f'<li><a href="{p["url"]}">{safe_name}</a>{desc}'
            f' <span style="color:#666;font-size:0.8em">({status})</span></li>'
        )

    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
    <title>Projects</title>
    <style>
    body{{font-family:system-ui;background:#0a0a0f;color:#e0e0e0;padding:2rem;max-width:800px;margin:0 auto;}}
    h1{{color:#fff;}} a{{color:#63b3ed;text-decoration:none;}} a:hover{{text-decoration:underline;}}
    li{{margin:0.5rem 0;}} ul{{list-style:none;padding:0;}}
    </style></head>
    <body><h1>Projects</h1><ul>{"".join(items)}</ul></body></html>"""
    return web.Response(text=html, content_type="text/html")


async def handle_project_file(request):
    """GET /projects/{name}/{path:.*} — serve a file from a project."""
    name = request.match_info["name"]
    file_path = request.match_info.get("path", "")

    resolved = _resolve_project_file(name, file_path)
    if not resolved:
        return web.Response(text="Not found", status=404)

    content_type, _ = mimetypes.guess_type(resolved)
    if not content_type:
        content_type = "application/octet-stream"

    return web.FileResponse(resolved, headers={"Content-Type": content_type})


async def handle_api_projects(request):
    """GET /api/projects — JSON list of projects."""
    return web.json_response(list_projects())


async def handle_api_register(request):
    """POST /api/projects/register — register a new project."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    name = str(body.get("name", "")).strip()
    if not name:
        return web.json_response({"error": "name is required"}, status=400)

    # Sanitize name — alphanumeric, hyphens, underscores only
    import re
    if not re.match(r'^[a-zA-Z0-9_-]+$', name):
        return web.json_response({"error": "name must be alphanumeric with hyphens/underscores only"}, status=400)

    path = body.get("path", "")
    description = str(body.get("description", "")).strip()

    result = register_project(name, path or None, description)
    return web.json_response(result)


async def handle_api_unregister(request):
    """POST /api/projects/unregister — remove a project from the gateway."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    name = str(body.get("name", "")).strip()
    if not name:
        return web.json_response({"error": "name is required"}, status=400)

    ok = unregister_project(name)
    return web.json_response({"ok": ok})


# ---------------------------------------------------------------------------
# Co-op mode state and handlers
# ---------------------------------------------------------------------------

import os as _os
import json

_COOP_SHARED_SECRET = _os.getenv("COOP_SHARED_SECRET", "")

# Try to load shared secret from persistent coop_state.json fallback if env not set
if not _COOP_SHARED_SECRET:
    coop_state = _load_coop_state()
    _COOP_SHARED_SECRET = coop_state.get("shared_secret", "")

# Global co-op state (in-process, lost on restart)
_coop_enabled = False
_coop_peers: dict[str, float] = {}  # peer_id -> last_heartbeat_ts
_coop_lock = asyncio.Lock()


async def handle_api_coop_status(request) -> web.Response:
    """GET /api/coop/status — return co-op on/off status and active peers."""
    async with _coop_lock:
        peers_snapshot = dict(_coop_peers)
    return web.json_response({
        "coop_enabled": _coop_enabled,
        "peers": peers_snapshot,
    })


async def handle_api_coop_ping(request) -> web.Response:
    """POST /api/coop/ping — peer heartbeat. Updates last_seen timestamp for this peer."""
    import uuid
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    peer_id = str(body.get("peer_id", "")).strip()
    if not peer_id:
        return web.json_response({"error": "peer_id is required"}, status=400)

    async with _coop_lock:
        _coop_peers[peer_id] = time.time()
        _save_coop_state({"enabled": _coop_enabled, "peers": _coop_peers})

    return web.json_response({"ok": True, "coop_enabled": _coop_enabled})


async def handle_api_coop_on(request) -> web.Response:
    """POST /api/coop/on — enable co-op mode with shared secret validation."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    provided_secret = str(body.get("shared_secret", "")).strip()
    expected_secret = _COOP_SHARED_SECRET.strip()

    if not expected_secret:
        return web.json_response({
            "error": "Co-op not configured: COOP_SHARED_SECRET not set on this server"
        }, status=503)

    if provided_secret != expected_secret:
        return web.json_response({"error": "Invalid shared secret"}, status=403)

    async with _coop_lock:
        global _coop_enabled
        _coop_enabled = True
        _coop_peers = {}  # reset peers on re-enable
        _save_coop_state({"enabled": True, "peers": {}})

    logger.info("Co-op mode enabled (shared secret validated)")
    return web.json_response({"coop_enabled": True})


async def handle_api_coop_off(request) -> web.Response:
    """POST /api/coop/off — disable co-op mode gracefully."""
    async with _coop_lock:
        global _coop_enabled
        _coop_enabled = False
        _coop_peers = {}
        _save_coop_state({"enabled": False, "peers": {}})

    logger.info("Co-op mode disabled")
    return web.json_response({"coop_enabled": False})


def setup_routes(app: web.Application, auth_decorator=None):
    """Add gateway routes to the existing aiohttp app."""
    _auth = auth_decorator or (lambda h: h)

    app.router.add_get("/projects/", handle_projects_index)
    app.router.add_get("/projects/{name}/", handle_project_file)
    app.router.add_get("/projects/{name}/{path:.*}", handle_project_file)

    app.router.add_get("/api/projects", handle_api_projects)
    app.router.add_post("/api/projects/register", _auth(handle_api_register))
    app.router.add_post("/api/projects/unregister", _auth(handle_api_unregister))

    # Co-op mode routes
    app.router.add_get("/api/coop/status", _auth(handle_api_coop_status))
    app.router.add_post("/api/coop/on", _auth(handle_api_coop_on))
    app.router.add_post("/api/coop/off", _auth(handle_api_coop_off))
