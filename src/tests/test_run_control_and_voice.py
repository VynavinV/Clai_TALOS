"""Run control across channels, and the shared speech-to-text module."""

import asyncio
import os
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("TALOS_LAZY_TOOLS", "0")

import bot_handlers
import core
import db
import mobile_api
import panel_popups
import speech_to_text
from test_mobile_api import _client, _create_token, _fresh_db, _make_app, _reset_module_state


def test_stop_all_runs_reaches_every_channel(monkeypatch):
    """The dashboard's user id differs from Telegram's; stop must hit both."""
    asked = []
    monkeypatch.setattr(core.AI, "stop_background_subagents", lambda user_id=None: asked.append(user_id) or 2)

    async def run():
        started = asyncio.Event()

        async def fake_impl(user_id, text, send_func, model_override=None):
            started.set()
            await asyncio.sleep(60)

        monkeypatch.setattr(core, "_process_message_impl", fake_impl)
        telegram = asyncio.create_task(core.process_message(5551, "hi there", None))
        web = asyncio.create_task(core.process_message(-99, "hi there", None))
        await started.wait()
        await asyncio.sleep(0)
        result = core.stop_all_runs()
        await asyncio.gather(telegram, web, return_exceptions=True)
        assert telegram.cancelled() and web.cancelled()
        assert result == {"run_stopped": True, "agents_stopped": 2}
        assert core.stop_all_runs()["run_stopped"] is False

    asyncio.run(run())
    assert asked[0] is None  # None = every user's agents


def test_image_turn_can_be_interrupted_from_another_channel(monkeypatch):
    monkeypatch.setattr(core.AI, "stop_background_subagents", lambda user_id=None: 0)

    async def run():
        async def slow_image(*_):
            await asyncio.sleep(60)

        monkeypatch.setattr(core, "_process_image_message_impl", slow_image)
        turn = asyncio.create_task(core.process_image_message(8, "what is it", "b64", None))
        await asyncio.sleep(0)
        assert core.interrupt_user_run(8)["run_stopped"] is True
        await asyncio.gather(turn, return_exceptions=True)
        assert turn.cancelled()
        assert 8 not in core._ACTIVE_RUNS and 8 not in core._INTERRUPTED_BY_USER

    asyncio.run(run())


def test_mobile_message_replaces_a_telegram_run_instead_of_overlapping(tmp_path, monkeypatch):
    _reset_module_state()
    _fresh_db(monkeypatch, tmp_path)
    monkeypatch.setattr(core.AI, "stop_background_subagents", lambda user_id=None: 0)
    monkeypatch.setattr(mobile_api, "_make_telegram_mirror", lambda user_id: None)
    log = []

    async def fake_impl(user_id, text, send_func, model_override=None):
        log.append(f"start {text}")
        try:
            if text == "telegram job":
                await asyncio.sleep(60)
        finally:
            log.append(f"end {text}")

    monkeypatch.setattr(core, "_process_message_impl", fake_impl)

    async def run():
        async def telegram():
            async with bot_handlers._get_user_process_lock(77):
                await core.process_message(77, "telegram job", None)

        tg = asyncio.create_task(telegram())
        await asyncio.sleep(0.01)
        await mobile_api._execute_mobile_run(1, "run1", 77, "from glasses", False)
        await asyncio.gather(tg, return_exceptions=True)

    asyncio.run(run())
    assert log == ["start telegram job", "end telegram job", "start from glasses", "end from glasses"]


def test_mobile_yes_answers_the_pending_confirm(tmp_path, monkeypatch):
    _reset_module_state()
    _fresh_db(monkeypatch, tmp_path)

    async def must_not_run(*_a, **_k):
        raise AssertionError("answering a confirm must not start a run")

    monkeypatch.setattr(mobile_api, "_execute_mobile_run", must_not_run)
    hub = panel_popups.PanelPopupHub()
    monkeypatch.setattr(panel_popups, "hub", hub)

    async def run():
        token_id, token = _create_token()
        client = await _client(_make_app({}))
        try:
            popup = hub.create_confirm("Deploy?", "Ship it?", 60)
            res = await client.post(
                "/api/mobile/message", json={"text": "Yes."}, headers={"Authorization": f"Bearer {token}"}
            )
            body = await res.json()
            assert res.status == 202 and body["answered"] is True
            assert (await hub.wait_for_answer(popup["id"], 1))["answer"] == "yes"
            events = db.list_mobile_events(token_id, since=0)
            assert [e["type"] for e in events] == ["text", "run_done"]
            assert {e["run_id"] for e in events} == {body["run_id"]}
        finally:
            await client.close()

    asyncio.run(run())


def test_transcribe_uses_faster_whisper(monkeypatch):
    class Model:
        def __init__(self, *_a, **_k):
            pass

        def transcribe(self, path, language=None):
            return iter([types.SimpleNamespace(text=" hello"), types.SimpleNamespace(text=" there ")]), None

    monkeypatch.setattr(speech_to_text, "_engine", None)
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    assert asyncio.run(speech_to_text.transcribe("x.wav", "en")) == "hello there"


def test_transcribe_reports_missing_engine(monkeypatch):
    monkeypatch.setattr(speech_to_text, "_engine", None)
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    monkeypatch.setitem(sys.modules, "whisper", None)
    with pytest.raises(speech_to_text.SpeechToTextUnavailable, match="pip install faster-whisper"):
        asyncio.run(speech_to_text.transcribe("x.wav"))
