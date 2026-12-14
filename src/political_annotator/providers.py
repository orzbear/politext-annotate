"""Small injectable provider boundary. No model names are frozen into studies."""
from __future__ import annotations

import json
import math
import os
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ProviderError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, ambiguous: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.ambiguous = ambiguous


def settings(raw: dict[str, Any]) -> dict[str, Any]:
    provider, model = raw.get("provider"), raw.get("model", "")
    if provider not in {"openai", "gemini"} or not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,150}", model):
        raise ValueError("Choose OpenAI or Gemini and supply a valid model identifier")
    generation = raw.get("generation", {})
    if not isinstance(generation, dict):
        raise ValueError("Generation settings must be an object")
    allowed = {"max_output_tokens", "temperature"} | ({"reasoning_effort"} if provider == "openai" else {"thinking_budget", "thinking_level"})
    if set(generation) - allowed:
        raise ValueError("Unsupported generation settings for this provider")
    tokens = generation.get("max_output_tokens", 2048)
    if type(tokens) is not int or not 128 <= tokens <= 128000:
        raise ValueError("max_output_tokens must be between 128 and 128000")
    if "temperature" in generation and (type(generation["temperature"]) not in {int, float} or not 0 <= generation["temperature"] <= 2):
        raise ValueError("temperature must be between 0 and 2")
    if "reasoning_effort" in generation and generation["reasoning_effort"] not in {"none", "minimal", "low", "medium", "high", "xhigh"}:
        raise ValueError("Invalid reasoning effort; model support varies")
    if "thinking_budget" in generation and (type(generation["thinking_budget"]) is not int or not -1 <= generation["thinking_budget"] <= 128000):
        raise ValueError("Invalid thinking budget")
    if "thinking_level" in generation and generation["thinking_level"] not in {"minimal", "low", "medium", "high"}:
        raise ValueError("Invalid thinking level")
    if "thinking_budget" in generation and "thinking_level" in generation:
        raise ValueError("Choose thinking budget or thinking level, not both")
    result = {"provider": provider, "model": model, "generation": {**generation, "max_output_tokens": tokens}}
    pricing = raw.get("pricing")
    if pricing is not None:
        if not isinstance(pricing, dict) or set(pricing) != {"input_per_million", "output_per_million"}:
            raise ValueError("Pricing needs input_per_million and output_per_million in USD")
        if any(type(v) not in {int, float} or not math.isfinite(v) or v < 0 for v in pricing.values()):
            raise ValueError("Prices must be finite nonnegative numbers")
        result["pricing"] = pricing
    return result


def connection_status() -> dict[str, bool]:
    return {"openai": bool(os.environ.get("OPENAI_API_KEY")), "gemini": bool(os.environ.get("GEMINI_API_KEY"))}


def transport(url: str, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
    request = Request(url, data=json.dumps(payload).encode(), headers={**headers, "Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=120) as response:
            result = json.loads(response.read(8 * 1024 * 1024))
    except HTTPError as exc:
        # Never store error bodies: they can echo credentials or unpublished inputs.
        raise ProviderError(f"Provider HTTP {exc.code}", retryable=exc.code == 429,
                            ambiguous=exc.code >= 500) from None
    except (URLError, TimeoutError, OSError):
        raise ProviderError("Network outcome unknown; inspect before retrying", ambiguous=True) from None
    except (ValueError, UnicodeDecodeError):
        raise ProviderError("Provider returned unreadable JSON") from None
    if not isinstance(result, dict):
        raise ProviderError("Provider response must be an object")
    return result


def generate(config: dict[str, Any], request: dict[str, Any], send=transport) -> dict[str, Any]:
    config = settings(config)
    provider, model, generation = config["provider"], config["model"], config["generation"]
    key = os.environ.get("OPENAI_API_KEY" if provider == "openai" else "GEMINI_API_KEY")
    if not key:
        raise ProviderError("Provider API key is not configured")
    if provider == "openai":
        payload = {"model": model, "instructions": request["system"], "input": request["user"],
                   "store": False, "text": {"format": {"type": "json_schema", "name": "annotation", "strict": True, "schema": request["schema"]}},
                   "max_output_tokens": generation["max_output_tokens"]}
        if "temperature" in generation:
            payload["temperature"] = generation["temperature"]
        if "reasoning_effort" in generation:
            payload["reasoning"] = {"effort": generation["reasoning_effort"]}
        response = send("https://api.openai.com/v1/responses", {"Authorization": f"Bearer {key}"}, payload)
        content_parts = [part for entry in response.get("output", []) if entry.get("type") == "message"
                         for part in entry.get("content", [])]
        refusal_parts = [part.get("refusal", "") for part in content_parts if part.get("type") == "refusal"]
        parts = [part.get("text", "") for part in content_parts if part.get("type") == "output_text"]
        content = "".join(parts)
        usage = response.get("usage", {})
        tokens = {"input": usage.get("input_tokens"), "output": usage.get("output_tokens")}
        complete = response.get("status") == "completed"
        refusal_reason = "\n".join(text for text in refusal_parts if text) or None
        incomplete = response.get("incomplete_details") or {}
        refused = bool(refusal_parts) or incomplete.get("reason") == "content_filter"
        if not refusal_reason and refused:
            refusal_reason = "Provider blocked the response (content_filter)"
    else:
        gen = {"responseMimeType": "application/json", "responseJsonSchema": request["schema"], "maxOutputTokens": generation["max_output_tokens"]}
        if "temperature" in generation:
            gen["temperature"] = generation["temperature"]
        if "thinking_budget" in generation:
            gen["thinkingConfig"] = {"thinkingBudget": generation["thinking_budget"]}
        if "thinking_level" in generation:
            gen["thinkingConfig"] = {"thinkingLevel": generation["thinking_level"]}
        payload = {"systemInstruction": {"parts": [{"text": request["system"]}]},
                   "contents": [{"role": "user", "parts": [{"text": request["user"]}]}], "generationConfig": gen}
        response = send(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {"x-goog-api-key": key}, payload)
        candidate = (response.get("candidates") or [{}])[0]
        finish_reason = candidate.get("finishReason")
        block_reason = (response.get("promptFeedback") or {}).get("blockReason")
        content = "".join(p.get("text", "") for p in candidate.get("content", {}).get("parts", []) if not p.get("thought"))
        usage = response.get("usageMetadata", {})
        tokens = {"input": usage.get("promptTokenCount"), "output": usage.get("candidatesTokenCount")}
        refusal_code = finish_reason or block_reason
        refused = refusal_code in {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}
        refusal_reason = f"Provider blocked the response ({refusal_code})" if refused else None
        complete = finish_reason == "STOP"
    try:
        parsed = json.loads(content)
    except (ValueError, TypeError):
        parsed = None
    # Store provider output for research provenance; scrub a key if a provider echoes it.
    response = json.loads(json.dumps(response).replace(key, "[REDACTED]"))
    return {"raw": response, "values": parsed, "usage": tokens, "complete": complete,
            "refused": refused, "refusal_reason": refusal_reason,
            "returned_model": response.get("model", response.get("modelVersion", model))}
