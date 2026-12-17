import csv
import json
from pathlib import Path

import pytest

from scripts.prepare_private_hansard_rehearsal import prepare_sample


def _source(path: Path) -> None:
    columns = [
        "turn_key",
        "record_id",
        "text_clean",
        "speech_date",
        "chamber",
        "calculated_word_count",
        "hostility_eligible",
        "hostility_present",
        "provider_response",
        "speaker_name",
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for index in range(12):
            writer.writerow(
                {
                    "turn_key": f"turn-{index}",
                    "record_id": f"record-{index}",
                    "text_clean": f"Synthetic policy speech {index}.",
                    "speech_date": "2025-01-01",
                    "chamber": "House",
                    "calculated_word_count": 4,
                    "hostility_eligible": "true" if index != 11 else "false",
                    "hostility_present": "YES",
                    "provider_response": "must not be exported",
                    "speaker_name": "must not be exported",
                }
            )


def test_private_sample_is_deterministic_minimal_and_hash_manifested(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    source = tmp_path / "source.csv"
    _source(source)
    first = root / "data" / "first.csv"
    second = root / "data" / "second.csv"

    manifest = prepare_sample(source, first, seed="test-v1", limit=5, repository_root=root)
    prepare_sample(source, second, seed="test-v1", limit=5, repository_root=root)

    assert first.read_bytes() == second.read_bytes()
    with first.open("r", encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 5
    assert set(rows[0]) == {"external_id", "text", "speech_date", "chamber", "word_count"}
    assert len({row["external_id"] for row in rows}) == 5
    assert all("provider_response" not in row and "speaker_name" not in row for row in rows)
    assert manifest["selection"]["eligible_rows_seen"] == 11
    assert manifest["export"]["contains_prior_labels_or_ai_outputs"] is False
    stored_manifest = json.loads(first.with_suffix(".csv.manifest.json").read_text(encoding="utf-8"))
    assert stored_manifest["export"]["sha256"] == manifest["export"]["sha256"]


def test_private_sample_refuses_unignored_output_and_existing_files(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    source = tmp_path / "source.csv"
    _source(source)
    with pytest.raises(ValueError, match="ignored data"):
        prepare_sample(source, root / "public.csv", limit=5, repository_root=root)

    output = root / "data" / "sample.csv"
    prepare_sample(source, output, limit=5, repository_root=root)
    with pytest.raises(FileExistsError, match="already exists"):
        prepare_sample(source, output, limit=5, repository_root=root)


def test_private_sample_fails_closed_when_sample_is_too_small(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    source = tmp_path / "source.csv"
    _source(source)
    with pytest.raises(ValueError, match="unique eligible records"):
        prepare_sample(source, root / "data" / "sample.csv", limit=12, repository_root=root)
