"""Companion app API: pairing, the job channel, the tool, and the dashboard side."""

import asyncio
import base64
import os
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiohttp import web

import activity_tracker
import AI
import app_paths
import companion_api
from test_mobile_api import _client, _fake_csrf, _fresh_db, _identity

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "t" * 43
SERVER = "https://clai.example.ts.net"


@pytest.fixture
def app(tmp_path, monkeypatch):
    _fresh_db(monkeypatch, tmp_path)
    monkeypatch.setattr(activity_tracker, "tracker", activity_tracker.ActivityTracker())
    monkeypatch.setattr(app_paths, "data_path", lambda *parts: str(tmp_path.joinpath(*parts)))
    companion_api._links.clear()
    companion_api._pending.clear()
    app = web.Application(client_max_size=12 * 1024 * 1024)
    companion_api.setup_routes(app, require_auth=_identity, require_auth_csrf=_fake_csrf,
                               request_origin=lambda r: SERVER, bot_name=lambda: "Clai")
    return app


class Computer:
    """Stands in for the companion app."""

    def __init__(self, client, token=TOKEN):
        self.client, self.headers = client, {"Authorization": f"Bearer {token}"}

    async def post(self, path, body):
        return await self.client.post(f"/api/companion/{path}", json=body, headers=self.headers)

    async def connect(self, name="MacBook", platform="darwin"):
        res = await self.post("pair", {"name": name, "platform": platform})
        code = (await res.json())["url"].split("code=")[1]
        res = await self.client.post("/api/companion/approve", json={"code": code})
        assert res.status == 200
        await self.poll(wait=False)
        return self

    async def poll(self, *running, wait=True):
        res = await self.post("jobs", {"running": running, "wait": wait, "info": {"version": "0.1.0", "shell": "zsh"}})
        assert res.status == 200
        return await res.json()

    async def serve(self, result):
        """Take one job, answer it, and return it."""
        job = (await self.poll())["jobs"][0]
        await self.post("result", {"id": job["id"], "result": result})
        return job


def drive(app, scenario):
    async def run():
        client = await _client(app)
        try:
            await asyncio.wait_for(scenario(client), 20)
        finally:
            await client.close()

    asyncio.run(run())


def test_a_computer_works_only_after_approval_and_until_removed(app):
    async def scenario(client):
        computer = Computer(client)
        assert (await computer.post("jobs", {})).status == 401
        res = await computer.post("pair", {"name": "Mac\nBook", "platform": "darwin"})
        code = (await res.json())["url"].split("code=")[1]
        assert (await computer.post("jobs", {})).status == 401

        status = lambda: client.get("/api/companion/pair", headers=computer.headers)
        assert (await (await status()).json())["status"] == "waiting"
        asked = await (await client.get("/api/companion/request", params={"code": code})).json()
        assert (asked["name"], asked["system"]) == ("MacBook", "macOS")

        assert (await client.post("/api/companion/approve", json={"code": "wrong"})).status == 404
        assert (await client.post("/api/companion/approve", json={"code": code})).status == 200
        assert (await client.post("/api/companion/approve", json={"code": code})).status == 404  # works once
        assert (await (await status()).json())["status"] == "approved"

        await computer.poll(wait=False)
        devices = (await (await client.get("/api/companion/devices")).json())["devices"]
        assert [(d["name"], d["online"], d["info"]["shell"]) for d in devices] == [("MacBook", True, "zsh")]
        assert TOKEN not in str(devices)

        await client.post("/api/companion/remove", json={"id": devices[0]["id"]})
        assert (await computer.post("jobs", {})).status == 401

    drive(app, scenario)


def test_pairing_requests_expire_and_cannot_pile_up(app):
    async def scenario(client):
        for i in range(companion_api.MAX_PENDING + 5):
            await Computer(client, f"{i:043d}").post("pair", {"name": "x", "platform": "linux"})
        assert len(companion_api._pending) == companion_api.MAX_PENDING
        for bad in ({"platform": "beos"}, [], {}):
            assert (await Computer(client).post("pair", bad)).status == 400
        assert (await Computer(client, "short").post("pair", {"platform": "linux"})).status == 400
        for pending in companion_api._pending.values():
            pending["expires"] = 0
        res = await client.get("/api/companion/pair", headers={"Authorization": f"Bearer {24:043d}"})
        assert res.status == 404

    drive(app, scenario)


def test_a_command_travels_to_the_computer_and_back(app):
    async def scenario(client):
        computer = await Computer(client).connect()
        call = asyncio.create_task(companion_api.execute({"action": "run", "command": "ls", "cwd": None}))
        job = await computer.serve({"stdout": "a\n", "exit_code": 0})
        assert job["action"] == "run"
        assert job["args"] == {"command": "ls", "timeout_s": companion_api.DEFAULT_TIMEOUT_S}
        assert await call == {"computer": "MacBook", "stdout": "a\n", "exit_code": 0}
        assert await computer.poll(job["id"], wait=False) == {"jobs": [], "cancel": [job["id"]]}

    drive(app, scenario)


def test_a_job_is_offered_until_taken_and_reported_lost_after_a_restart(app):
    async def scenario(client):
        computer = await Computer(client).connect()
        call = asyncio.create_task(companion_api.execute({"action": "run", "command": "make"}))
        first = await computer.poll()
        again = await computer.poll()  # the first answer never arrived
        assert first == again
        job_id = first["jobs"][0]["id"]
        assert (await computer.poll(job_id, wait=False))["jobs"] == []
        await computer.poll(wait=False)  # started, and now the app knows nothing of it
        assert "restarted" in (await call)["error"]

    drive(app, scenario)


def test_an_outdated_poll_cannot_end_a_running_job(app):
    async def scenario(client):
        computer = await Computer(client).connect()
        stale = asyncio.create_task(computer.poll())
        await asyncio.sleep(0.05)
        call = asyncio.create_task(companion_api.execute({"action": "run", "command": "make"}))
        job_id = (await stale)["jobs"][0]["id"]
        older = asyncio.create_task(computer.poll(job_id))
        await asyncio.sleep(0.05)
        newer = asyncio.create_task(computer.poll(job_id))
        assert await asyncio.wait_for(older, 2) == {"jobs": [], "cancel": []}
        await computer.post("result", {"id": job_id, "result": {"exit_code": 0}})
        assert (await call)["exit_code"] == 0
        newer.cancel()

    drive(app, scenario)


def test_stopping_the_run_stops_the_command(app):
    async def scenario(client):
        computer = await Computer(client).connect()
        call = asyncio.create_task(companion_api.execute({"action": "run", "command": "sleep 99"}))
        job_id = (await computer.poll())["jobs"][0]["id"]
        poll = asyncio.create_task(computer.poll(job_id))
        await asyncio.sleep(0.05)
        call.cancel()
        assert await asyncio.wait_for(poll, 2) == {"jobs": [], "cancel": [job_id]}

    drive(app, scenario)


def test_long_commands_keep_the_watchdog_quiet_and_sleep_is_noticed(app, monkeypatch):
    monkeypatch.setattr(companion_api, "HEARTBEAT_S", 0.05)

    async def scenario(client):
        computer = await Computer(client).connect()
        events = await activity_tracker.get_tracker().subscribe()
        call = asyncio.create_task(companion_api.execute({"action": "run", "command": "npm install"}, "sub-1"))
        event = await asyncio.wait_for(events.get(), 2)
        assert (event["type"], event["agent"], event["detail"]) == ("working", "sub-1", "MacBook: npm install")
        await computer.poll(wait=False)
        next(iter(companion_api._links.values())).last_seen = float("-inf")
        assert "went offline" in (await call)["error"]

    drive(app, scenario)
    assert '"working"' in (ROOT / "src/core.py").read_text()


def test_choosing_a_computer(app):
    async def scenario(client):
        execute = lambda **args: companion_api.execute({"action": "run", "command": "x", **args})
        assert "Companion page" in (await execute())["error"]
        assert companion_api.prompt_context() == ""
        mac = await Computer(client, "a" * 43).connect("Vin's MacBook")
        await Computer(client, "b" * 43).connect("Desk", "windows")
        await Computer(client, "c" * 43).connect("Desk", "linux")  # same name: numbered
        assert "Vin's MacBook, Desk, Desk 2" in (await execute())["error"]
        assert "No computer" in (await execute(computer="ipad"))["error"]
        for wanted in ("macbook", "vin's macbook", "macOS"):
            call = asyncio.create_task(execute(computer=wanted))
            await mac.serve({"exit_code": 0})
            assert (await call)["computer"] == "Vin's MacBook"
        assert "Desk 2 (Linux, connected)" in companion_api.prompt_context()
        for link in companion_api._links.values():
            link.last_seen = float("-inf")
        assert "offline" in (await execute(computer="desk 2"))["error"]
        assert "Desk 2 (Linux, offline)" in companion_api.prompt_context()

    drive(app, scenario)


def test_files_are_copied_both_ways(app, tmp_path):
    async def scenario(client):
        computer = await Computer(client).connect()
        execute = lambda **args: asyncio.create_task(companion_api.execute(args))

        call = execute(action="copy_from", path="~/a.pdf")
        job = await computer.serve({"name": "../..\\a.pdf", "data": base64.b64encode(b"pdf").decode()})
        assert (job["action"], job["args"]["max_bytes"]) == ("fetch", companion_api.MAX_FILE_BYTES)
        saved = Path((await call)["local_path"])
        assert saved.read_bytes() == b"pdf" and tmp_path in saved.parents and ".." not in saved.parts

        call = execute(action="copy_to", path="~/Desktop", local_path=str(saved))
        job = await computer.serve({"status": "saved"})
        assert (job["action"], base64.b64decode(job["args"]["data"])) == ("store", b"pdf")
        assert "local_path" not in job["args"]
        assert (await call)["status"] == "saved"

        assert "Could not read" in (await execute(action="copy_to", path="~", local_path="/nope"))["error"]

    drive(app, scenario)


def test_arguments_are_checked(app):
    async def scenario(client):
        await Computer(client).connect()
        for args, problem in (
            ({"action": "dance"}, "Unknown action"), ({"action": "run"}, "command"), ({"action": "open"}, "target"),
            ({"action": "write_file", "path": "x"}, "content"), ({"action": "run", "command": "x", "timeout_s": "soon"}, "timeout_s"),
        ):
            assert problem in (await companion_api.execute(args))["error"]
        listed = await companion_api.execute({"action": "list"})
        assert listed == {"computers": [{"name": "MacBook", "system": "macOS", "connected": True, "shell": "zsh"}]}

    drive(app, scenario)


def test_install_scripts_carry_this_server(app):
    async def scenario(client):
        for path in ("install.sh", "install.ps1"):
            text = await (await client.get(f"/companion/{path}")).text()
            assert SERVER in text and companion_api.RELEASE_URL in text and "{{" not in text
        companion_api._deps["request_origin"] = lambda r: "https://x';rm -rf ~;'"
        assert (await client.get("/companion/install.sh")).status == 400

    drive(app, scenario)


def test_the_app_and_server_agree():
    app_version = re.search(r'^const version = "(.+)"$', (ROOT / "companion/main.go").read_text(), re.M).group(1)
    assert app_version == companion_api.VERSION
    build = (ROOT / "companion/build.sh").read_text()
    for name in companion_api.DOWNLOADS.values():
        assert name.replace("x64", "$1").replace("arm64", "$1") in build or name in build


def test_the_tool_is_offered():
    names = {t["function"]["name"] for t in AI._get_all_tools(include_subagent=True, include_telegram=False)}
    assert "companion_execute" in names
    assert AI._category_of_tool("companion_execute", set()) == "computers"


def test_the_approval_page_survives_a_login():
    import telegram_bot
    from aiohttp.test_utils import make_mocked_request

    page = asyncio.run(telegram_bot.handle_companion_page(make_mocked_request("GET", "/companion?code=abc")))
    assert page.status == 302
    assert parse_qs(urlsplit(page.headers["Location"]).query) == {"next": ["/companion?code=abc"]}
