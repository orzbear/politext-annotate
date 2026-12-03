from __future__ import annotations

import pytest

from political_annotator.ingest import map_records, parse_upload
from political_annotator.metrics import categorical, evaluate
from political_annotator.presets import available_presets, starter_config
from political_annotator.providers import settings
from political_annotator.study import DEFAULT, output_schema, validate_config, validate_values


def test_neutral_project_starters_are_valid_and_independent() -> None:
    assert [preset["id"] for preset in available_presets()] == ["blank", "binary", "evidence"]
    first = starter_config("binary")
    second = starter_config("binary")
    first["fields"][0]["label"] = "Changed locally"
    assert second["fields"][0]["label"] == "Feature present"
    assert starter_config("evidence")["fields"][1]["type"] == "evidence"


def test_import_formats_and_duplicate_diagnostics() -> None:
    assert parse_upload("one.txt", "héllo".encode())[0]["text"] == "héllo"
    rows = parse_upload("data.jsonl", b'{"id":"a","text":"one"}\n{"id":"a","text":"two"}\n')
    records, errors = map_records(rows, "text", "id")
    assert records == []
    assert errors[0]["errors"] == ["Duplicate ID"]


def test_study_validator_conditions_and_evidence() -> None:
    config = validate_config({**DEFAULT, "fields": [
        {"key":"present","label":"Present","type":"boolean","required":True},
        {"key":"target","label":"Target","type":"short_text","required":True,"visible_when":{"field":"present","equals":True}},
        {"key":"evidence","label":"Evidence","type":"evidence","required":True,"visible_when":{"field":"present","equals":True}},
    ]})
    values, errors = validate_values(config, {"present":False,"target":"stale","evidence":[{"start":0,"end":3,"text":"bad"}]}, "good")
    assert values == {"present":False,"target":None,"evidence":None}
    assert errors == {}
    values, errors = validate_values(config, {"present":True,"target":"yes","evidence":[{"start":0,"end":3,"text":"bad"}]}, "good")
    assert "evidence" in errors
    assert output_schema(config)["required"] == ["present", "target", "evidence"]


def test_provider_settings_are_provider_specific() -> None:
    assert settings({"provider":"openai","model":"gpt-test","generation":{"reasoning_effort":"low"}})["provider"] == "openai"
    with pytest.raises(ValueError):
        settings({"provider":"gemini","model":"gemini-test","generation":{"reasoning_effort":"low"}})


def test_metrics_make_undefined_values_explicit() -> None:
    metric = categorical([], ["yes", "no"])
    assert metric["accuracy"] is None and metric["kappa"] is None
    config = validate_config(DEFAULT)
    report = evaluate(config, {"a":{"topic":"public_policy"}}, {"a":{"status":"invalid"}})
    assert report["coverage"] == {"invalid": 1}
    assert report["valid_prediction_count"] == 0

