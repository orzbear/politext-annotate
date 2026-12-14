from __future__ import annotations

import json
from pathlib import Path

from political_annotator.study import validate_config, validate_values

FIXTURE = Path(__file__).parent / "fixtures" / "phase2_transport_stance.json"


def test_phase2_political_text_codebook_fixture_is_valid_and_covers_all_decisions() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture["fixture"]["source"].startswith("Synthetic")
    assert "Not independently validated" in fixture["fixture"]["research_validity"]

    study = validate_config(fixture["study"])
    field = study["fields"][0]
    codes = {choice["code"] for choice in field["choices"]}
    records = fixture["acceptance_records"]
    assert len(records) >= 5
    assert {record["expected_values"]["position"] for record in records} == codes
    assert len({record["id"] for record in records}) == len(records)

    for record in records:
        values, errors = validate_values(study, record["expected_values"], record["text"])
        assert errors == {}, record["id"]
        assert values == record["expected_values"], record["id"]
