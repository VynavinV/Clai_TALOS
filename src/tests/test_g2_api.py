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
        assert ran == [g2_api.FROM_GLASSES + "check mail"]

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


# -- cards ----------------------------------------------------------------------

def test_bad_cards_say_what_is_wrong():
    make = g2_api.g2_cards.make_card
    for args, hint in (
        ({"kind": "hologram"}, "kind must be"), ({"kind": "text"}, "text is required"), ({"kind": "list", "items": []}, "items"),
        ({"kind": "list", "items": [{}]}, "items need text"), ({"kind": "bars", "items": [{"label": "a", "value": "lots"}]}, "number"),
        ({"kind": "bars", "items": [3]}, "number"), ({"kind": "line", "points": [1]}, "at least two"),
        ({"kind": "line", "points": [1, "nan"]}, "at least two"), ({"kind": "table", "rows": ["x"]}, "rows"), ({"kind": "html"}, "html"),
    ):
        with pytest.raises(ValueError, match=hint):
            make(args)


def test_cards_are_tidied_up():
    make = g2_api.g2_cards.make_card
    table = make({"kind": "table", "columns": ["Day"], "rows": [["Mon", 12, "sun", "x", "dropped"], ["Tue"]]})
    assert table["columns"] == ["Day", "", "", ""] and table["rows"] == [["Mon", "12", "sun", "x"], ["Tue", "", "", ""]]
    bars = make({"kind": "bars", "items": [{"label": "Disk", "value": "87%"}, {"label": "RAM", "value": 9, "display": "9 GB"}]})
    assert [(i["value"], i["display"]) for i in bars["items"]] == [(87.0, "87"), (9.0, "9 GB")] and bars["max"] == 87
    assert make({"kind": "bars", "items": [{"label": "x", "value": 0}]})["max"] == 1  # nothing to divide by
    assert make({"kind": "list", "items": ["Milk", {"text": "Eggs", "done": False}]})["items"] == [
        {"text": "Milk", "done": None}, {"text": "Eggs", "done": False}]


def test_showing_a_card(app, monkeypatch):
    async def fake_html(html, zoom=1.0):
        from PIL import Image
        assert zoom == 1.25
        return Image.new("RGB", (576, 300), "white")

    monkeypatch.setattr(g2_api.g2_cards, "draw_html", fake_html)

    async def scenario(client):
        assert "paired" in (await g2_api.show_tool({"text": "hi"}))["error"]
        auth = await paired(client)
        assert (await g2_api.show_tool({"text": "hi"}))["status"] == "saved"  # the app has not been seen yet

        async def feed(**params):
            return await (await client.get("/api/g2/feed", params={"wait": 0, **params}, headers=auth)).json()

        first = await feed()
        assert [c["title"] for c in first["cards"]] == ["Clai"]
        shown = await g2_api.show_tool({"kind": "number", "id": "temp", "value": "72°", "label": "Living room"})
        assert shown["status"] == "shown"
        news = await feed(since=first["seq"], boot=first["boot"])
        card, = news["cards"]
        assert (card["id"], card["pages"], len(news["card_ids"])) == ("temp", 1, 2)
        assert not {"tiles", "html"} & card.keys()
        tiles = (await (await client.get("/api/g2/card", params={"id": "temp"}, headers=auth)).json())["tiles"]
        assert len(tiles) == 4 and tiles[0].startswith("iVBOR")
        for bad in ({"id": "nope"}, {"id": "temp", "page": 1}, {"id": "temp", "page": "-1"}):
            assert (await client.get("/api/g2/card", params=bad, headers=auth)).status == 404
        assert (await client.get("/api/g2/card", params={"id": "temp"})).status == 401

        g2_api.mirror_popup(panel_popups.hub.show_html("Deploy", "<b>ok</b>"))
        await asyncio.gather(*g2_api._background)
        panel = next(reversed(g2_api.feed.cards.values()))
        assert (panel["title"], panel["pages"]) == ("Deploy", 1)

        assert (await g2_api.show_tool({"action": "clear", "id": "temp"}))["cards"] == 1
        assert "temp" not in (await feed(since=news["seq"], boot=news["boot"]))["card_ids"]
        assert (await g2_api.show_tool({"action": "clear"}))["cards"] == 2

    drive(app, scenario)


def test_a_picture_that_cannot_be_drawn_says_so(monkeypatch):
    async def broken(card):
        raise RuntimeError("no browser")

    monkeypatch.setattr(g2_api.g2_cards, "draw", broken)
    feed = g2_api.Feed()
    card = feed.show(g2_api.g2_cards.make_card({"kind": "html", "html": "<p>x"}))
    asyncio.run(feed.draw_card(card))
    assert "couldn't" in feed.cards_since(0)[0]["text"]


def test_html_cards_cannot_reach_this_network():
    allowed = g2_api.g2_cards._public_address
    assert allowed("https://example.com/a.png") and allowed("data:image/png;base64,x")
    for url in ("http://example.com/", "https://localhost/", "https://127.0.0.1/", "https://192.168.1.4/", "https://[::1]/",
                "https://nas.local/", "https://box.tail1.ts.net/", "file:///etc/passwd", "https://169.254.169.254/"):
        assert not allowed(url), url


# -- smart home -----------------------------------------------------------------

def test_home_remote(app, monkeypatch):
    def entity(entity_id, state, action="toggle", name=None):
        return {"entity_id": entity_id, "domain": entity_id.split(".")[0], "state": state, "name": name or entity_id, "action": action}

    states = [entity("switch.fan", "off"), entity("light.desk", "on", name="Desk"), entity("scene.film", "2026-01-01", "run"),
              entity("light.gone", "unavailable"), entity("siren.alarm", "off"), entity("sensor.temp", "21", None)]
    calls = []

    async def get_states():
        return {"ok": True, "entities": states}

    async def call_service(*args):
        calls.append(args)
        return {"ok": True}

    monkeypatch.setattr(g2_api.homeassistant, "get_states", get_states)
    monkeypatch.setattr(g2_api.homeassistant, "call_service", call_service)

    async def scenario(client):
        assert (await client.get("/api/g2/home")).status == 401
        auth = await paired(client)
        listed = await (await client.get("/api/g2/home", headers=auth)).json()
        assert [(d["name"], d["state"]) for d in listed["devices"]] == [("Desk", "On"), ("scene.film", ""), ("switch.fan", "Off")]

        async def switch(id):
            res = await client.post("/api/g2/home", json={"id": id}, headers=auth)
            return res.status, {d["id"]: d["state"] for d in (await res.json()).get("devices", [])}

        assert (await switch("light.desk"))[1]["light.desk"] == "Off"
        assert (await switch("scene.film"))[0] == 200
        assert (await switch("siren.alarm"))[0] == 404  # not offered, so not allowed
        assert calls == [("light", "turn_off", "light.desk"), ("scene", "turn_on", "scene.film")]

    drive(app, scenario)


# -- widget and alerts ------------------------------------------------------------

def test_widget_and_alerts_need_the_key_and_a_paired_phone(app):
    async def scenario(client):
        key = g2_api._ext_key()
        assert g2_api._ext_key() == key
        for path in ("/api/g2/ext/wrong/widget", f"/api/g2/ext/{key}x/widget"):
            assert (await client.get(path)).status == 404
        assert (await client.post("/api/g2/ext/wrong/notify", json={})).status == 404
        g2_api.feed.alerts.add("a1", "Hello", "World")
        assert (await (await client.get(f"/api/g2/ext/{key}/widget")).json())["status"] == "Not paired"
        assert (await (await client.post(f"/api/g2/ext/{key}/notify", json={})).json())["notification"] == {"available": False}
        await paired(client)
        res = await client.get(f"/api/g2/ext/{key}/widget")
        assert res.headers["Cache-Control"] == "no-store"
        data = await res.json()
        assert data["status"] == "Ready" and data["face"].startswith("iVBOR")
        assert all(len(str(data[k]).encode()) <= 512 for k in ("status", "time", "detail", "last"))

        async def poll(body):
            return (await (await client.post(f"/api/g2/ext/{key}/notify", **body)).json())["notification"]

        assert await poll({"data": b"not json"}) == {"available": True, "id": "a1", "title": "Hello", "description": "World"}
        assert (await poll({"json": {"receivedIds": []}}))["id"] == "a1"  # until it is confirmed
        assert await poll({"json": {"receivedIds": ["a1", "unknown"]}}) == {"available": False}
        question = panel_popups.hub.create_confirm("", "Ship it?")
        asked = await poll({"json": {"receivedIds": []}})
        assert asked["id"] == f"ask-{question['id']}" and "Ship it?" in asked["description"]
        assert (await (await client.get(f"/api/g2/ext/{key}/widget")).json())["status"] == "Needs your answer"
        assert (await poll({"json": {"receivedIds": [asked["id"]]}}))["available"] is False
        assert g2_api._ext_key(new=True) != key
        assert (await client.get(f"/api/g2/ext/{key}/widget")).status == 404

    drive(app, scenario)


def test_only_long_runs_you_were_not_watching_send_an_alert():
    def finish(seconds, online):
        feed = g2_api.Feed()
        feed.last_poll = time.time() if online else 0
        start = time.time() - seconds
        for kind, ts, fields in (("receive", start, {"detail": g2_api.FROM_GLASSES + "build it"}), ("done", start + seconds, {"text": "Built."})):
            feed.ingest({**event(kind, **fields), "ts": ts})
        assert next(iter(feed.items.values()))["text"] == "build it"
        return feed.alerts.next([], [])

    assert finish(90, online=True) is None
    assert finish(10, online=False) is None
    alert = finish(90, online=False)
    assert (alert["title"], alert["description"]) == ("Clai finished", "build it\nBuilt.")


def test_dashboard_pages_require_a_login():
    import telegram_bot
    from aiohttp.test_utils import make_mocked_request

    async def run():
        page = await telegram_bot.handle_g2_page(make_mocked_request("GET", "/g2"))
        assert page.status == 302
        projects = await telegram_bot.handle_projects_page(make_mocked_request("GET", "/projects"))
        assert projects.status == 401

    asyncio.run(run())
