"""Gateway tests use fake providers: no network, no cost."""
import pytest
from pydantic import BaseModel

from app.llm import gateway
from app.llm.gateway import ModelError, call_model


class Echo(BaseModel):
    answer: str


def test_valid_json_parsed(monkeypatch):
    monkeypatch.setattr(gateway, "_call_ollama", lambda s, u, j: ('{"answer": "ok"}', 10, 5))
    r = call_model("ping_v1", "say ok", Echo)
    assert r.data.answer == "ok" and r.cost_usd == 0


def test_retries_once_then_succeeds(monkeypatch):
    replies = iter([("not json", 10, 5), ('{"answer": "fixed"}', 12, 5)])
    monkeypatch.setattr(gateway, "_call_ollama", lambda s, u, j: next(replies))
    assert call_model("ping_v1", "x", Echo).data.answer == "fixed"


def test_fails_after_retry(monkeypatch):
    monkeypatch.setattr(gateway, "_call_ollama", lambda s, u, j: ('{"wrong": 1}', 10, 5))
    with pytest.raises(ModelError):
        call_model("ping_v1", "x", Echo)


def test_anthropic_placeholder_key_refused(monkeypatch):
    monkeypatch.setattr(gateway.settings, "model_provider", "anthropic")
    monkeypatch.setattr(gateway.settings, "anthropic_api_key", "your-anthropic-api-key-here")
    with pytest.raises(ModelError, match="not set"):
        call_model("ping_v1", "x", Echo)


def test_anthropic_request_has_no_sampling_parameters(monkeypatch):
    """Haiku 5.5 rejects temperature/top_p/top_k with a 400."""
    import sys
    from types import SimpleNamespace as NS

    sent = {}

    def create(**kwargs):
        sent.update(kwargs)
        return NS(content=[NS(type="thinking"), NS(type="text", text="{}")], usage=NS(input_tokens=5, output_tokens=1))

    fake = NS(Anthropic=lambda **_: NS(messages=NS(create=create)), APIError=RuntimeError)
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.setattr(gateway.settings, "anthropic_api_key", "test-value")
    assert gateway._call_anthropic("s", "u", {}) == ("{}", 5, 1)
    assert not {"temperature", "top_p", "top_k"} & sent.keys()
