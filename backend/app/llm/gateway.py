"""The only place the app talks to a model.

call_model(prompt_id, inputs, schema) loads a versioned prompt file, calls the configured
provider (Ollama or Anthropic), parses JSON into the Pydantic schema, retries once with the
validation error, and returns the object plus usage. Callers never see raw model text.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import settings

PROMPTS = Path(__file__).parent / "prompts"
T = TypeVar("T", bound=BaseModel)

# USD per million tokens (input, output). Update when pinning a new model.
PRICES = {"claude-haiku-5-5": (0.10, 0.50)}  # prompts up to 100K tokens; checked 30 Dec 2026


class ModelError(Exception):
    """Raised after the retry fails; the caller sends the case to needs_review."""


@dataclass
class Result:
    data: BaseModel
    model: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    cost_usd: float


def load_prompt(prompt_id: str) -> str:
    return (PROMPTS / f"{prompt_id}.md").read_text()


def _extract_json(text: str) -> str:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("no JSON object in model output")
    return match.group(0)


def _call_anthropic(system: str, user: str, schema: dict) -> tuple[str, int, int]:
    import anthropic

    if not settings.anthropic_api_key or settings.anthropic_api_key.startswith("your-"):
        raise ModelError("ANTHROPIC_API_KEY is not set (see .env.example)")
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    try:
        # no temperature/top_p: Haiku 5.5 rejects them. Low effort keeps its default thinking short.
        msg = client.messages.create(
            model=settings.anthropic_model,
            max_tokens=8000,
            extra_body={"output_config": {"effort": "low"}},
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.APIError as e:
        raise ModelError(f"anthropic unavailable: {e}") from e
    text = "".join(b.text for b in msg.content if b.type == "text")
    u = msg.usage
    cached = (getattr(u, "cache_creation_input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
    return text, u.input_tokens + cached, u.output_tokens


def _call_ollama(system: str, user: str, schema: dict) -> tuple[str, int, int]:
    r = httpx.post(
        f"{settings.ollama_url}/api/chat",
        json={
            "model": settings.ollama_model,
            "stream": False,
            "format": schema,  # constrained decoding: a small model cannot leave the schema
            "options": {"temperature": 0},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        },
        timeout=180,
    )
    r.raise_for_status()
    body = r.json()
    return body["message"]["content"], body.get("prompt_eval_count", 0), body.get("eval_count", 0)


def _cost(model: str, tin: int, tout: int) -> float:
    pin, pout = PRICES.get(model, (0.0, 0.0))  # Ollama is free
    return (tin * pin + tout * pout) / 1_000_000


def call_model(prompt_id: str, inputs: str, schema: type[T]) -> Result:
    wanted = schema.model_json_schema()
    system = load_prompt(prompt_id) + "\n\nReply with one JSON object matching this schema:\n" + json.dumps(wanted)
    call = _call_anthropic if settings.model_provider == "anthropic" else _call_ollama
    user, total_in, total_out, last_error = inputs, 0, 0, None
    for _attempt in range(2):
        try:
            text, tin, tout = call(system, user, wanted)
        except httpx.HTTPError as e:
            raise ModelError(f"{settings.model_provider} unavailable: {e}") from e
        total_in += tin
        total_out += tout
        try:
            data = schema.model_validate_json(_extract_json(text))
            return Result(data, settings.model_id, prompt_id, total_in, total_out,
                          _cost(settings.model_id, total_in, total_out))
        except (ValueError, ValidationError) as e:
            last_error = str(e)
            user = f"{inputs}\n\nYour previous reply was invalid: {last_error}\nReply again with valid JSON only."
    raise ModelError(f"invalid output after retry: {last_error}")
