from __future__ import annotations

import json
from io import BytesIO
from urllib.error import HTTPError

import pytest

from political_annotator.providers import ProviderError, generate, transport

SCHEMA = {"type": "object", "properties": {"label": {"type": "string"}}, "required": ["label"]}
REQUEST = {"system": "Return JSON.", "user": "Synthetic text.", "schema": SCHEMA}


@pytest.fixture
def provider_keys(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "openai-test-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-secret")


def test_openai_valid_structured_response_and_payload(provider_keys) -> None:
    calls = []

    def send(url, headers, payload):
        calls.append((url, headers, payload))
        return {
            "model": "mock-openai",
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": '{"label":"support"}'}]}],
            "usage": {"input_tokens": 12, "output_tokens": 3},
        }

    result = generate({"provider": "openai", "model": "mock-model", "generation": {}}, REQUEST, send=send)

    assert result["complete"] is True
    assert result["values"] == {"label": "support"}
    assert result["usage"] == {"input": 12, "output": 3}
    assert result["returned_model"] == "mock-openai"
    url, headers, payload = calls[0]
    assert url.endswith("/v1/responses")
    assert headers["Authorization"] == "Bearer openai-test-secret"
    assert payload["text"]["format"]["schema"] == SCHEMA
    assert payload["store"] is False


@pytest.mark.parametrize(
    ("content", "refused"),
    [
        ([{"type": "output_text", "text": "not-json"}], False),
        ([{"type": "refusal", "refusal": "Synthetic refusal."}], True),
    ],
    ids=["malformed-json", "refusal"],
)
def test_openai_malformed_and_refused_outputs_are_classified(provider_keys, content, refused) -> None:
    result = generate(
        {"provider": "openai", "model": "mock-model", "generation": {}},
        REQUEST,
        send=lambda *_: {"status": "completed", "output": [{"type": "message", "content": content}]},
    )

    assert result["complete"] is True
    assert result["values"] is None
    assert result["refused"] is refused
    if refused:
        assert result["refusal_reason"] == "Synthetic refusal."


@pytest.mark.parametrize(
    ("response", "refusal_reason"),
    [
        ({"promptFeedback": {"blockReason": "SAFETY"}}, "Provider blocked the response (SAFETY)"),
        ({"candidates": [{"finishReason": "SAFETY"}]}, "Provider blocked the response (SAFETY)"),
    ],
    ids=["prompt-block", "candidate-block"],
)
def test_gemini_safety_blocks_are_refusals(provider_keys, response, refusal_reason) -> None:
    result = generate(
        {"provider": "gemini", "model": "mock-model", "generation": {}},
        REQUEST,
        send=lambda *_: response,
    )

    assert result["refused"] is True
    assert result["complete"] is False
    assert result["refusal_reason"] == refusal_reason


def test_gemini_valid_response_preserves_schema_constraints(provider_keys) -> None:
    calls = []

    def send(url, headers, payload):
        calls.append((url, headers, payload))
        return {
            "modelVersion": "mock-gemini",
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"label":"support"}'}]}}],
            "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 3},
        }

    result = generate({"provider": "gemini", "model": "mock-model", "generation": {}}, REQUEST, send=send)

    assert result["complete"] is True
    assert result["values"] == {"label": "support"}
    assert result["usage"] == {"input": 12, "output": 3}
    assert result["returned_model"] == "mock-gemini"
    url, headers, payload = calls[0]
    assert url.endswith("/models/mock-model:generateContent")
    assert headers["x-goog-api-key"] == "gemini-test-secret"
    assert payload["generationConfig"]["responseJsonSchema"] == SCHEMA


@pytest.mark.parametrize(
    ("status", "retryable", "ambiguous"),
    [(400, False, False), (429, True, False), (500, False, True), (503, False, True)],
    ids=["schema-rejected", "rate-limited", "server-error", "service-unavailable"],
)
def test_transport_classifies_provider_http_failures(monkeypatch, status, retryable, ambiguous) -> None:
    def reject_request(_request, timeout):
        assert timeout == 120
        raise HTTPError("https://provider.invalid", status, "synthetic failure", {}, BytesIO(b"sensitive body"))

    monkeypatch.setattr("political_annotator.providers.urlopen", reject_request)

    with pytest.raises(ProviderError) as raised:
        transport("https://provider.invalid", {}, {})

    assert raised.value.retryable is retryable
    assert raised.value.ambiguous is ambiguous
    assert "sensitive body" not in str(raised.value)
    assert "schema" not in str(raised.value).lower()  # no provider body or prompt is echoed


def test_transport_timeout_is_ambiguous_and_provider_payload_is_json(monkeypatch) -> None:
    seen = {}

    def time_out(_request, timeout):
        seen["timeout"] = timeout
        raise TimeoutError("synthetic timeout")

    monkeypatch.setattr("political_annotator.providers.urlopen", time_out)
    with pytest.raises(ProviderError) as raised:
        transport("https://provider.invalid", {}, {"synthetic": True})

    assert raised.value.ambiguous is True
    assert raised.value.retryable is False
    assert "synthetic timeout" not in str(raised.value)
    assert seen["timeout"] == 120


def test_transport_parses_json_and_rejects_unreadable_response(monkeypatch) -> None:
    monkeypatch.setattr("political_annotator.providers.urlopen", lambda *_args, **_kwargs: BytesIO(b'{"ok":true}'))
    assert transport("https://provider.invalid", {}, {}) == {"ok": True}

    monkeypatch.setattr("political_annotator.providers.urlopen", lambda *_args, **_kwargs: BytesIO(b"not-json"))
    with pytest.raises(ProviderError, match="unreadable JSON"):
        transport("https://provider.invalid", {}, {})


def test_schema_rejection_request_does_not_leak_provider_error_body(provider_keys) -> None:
    def reject_schema(*_args):
        raise ProviderError("Provider HTTP 400")

    with pytest.raises(ProviderError, match="Provider HTTP 400") as raised:
        generate({"provider": "openai", "model": "mock-model", "generation": {}}, REQUEST, send=reject_schema)

    assert "openai-test-secret" not in str(raised.value)
    assert json.dumps(REQUEST) not in str(raised.value)
