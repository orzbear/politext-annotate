from __future__ import annotations

import copy
import json

import pytest

from political_annotator.presets import available_presets, starter_config
from political_annotator.study import (
    DEFAULT,
    parse_config,
    render,
    validate_config,
    validate_values,
)


@pytest.mark.parametrize("guidance", ["definition", "include", "exclude", "examples"])
def test_choice_requires_complete_codebook_guidance(guidance: str) -> None:
    config = copy.deepcopy(DEFAULT)
    config["fields"][0]["choices"][0][guidance] = "  "

    with pytest.raises(ValueError, match=guidance):
        validate_config(config)


def test_decision_rules_are_required_and_rendered_for_the_model() -> None:
    config = copy.deepcopy(DEFAULT)
    config["decision_rules"] = " "
    with pytest.raises(ValueError, match="decision rules"):
        validate_config(config)

    config = validate_config({**DEFAULT, "decision_rules": "Use the overall position; do not infer intent."})
    request = render(config, "Synthetic transport proposal.", {})
    assert '"decision_rules":"Use the overall position; do not infer intent."' in request["user"]
    assert "Synthetic transport proposal." in request["user"]


def test_yaml_configuration_uses_the_same_codebook_validation() -> None:
    import yaml

    config = copy.deepcopy(DEFAULT)
    config["fields"][0]["choices"][0]["examples"] = ""
    with pytest.raises(ValueError, match="examples"):
        parse_config(yaml.safe_dump(config))


def test_all_neutral_starters_have_editable_codebook_guidance() -> None:
    assert [preset["id"] for preset in available_presets()] == ["blank", "binary", "evidence"]
    for preset in available_presets():
        config = starter_config(preset["id"])
        assert config["decision_rules"].strip()
        assert config["system_prompt"] == config["prompt_sections"]["system"]["separator"].join(
            section["text"] for section in config["prompt_sections"]["system"]["sections"]
        )
        assert config["user_prompt"] == config["prompt_sections"]["user"]["separator"].join(
            section["text"] for section in config["prompt_sections"]["user"]["sections"]
        )
        for field in config["fields"]:
            for choice in field.get("choices", []):
                assert all(choice[key].strip() for key in ("definition", "include", "exclude", "examples"))


def test_measurement_level_defaults_from_type_and_rejects_mismatch() -> None:
    legacy = copy.deepcopy(DEFAULT)
    legacy["fields"][0].pop("measurement_level")
    validated = validate_config(legacy)
    assert validated["fields"][0]["measurement_level"] == "nominal"

    invalid = copy.deepcopy(DEFAULT)
    invalid["fields"][0]["measurement_level"] = "ordinal"
    with pytest.raises(ValueError, match="measurement level must be nominal"):
        validate_config(invalid)


def test_categorical_field_rejects_missing_choices() -> None:
    invalid = copy.deepcopy(DEFAULT)
    invalid["fields"][0]["choices"] = []
    with pytest.raises(ValueError, match="define 2"):
        validate_config(invalid)


def test_conditional_fields_accept_only_supported_earlier_values_and_clear_inactive_data() -> None:
    config = copy.deepcopy(DEFAULT)
    config["fields"].append({
        "key": "explanation", "label": "Explanation", "type": "short_text", "required": True,
        "visible_when": {"field": "topic", "equals": "other"},
    })
    validated = validate_config(config)
    values, errors = validate_values(validated, {"topic": "public_policy", "explanation": "stale"}, "Synthetic text")
    assert not errors and values["explanation"] is None
    values, errors = validate_values(validated, {"topic": "other", "explanation": "reason"}, "Synthetic text")
    assert not errors and values["explanation"] == "reason"

    invalid = copy.deepcopy(config)
    invalid["fields"][1]["visible_when"]["equals"] = "not_a_code"
    with pytest.raises(ValueError, match="unsupported by earlier field"):
        validate_config(invalid)

    required_config = copy.deepcopy(DEFAULT)
    required_config["fields"].append({
        "key": "rationale", "label": "Rationale", "type": "short_text", "required": False,
        "required_when": {"field": "topic", "equals": "other"},
    })
    required_config = validate_config(required_config)
    _, errors = validate_values(required_config, {"topic": "other"}, "Synthetic text")
    assert errors["rationale"] == "Required"
    _, errors = validate_values(required_config, {"topic": "public_policy"}, "Synthetic text")
    assert not errors


def test_conditional_codebook_config_is_exportable_as_json_without_schema_loss() -> None:
    config = copy.deepcopy(DEFAULT)
    config["fields"].append({
        "key": "evidence_note", "label": "Evidence note", "type": "short_text", "required": False,
        "visible_when": {"field": "topic", "equals": "other"},
    })
    normalized = validate_config(config)
    encoded = json.dumps(normalized)
    decoded = validate_config(json.loads(encoded))
    assert decoded == normalized
    assert decoded["fields"][1]["measurement_level"] == "text"
