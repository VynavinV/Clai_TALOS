"""Apple Watch API: pairing, status, messages, and staying separate from the glasses."""

import asyncio
import plistlib
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import core
import g2_api
import panel_popups
import watch_api
from test_g2_api import app as g2_app, drive, event, paired as g2_paired  # noqa: F401
from test_mobile_api import _fake_csrf, _identity

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def app(g2_app):  # noqa: F811
    watch_api._pair.clear()
    watch_api.setup_routes(g2_app, require_auth=_identity, require_auth_csrf=_fake_csrf,
                           request_origin=lambda r: "https://clai.example.ts.net")
    return g2_app


async def paired(client) -> dict:
    code = (await (await client.post("/api/watch/pair-code", json={})).json())["code"]
    res = await client.post("/api/watch/pair", json={"code": code, "name": "My iPhone"})
    assert res.status == 200
    return {"Authorization": f"Bearer {(await res.json())['token']}"}


def test_pairing_works_once_and_can_be_removed(app):
    async def scenario(client):
        code = (await (await client.post("/api/watch/pair-code", json={})).json())["code"]
        body = {"code": f"{code[:4]} {code[4:]}", "name": "My iPhone"}
        first, second = [await client.post("/api/watch/pair", json=body) for _ in range(2)]
        assert (first.status, second.status) == (200, 403)
        auth = {"Authorization": f"Bearer {(await first.json())['token']}"}
        assert (await client.get("/api/watch/status", headers=auth)).status == 200
        device = (await (await client.get("/api/watch/devices")).json())["devices"][0]
        assert device["name"] == "My iPhone" and device["last_used"]
        await client.post("/api/watch/remove", json={"id": device["id"]})
        assert (await client.get("/api/watch/status", headers=auth)).status == 401

    drive(app, scenario)


def test_wrong_guesses_burn_the_code(app):
    async def scenario(client):
        code = (await (await client.post("/api/watch/pair-code", json={})).json())["code"]
        wrong = f"{(int(code) + 1) % 10**8:08d}"
        for _ in range(g2_api.PAIR_MAX_ATTEMPTS):
            assert (await client.post("/api/watch/pair", json={"code": wrong})).status == 403
        assert (await client.post("/api/watch/pair", json={"code": code})).status == 403

    drive(app, scenario)


def test_watch_and_glasses_tokens_are_separate(app):
    async def scenario(client):
        watch, glasses = await paired(client), await g2_paired(client)
        assert (await client.get("/api/g2/feed", headers=watch)).status == 401
        for auth in (glasses, {}, {"Authorization": "Bearer "}):
            assert (await client.get("/api/watch/status", headers=auth)).status == 401

    drive(app, scenario)


def test_status_shows_the_current_run_and_the_last_answer(app):
    assert watch_api.status()["answer"] == "" and not watch_api.status()["busy"]
    feed = g2_api.feed
    feed.ingest(event("receive", detail="first"))
    feed.ingest(event("tool", tool="web_search", tool_args={"query": "old"}))
    feed.ingest(event("done", text="The **first** answer"))
    feed.ingest(event("done", agent="helper", text="only for the orchestrator"))
    feed.ingest(event("receive", detail=g2_api.FROM_WATCH + "second"))
    for i in range(12):
        feed.ingest(event("tool", tool="web_search", tool_args={"query": f"new {i}"}))
    now = watch_api.status()
    assert now["busy"] and now["asked"] == "second" and now["line"]
    assert len(now["steps"]) == watch_api.MAX_STEPS
    assert "new 11" in now["steps"][-1]["text"] and now["steps"][-1]["state"] == "running"
    assert now["answer"] == "The first answer"
    feed.ingest(event("done", text="Done"))
    now = watch_api.status()
    assert now["answer"] == "Done" and not now["busy"] and now["steps"] == []
    feed.ingest(event("error", detail="No model is set up"))
    assert [s["text"] for s in watch_api.status()["steps"]] == ["No model is set up"]


def test_message_runs_as_the_watch_and_reaches_the_feed(app, monkeypatch):
    seen = []

    async def process(user_id, text, send):
        seen.append(text)
        await send("Hello watch")

    monkeypatch.setattr(core, "process_message", process)

    async def scenario(client):
        auth = await paired(client)
        assert (await client.post("/api/watch/message", json={"text": " "}, headers=auth)).status == 400
        assert (await client.post("/api/watch/message", json={"text": "hi"}, headers=auth)).status == 202
        await asyncio.sleep(0.05)
        assert seen == [g2_api.FROM_WATCH + "hi"]
        assert (await (await client.get("/api/watch/status", headers=auth)).json())["answer"] == "Hello watch"

    drive(app, scenario)


def test_questions_can_be_answered(app):
    async def scenario(client):
        auth = await paired(client)
        popup = panel_popups.hub.create_confirm("Deploy?", "Ship it?", 60)
        prompt = (await (await client.get("/api/watch/status", headers=auth)).json())["prompts"][0]
        assert prompt["title"] == "Deploy?" and prompt["yes_label"]
        res = await client.post("/api/watch/prompt", json={"id": prompt["id"], "answer": "yes"}, headers=auth)
        assert res.status == 200
        assert (await panel_popups.hub.wait_for_answer(popup["id"], 1))["via"] == "watch"
        assert watch_api.status()["prompts"] == []

    drive(app, scenario)


def test_app_and_server_agree():
    """The download link, and the link that fills in the pairing form."""
    project = (ROOT / "watch-app/Clai.xcodeproj/project.pbxproj").read_text()
    assert re.search(r"MARKETING_VERSION = (.*?);", project)[1] == watch_api.VERSION
    info = plistlib.loads((ROOT / "watch-app/iPhone-Info.plist").read_bytes())
    scheme = info["CFBundleURLTypes"][0]["CFBundleURLSchemes"][0]
    assert f"{scheme}://pair?server=" in (ROOT / "src/web/companion.html").read_text()
