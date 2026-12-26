"""Regression tests for image metadata on Groq fallback requests."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
import model_router


def test_groq_fallback_strips_image_b64_from_all_messages(monkeypatch):
    sent_requests = []

    async def fail_primary(*args, **kwargs):
        raise RuntimeError("primary unavailable")

    async def capture_groq_request(_client, kwargs):
        sent_requests.append(kwargs)
        return {"content": "fallback response", "tool_calls": [], "message": None}

    monkeypatch.setattr(db, "get_fallback_model", lambda _user_id: "groq/openai/gpt-oss-120b")
    monkeypatch.setattr(model_router, "_provider_enabled", lambda _provider: True)
    monkeypatch.setattr(model_router, "_get_groq_client", lambda: object())
    monkeypatch.setattr(model_router, "_openai_chat", capture_groq_request)
    monkeypatch.setitem(model_router._CALLERS, "openai", fail_primary)

    messages = [
        {"role": "user", "content": "Earlier image", "image_b64": "history-image"},
        {"role": "user", "content": "[Image] What is this?", "image_b64": "current-image"},
    ]

    result = asyncio.run(model_router.call_model("openai/primary", messages, None, user_id=42))

    assert "fallback response" in result["content"]
    sent_messages = sent_requests[0]["messages"]
    assert all("image_b64" not in message for message in sent_messages)
    assert [message["content"] for message in sent_messages] == [
        "Earlier image",
        "[Image] What is this?",
    ]
    assert all("image_b64" in message for message in messages)
