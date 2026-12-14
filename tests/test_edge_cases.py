from __future__ import annotations

import pytest

from political_annotator.exports import safe_cell
from political_annotator.ingest import map_records, parse_upload
from political_annotator.providers import ProviderError, settings
from political_annotator.study import DEFAULT, validate_config, validate_values


def test_import_rejects_encoding_and_malformed_jsonl() -> None:
    with pytest.raises(ValueError, match="UTF-8"):
        parse_upload("bad.csv", b"text\n\xff")
    with pytest.raises(ValueError, match="Line 2: invalid JSON"):
        parse_upload("bad.jsonl", b'{"text":"ok"}\nnot-json\n')


def test_import_preserves_metadata_and_rejects_bad_json_metadata() -> None:
    rows, errors = map_records([{"id": "a", "text": "hello", "number": 3}], "text", "id", ["number"])
    assert not errors and rows[0]["metadata"] == {"number": 3}
    rows, errors = map_records([{"id": "a", "text": "hello", "bad": {1, 2}}], "text", "id")
    assert not rows and errors[0]["errors"] == ["Metadata is not valid JSON"]


def test_schema_and_value_validation_rejects_prompt_and_evidence_errors() -> None:
    legacy_prompt = dict(DEFAULT)
    legacy_prompt.pop("prompt_sections")
    legacy_prompt["user_prompt"] = "$question"
    with pytest.raises(ValueError, match="User prompt must include"):
        validate_config(legacy_prompt)
    config = validate_config({**DEFAULT, "fields": [
        {"key": "present", "label": "Present", "type": "boolean", "required": True},
        {"key": "evidence", "label": "Evidence", "type": "evidence", "required": True,
         "visible_when": {"field": "present", "equals": True}},
    ]})
    values, errors = validate_values(config, {"present": True, "evidence": [{"start": 0, "end": 3, "text": "bad"}]}, "good")
    assert values["present"] is True and "evidence" in errors


def test_provider_settings_and_export_formula_safety() -> None:
    assert settings({"provider": "openai", "model": "test-model", "generation": {}})["generation"]["max_output_tokens"] == 2048
    with pytest.raises(ValueError, match="Unsupported generation"):
        settings({"provider": "gemini", "model": "test-model", "generation": {"reasoning_effort": "low"}})
    assert safe_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert safe_cell("ordinary text") == "ordinary text"


def test_provider_error_keeps_retry_and_ambiguity_flags() -> None:
    retryable = ProviderError("rate limited", retryable=True)
    ambiguous = ProviderError("unknown outcome", ambiguous=True)
    assert retryable.retryable and not retryable.ambiguous
    assert ambiguous.ambiguous and not ambiguous.retryable
