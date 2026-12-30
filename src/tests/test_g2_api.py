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
    monkeypatch.setattr(g2_api, "_speech_warmed", True)
    g2_api._dictations.clear()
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
    feed.ingest(event("tool", tool="browser_run", tool_args={"action": "open", "url": "https://x.dev"}))
    feed.ingest(event("result", tool="browser_run", text=json.dumps({"error": "timed out"})))
    feed.ingest(event("stream", kind="reasoning", text="hmm"))
    feed.ingest(event("stream", kind="content", text="All **do"))
    cursor = feed.seq
    feed.ingest(event("stream", kind="content", text="ne**"))
    update = feed.since(cursor)
    assert len(update) == 1 and update[0]["text"] == "All **done**"
    feed.ingest(event("done", text="All **done**"))
    feed.reply("All **done**")  # the same answer through send_func
    items = list(feed.items.values())
    assert [i["kind"] for i in items] == ["you", "tool", "tool", "answer"]
    assert [(i["label"], i["detail"], i["state"], i["out"]) for i in items[1:3]] == [
        ("Run", "npm run build", "ok", "built ok"), ("Browser run", "open x.dev", "error", "timed out")]
    assert (items[0]["text"], items[3]["text"]) == ("build it", "All done")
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
        assert [i["text"] for i in second["items"]] == ["Run ls"]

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


def test_parallel_calls_each_get_their_own_result():
    feed = g2_api.Feed()
    for query in ("one", "two"):
        feed.ingest(event("tool", tool="web_search", tool_args={"query": query}))
    feed.ingest(event("command", command="ls"))
    feed.ingest(event("result", tool="execute_command", text='{"stdout": "files"}'))
    feed.ingest(event("result", tool="web_search", text='{"text": "first"}'))
    assert [(i["detail"], i["state"], i["out"]) for i in feed.items.values()] == [
        ("one", "ok", "first"), ("two", "running", ""), ("ls", "ok", "files")]


def test_steps_read_like_words():
    assert g2_api.tool_step("web_search", {"query": "g2 sdk", "limit": 5}) == ("Search the web", "g2 sdk")
    assert g2_api.tool_step("read_file", {"path": "/a/b/config.py"}) == ("Read", "config.py")
    assert g2_api.tool_step("my_new_tool", {"x": "1"}) == ("My new tool", "1")
    assert g2_api.tool_step("list_cron", None) == ("List cron", "")


def test_live_dictation_grows_and_survives_retries(app, monkeypatch):
    calls = []
    monkeypatch.setattr(g2_api.speech_to_text, "_transcribe_window",
                        lambda pcm, language, hint, prefix="", final=False: calls.append((len(pcm), final)) or f"{len(pcm)} bytes")

    async def scenario(client):
        auth = await paired(client)

        async def send(start, size, final=0, id="session-1"):
            res = await client.post("/api/g2/dictate", params={"id": id, "from": start, "final": final},
                                    data=b"\0\1" * (size // 2), headers=auth)
            return res.status, (await res.json()).get("text")

        assert await send(0, 1000) == (200, "")  # too short to say anything yet
        assert await send(1000, 31000) == (200, "32000 bytes")
        assert await send(1000, 31000) == (200, "32000 bytes")  # the phone retried
        assert (await send(99000, 1000))[0] == 409  # a gap: audio went missing
        assert await send(32000, 0, final=1) == (200, "32000 bytes")
        assert [final for _, final in calls] == [False, False, True]
        assert (await send(32000, 1000))[0] == 409  # finished, so it is gone
        assert (await send(0, 1000, id="../x"))[0] == 400
        res = await client.post("/api/g2/transcribe", data=b"\0\1" * 16000, headers=auth)
        assert (await res.json())["text"] == "32000 bytes"

    drive(app, scenario)


def test_long_dictation_settles_older_audio_at_a_pause(monkeypatch):
    import numpy as np

    rate = g2_api.speech_to_text.SAMPLE_RATE
    audio = np.full(rate * 40, 8000, np.int16)
    audio[rate * 20: rate * 20 + rate // 2] = 0  # a pause at 20 s
    seen = []
    monkeypatch.setattr(g2_api.speech_to_text, "_transcribe_window",
                        lambda pcm, *_: seen.append(len(pcm) / 2 / rate) or f"part{len(seen)}")
    live = g2_api.speech_to_text.Dictation()
    live.pcm.extend(audio.tobytes())
    assert live.text() == "part1 part2"
    assert 20 <= seen[0] <= 20.5 and seen[0] + seen[1] == 40
    live.text()
    assert len(seen) == 3  # the settled part isn't transcribed again


def hearing(monkeypatch, *results):
    """A dictation whose model "hears" these in turn. Also returns the prefix
    and final flag of each call."""
    results, calls = list(results), []

    def fake(pcm, language, hint, prefix="", final=False):
        calls.append((prefix, final))
        return results.pop(0)

    monkeypatch.setattr(g2_api.speech_to_text, "_transcribe_window", fake)
    live = g2_api.speech_to_text.Dictation(hint="Clai")
    second = bytes(g2_api.speech_to_text.BYTES_PER_S)
    return live, calls, lambda: live.pcm.extend(second) or live.text()


def test_words_still_heard_a_second_later_are_kept(monkeypatch):
    live, calls, talk = hearing(monkeypatch, "Add an X.", "Add an x and a", "Add an x and a Y and", "Add an X and a Y, and a Z.")
    for _ in range(3):
        talk()
    assert live.text(final=True) == "Add an X and a Y, and a Z."
    # The newest two words stay open; the final pass starts from nothing.
    assert calls == [("", False), ("", False), ("Add an x", False), ("", True)]


def test_a_stuck_model_never_reaches_the_screen_or_the_bot(monkeypatch):
    stuck = "add an x " * 8
    live, _, talk = hearing(monkeypatch, "Add an x", stuck, "Add an x and", stuck, stuck)
    assert [talk(), talk(), talk()] == ["Add an x", "Add an x", "Add an x and"]
    assert live.text(final=True) == "Add an x and"


def test_loops_are_told_apart_from_lists():
    loops = g2_api.speech_to_text._loops
    assert loops("Add an X, add an x. Add an x")
    assert loops("ok " * 6)
    assert not loops("add an x and a y and a z")
    assert not loops("a task for the design and a task for the tests and a task for the docs")
    assert not loops("no no no, not that one")


def test_dashboard_pages_require_a_login():
    import telegram_bot
    from aiohttp.test_utils import make_mocked_request

    async def run():
        page = await telegram_bot.handle_g2_page(make_mocked_request("GET", "/g2"))
        assert page.status == 302
        projects = await telegram_bot.handle_projects_page(make_mocked_request("GET", "/projects"))
        assert projects.status == 401

    asyncio.run(run())
