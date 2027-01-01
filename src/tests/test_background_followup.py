"""A background agent that finishes after the orchestrator's turn is over must
wake the orchestrator, or the task is silently abandoned."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import AI
import core
import interrupt_hub

UID = 31


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    state = (core._PENDING_RESULTS, core._FOLLOWUP_WORKERS, core._FOLLOWUP_CHAIN, AI._BACKGROUND_SUBAGENTS)
    for d in state:
        d.clear()
    monkeypatch.setattr(core.db, "get_raid_mode", lambda uid: False)
    history = []
    monkeypatch.setattr(core.db, "add_message", lambda uid, role, text, **kw: history.append((role, text)))
    yield history
    for d in state:
        d.clear()


def _sender():
    sent = []

    async def send(msg="", **kwargs):
        sent.append(msg)

    return sent, send


def _result(send, **over):
    return {"source": "subagent", "text": "t", "user_id": UID, "send_func": send, "role": "researcher",
            "task": "find it", "status": "done", "result": "42", **over}


async def _settle():
    """Wait until no follow-up is pending or running."""
    while (worker := core._FOLLOWUP_WORKERS.get(UID)) and not worker.done():
        await asyncio.wait({worker})


def _spawning_respond(prompts):
    """AI.respond stand-in: first turn spawns agents and ends, later turns answer."""

    async def respond(user_id, text, send_func=None, interrupt_queue=None, **kwargs):
        prompts.append(text)
        if text.startswith(core.FOLLOWUP_PREFIX):
            return "All done: here is the answer."
        for role in text.split(","):
            await AI._execute_tool_call(
                "spawn_subagent", {"task": "work", "role": role, "background": True}, user_id,
                send_func=send_func, _interrupt_queue=interrupt_queue,
            )
        return "I'll report back."

    return respond


def test_orchestrator_resumes_once_for_all_its_agents(monkeypatch):
    prompts = []
    monkeypatch.setattr(AI, "respond", _spawning_respond(prompts))

    async def subagent(user_id, role, task, *args, **kwargs):
        await asyncio.sleep(0.05 if role == "fast" else 0.2)
        return f"{role} result"

    monkeypatch.setattr(AI, "_run_subagent", subagent)
    sent, send = _sender()

    async def run():
        await core.process_message(UID, "fast,slow", send)
        assert sent == ["I'll report back."]
        await asyncio.sleep(0.1)
        await _settle()

    asyncio.run(asyncio.wait_for(run(), 10))
    assert len(prompts) == 2
    assert "fast result" in prompts[1] and "slow result" in prompts[1]
    assert sent[-1] == "All done: here is the answer."


def test_failed_agent_also_wakes_the_orchestrator(monkeypatch):
    prompts = []
    monkeypatch.setattr(AI, "respond", _spawning_respond(prompts))

    async def subagent(*args, **kwargs):
        await asyncio.sleep(0.05)
        raise RuntimeError("no credits")

    monkeypatch.setattr(AI, "_run_subagent", subagent)
    sent, send = _sender()

    async def run():
        await core.process_message(UID, "one", send)
        await asyncio.sleep(0.1)
        await _settle()

    asyncio.run(asyncio.wait_for(run(), 10))
    assert "failed" in prompts[1] and "no credits" in prompts[1]
    assert sent[-1] == "All done: here is the answer."


def test_result_landing_as_the_turn_closes_is_not_lost(monkeypatch):
    prompts = []
    sent, send = _sender()

    async def respond(user_id, text, interrupt_queue=None, **kwargs):
        prompts.append(text)
        if len(prompts) == 1:
            # The run has done its last queue check; the handle is still live.
            assert interrupt_hub.queue_is_live(interrupt_queue)
            interrupt_queue.put_nowait(_result(send))
        return "reply"

    monkeypatch.setattr(AI, "respond", respond)

    async def run():
        await core.process_message(UID, "hey there", send)
        await _settle()

    asyncio.run(asyncio.wait_for(run(), 10))
    assert len(prompts) == 2 and "42" in prompts[1]


def test_waits_for_a_running_turn(monkeypatch):
    prompts = []

    async def respond(user_id, text, **kwargs):
        prompts.append(text)
        return "reply"

    monkeypatch.setattr(AI, "respond", respond)
    _, send = _sender()

    async def run():
        async with core.get_user_run_lock(UID):
            core.queue_background_result(_result(send))
            await asyncio.sleep(0.2)
            assert prompts == []
        await _settle()

    asyncio.run(asyncio.wait_for(run(), 10))
    assert len(prompts) == 1


def test_failed_followup_still_delivers_results(monkeypatch, clean):
    async def respond(*args, **kwargs):
        raise RuntimeError("model down")

    monkeypatch.setattr(AI, "respond", respond)
    sent, send = _sender()

    async def run():
        core.queue_background_result(_result(send))
        await _settle()

    asyncio.run(asyncio.wait_for(run(), 10))
    assert "42" in sent[-1]
    assert clean[-1][0] == "assistant" and "42" in clean[-1][1]


def test_runaway_chain_pauses_and_says_so(monkeypatch):
    monkeypatch.setenv("TALOS_FOLLOWUP_MAX_CHAIN", "2")
    turns = []
    sent, send = _sender()

    async def respond(user_id, text, **kwargs):
        turns.append(text)
        if text.startswith(core.FOLLOWUP_PREFIX):
            core.queue_background_result(_result(send))
        return "more to do"

    monkeypatch.setattr(AI, "respond", respond)

    async def run():
        core.queue_background_result(_result(send))
        await _settle()
        assert len(turns) == 2
        assert "pausing" in sent[-1] and "42" in sent[-1]
        # The user replying starts the count again.
        await core.process_message(UID, "keep going", send)
        assert UID not in core._FOLLOWUP_CHAIN

    asyncio.run(asyncio.wait_for(run(), 10))


def test_stop_drops_waiting_results_and_cancels_a_followup(monkeypatch):
    started = []
    _, send = _sender()

    async def respond(user_id, text, **kwargs):
        started.append(text)
        await asyncio.sleep(60)

    monkeypatch.setattr(AI, "respond", respond)

    async def run():
        async with core.get_user_run_lock(UID):
            core.queue_background_result(_result(send))
            await asyncio.sleep(0.05)
            assert core.stop_user_runs(UID)["run_stopped"] is True
        await _settle()
        assert started == []

        core.queue_background_result(_result(send))
        while not started:
            await asyncio.sleep(0.01)
        assert core.stop_user_runs(UID)["run_stopped"] is True
        await _settle()

    asyncio.run(asyncio.wait_for(run(), 10))
    assert len(started) == 1


def test_web_chat_keeps_messages_sent_after_the_response(monkeypatch):
    import json
    from types import SimpleNamespace

    import telegram_bot

    senders = []

    async def process(user_id, text, send_func):
        senders.append(send_func)
        await send_func("I'll report back.")

    monkeypatch.setattr(telegram_bot.core, "process_message", process)
    telegram_bot.web_late_events.clear()

    async def body():
        return {"message": "do it"}

    monkeypatch.setattr(telegram_bot, "validate_session", lambda token: True)
    monkeypatch.setattr(telegram_bot, "validate_csrf", lambda token: True)
    chat, late = telegram_bot.handle_api_chat, telegram_bot.handle_api_chat_late

    async def run():
        response = await chat(SimpleNamespace(json=body, cookies={}))
        assert [e["text"] for e in json.loads(response.body)["events"]] == ["I'll report back."]
        await senders[0]("Here it is.")

        async def poll(after):
            return json.loads((await late(SimpleNamespace(query={"after": str(after)}, cookies={}))).body)["events"]

        first = await poll(0)
        assert [e["text"] for e in first] == ["Here it is."]
        assert await poll(0) == first  # unconfirmed: sent again
        assert await poll(first[-1]["id"]) == []

    asyncio.run(run())
