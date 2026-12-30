"""Even G2 API: pairing, feed condensation, prompts, messages, audio."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("TALOS_LAZY_TOOLS", "0")

from aiohttp import web

import activity_tracker
import core
import g2_api
import interrupt_hub
import panel_popups
from test_mobile_api import _client, _create_token, _fake_csrf, _fresh_db, _identity


@pytest.fixture
def app(tmp_path, monkeypatch):
    _fresh_db(monkeypatch, tmp_path)
    monkeypatch.setattr(g2_api, "feed", g2_api.Feed())
    monkeypatch.setattr(activity_tracker, "tracker", activity_tracker.ActivityTracker())
    monkeypatch.setattr(panel_popups, "hub", panel_popups.PanelPopupHub())
    monkeypatch.setattr(g2_api, "_telegram_bot", lambda: None)
    monkeypatch.setattr(g2_api, "COALESCE_S", 0)
    g2_api._pair.clear()
    app = web.Application()
    g2_api.setup_routes(app, require_auth=_identity, require_auth_csrf=_fake_csrf,
                        read_env=dict, request_origin=lambda r: "https://clai.example.ts.net")
    return app


def drive(app, scenario):
    async def run():
        client = await _client(app)
        try:
            await scenario(client)
        finally:
            await client.close()

    asyncio.run(run())


async def paired(client) -> dict:
    code = (await (await client.post("/api/g2/pair-code", json={})).json())["code"]
    res = await client.post("/api/g2/pair", json={"code": f"{code[:4]} {code[4:]}"})
    assert res.status == 200
    return {"Authorization": f"Bearer {(await res.json())['token']}"}


async def poll(client, auth, last=None, wait=0) -> dict:
    last = last or {}
    params = {"since": last.get("seq", 0), "sig": last.get("sig", ""), "boot": last.get("boot", ""), "wait": wait}
    return await (await client.get("/api/g2/feed", params=params, headers=auth)).json()


def event(type_, agent="orchestrator", detail="", **extra):
    return {"id": "x", "type": type_, "agent": agent, "label": "", "detail": detail, "extra": extra, "ts": time.time()}


def test_pair_code_works_once_and_token_can_be_revoked(app):
    async def scenario(client):
        auth = await paired(client)
        assert (await poll(client, auth))["ok"]
        assert not g2_api._pair  # spent
        devices = (await (await client.get("/api/g2/devices")).json())["devices"]
        await client.post("/api/g2/devices/revoke", json={"id": devices[0]["id"]})
        assert (await client.get("/api/g2/feed", headers=auth)).status == 401

    drive(app, scenario)


def test_wrong_guesses_burn_the_pair_code(app):
    async def scenario(client):
        code = g2_api.new_pair_code()
        wrong = "00000000" if code != "00000000" else "11111111"
        for _ in range(g2_api.PAIR_MAX_ATTEMPTS):
            assert (await client.post("/api/g2/pair", json={"code": wrong})).status == 403
        assert (await client.post("/api/g2/pair", json={"code": code})).status == 403

    drive(app, scenario)


def test_meta_glasses_token_is_not_accepted(app):
    async def scenario(client):
        _, meta_token = _create_token("Ray-Ban Meta")
        res = await client.get("/api/g2/feed", headers={"Authorization": f"Bearer {meta_token}"})
        assert res.status == 401
        assert res.headers["Access-Control-Allow-Origin"] == "*"  # the app must be able to read the 401

    drive(app, scenario)


def test_preflight_allows_the_packaged_app(app):
    async def scenario(client):
        res = await client.options("/api/g2/message", headers={"Origin": "null", "Access-Control-Request-Method": "POST"})
        assert res.status == 204 and "Authorization" in res.headers["Access-Control-Allow-Headers"]

    drive(app, scenario)


def test_feed_condenses_events_and_grows_streamed_text_in_place():
    feed = g2_api.Feed()
    feed.ingest(event("receive", detail="build it"))
    feed.ingest(event("command", command="npm run build"))
    feed.ingest(event("result", tool="execute_command", text=json.dumps({"stdout": "built ok", "exit_code": 0})))
    feed.ingest(event("tool", tool="browser", tool_args={"action": "open", "url": "https://x.dev"}))
    feed.ingest(event("result", tool="browser", text=json.dumps({"error": "timed out"})))
    feed.ingest(event("stream", kind="reasoning", text="hmm"))
    feed.ingest(event("stream", kind="content", text="All **do"))
    cursor = feed.seq
    feed.ingest(event("stream", kind="content", text="ne**"))
    update = feed.since(cursor)
    assert len(update) == 1 and update[0]["text"] == "All **done**"
    feed.ingest(event("done", text="All **done**"))
    feed.reply("All **done**")  # the same answer through send_func
    assert [(i["kind"], i["text"]) for i in feed.items.values()] == [
        ("you", "build it"), ("tool", "$ npm run build"), ("ok", "built ok"),
        ("tool", "browser open https://x.dev"), ("error", "timed out"), ("answer", "All done"),
    ]
    assert feed.agents["orchestrator"]["status"] == "done"


def test_agents_without_a_live_run_show_as_stopped(monkeypatch):
    monkeypatch.setattr(core, "_ACTIVE_RUNS", {})
    feed = g2_api.Feed()
    feed.ingest({**event("thinking", agent="sub-research-1a2b3c"), "ts": time.time() - 5})
    state = feed.snapshot()
    assert state["busy"] is False
    assert (state["agents"][0]["name"], state["agents"][0]["status"]) == ("research", "stopped")


def test_feed_long_poll_wakes_on_activity_and_prompts(app):
    async def scenario(client):
        auth = await paired(client)
        first = await poll(client, auth)

        waiting = asyncio.create_task(poll(client, auth, first, wait=10))
        await asyncio.sleep(0.05)
        await activity_tracker.get_tracker().emit("command", "orchestrator", "Command", "", {"command": "ls"})
        second = await asyncio.wait_for(waiting, 2)
        assert [i["text"] for i in second["items"]] == ["$ ls"]

        waiting = asyncio.create_task(poll(client, auth, second, wait=10))
        await asyncio.sleep(0.05)
        popup = panel_popups.hub.create_confirm("Deploy?", "Ship it?", 60)
        third = await asyncio.wait_for(waiting, 3)
        assert third["items"] == [] and third["prompts"][0]["id"] == popup["id"]

        res = await client.post("/api/g2/prompt", json={"id": popup["id"], "answer": "yes"}, headers=auth)
        assert res.status == 200
        assert (await panel_popups.hub.wait_for_answer(popup["id"], 1))["via"] == "glasses"
        res = await client.post("/api/g2/prompt", json={"id": popup["id"], "answer": "no"}, headers=auth)
        assert res.status == 409

    drive(app, scenario)


def test_message_starts_adds_or_answers(app, monkeypatch):
    ran = []

    async def fake_process(user_id, text, send_func, model_override=None):
        ran.append(text)
        await send_func("the reply")

    monkeypatch.setattr(core, "process_message", fake_process)

    async def scenario(client):
        auth = await paired(client)

        async def send(text, mode="replace"):
            res = await client.post("/api/g2/message", json={"text": text, "mode": mode}, headers=auth)
            await asyncio.sleep(0.02)
            return (await res.json())["result"]

        assert await send("check mail", "add") == "started"  # nothing to add to
        assert (await poll(client, auth))["items"][-1]["text"] == "the reply"

        user_id = g2_api.mobile_api.resolve_primary_user_id()
        handle = interrupt_hub.register(user_id)
        try:
            assert await send("use staging", "add") == "added"
            assert handle.queue.get_nowait()["text"] == "use staging"
        finally:
            interrupt_hub.unregister(user_id, handle)

        panel_popups.hub.create_confirm("Deploy?", "Ship it?", 60)
        assert await send("Yes.") == "answered"
        assert ran == ["check mail"]

    drive(app, scenario)


def test_transcribe_wraps_pcm_and_cleans_up(app, monkeypatch):
    import wave

    seen = {}

    async def fake(path, language=None):
        with wave.open(path) as w:
            seen.update(path=path, rate=w.getframerate(), frames=w.getnframes())
        return "hello clai"

    monkeypatch.setattr(g2_api.speech_to_text, "transcribe", fake)

    async def scenario(client):
        auth = await paired(client)
        res = await client.post("/api/g2/transcribe", data=b"\0\1" * 16000, headers=auth)
        assert (await res.json())["text"] == "hello clai"
        assert seen["rate"] == 16000 and seen["frames"] == 16000 and not os.path.exists(seen["path"])
        res = await client.post("/api/g2/transcribe", data=b"\0\0" * 10, headers=auth)
        assert (await res.json())["text"] == ""

    drive(app, scenario)


def test_dashboard_pages_require_a_login():
    import telegram_bot
    from aiohttp.test_utils import make_mocked_request

    async def run():
        page = await telegram_bot.handle_g2_page(make_mocked_request("GET", "/g2"))
        assert page.status == 302
        projects = await telegram_bot.handle_projects_page(make_mocked_request("GET", "/projects"))
        assert projects.status == 401

    asyncio.run(run())
