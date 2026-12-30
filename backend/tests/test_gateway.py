"""Gateway tests use fake providers: no network, no cost."""
import pytest
from pydantic import BaseModel

from app.llm import gateway
from app.llm.gateway import ModelError, call_model


class Echo(BaseModel):
    answer: str


def test_valid_json_parsed(monkeypatch):
    monkeypatch.setattr(gateway, "_call_ollama", lambda s, u: ('{"answer": "ok"}', 10, 5))
    r = call_model("ping_v1", "say ok", Echo)
    assert r.data.answer == "ok" and r.cost_usd == 0


def test_retries_once_then_succeeds(monkeypatch):
    replies = iter([("not json", 10, 5), ('{"answer": "fixed"}', 12, 5)])
    monkeypatch.setattr(gateway, "_call_ollama", lambda s, u: next(replies))
    assert call_model("ping_v1", "x", Echo).data.answer == "fixed"


def test_fails_after_retry(monkeypatch):
    monkeypatch.setattr(gateway, "_call_ollama", lambda s, u: ('{"wrong": 1}', 10, 5))
    with pytest.raises(ModelError):
        call_model("ping_v1", "x", Echo)


def test_anthropic_placeholder_key_refused(monkeypatch):
    monkeypatch.setattr(gateway.settings, "model_provider", "anthropic")
    monkeypatch.setattr(gateway.settings, "anthropic_api_key", "your-anthropic-api-key-here")
    with pytest.raises(ModelError, match="not set"):
        call_model("ping_v1", "x", Echo)
