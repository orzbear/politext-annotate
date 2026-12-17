"""Prepare a private, deterministic Hansard import file for local app rehearsal.

The output contains only source identifiers, text, and minimal neutral metadata.
It intentionally excludes existing AI predictions, human labels, speaker names,
provider responses, and provenance fields. Keep the output under ignored ``data/``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import heapq
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

OUTPUT_COLUMNS = ("external_id", "text", "speech_date", "chamber", "word_count")
REQUIRED_SOURCE_COLUMNS = {
    "turn_key",
    "record_id",
    "text_clean",
    "speech_date",
    "chamber",
    "calculated_word_count",
    "hostility_eligible",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_write(path: Path, writer: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        writer(temporary_path)
        temporary_path.replace(path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def prepare_sample(
    source_csv: Path,
    output_csv: Path,
    *,
    seed: str = "pta-private-hansard-rehearsal-v1",
    limit: int = 1000,
    repository_root: Path | None = None,
) -> dict[str, Any]:
    """Create a hash-ranked unique-text sample and a non-row-level manifest."""
    source_csv = source_csv.resolve(strict=True)
    output_csv = output_csv.resolve()
    repository_root = (repository_root or Path(__file__).resolve().parents[1]).resolve()
    private_data_root = (repository_root / "data").resolve()
    if not output_csv.is_relative_to(private_data_root):
        raise ValueError("Output must be inside this repository's ignored data/ directory.")
    manifest_path = output_csv.with_suffix(output_csv.suffix + ".manifest.json")
    if output_csv.exists() or manifest_path.exists():
        raise FileExistsError("Output or manifest already exists; choose a new path to preserve prior evidence.")
    if limit < 1:
        raise ValueError("limit must be at least one")
    if not seed.strip():
        raise ValueError("seed must not be empty")

    # Store only the best hash-ranked rows. A negative rank makes heap[0] the
    # worst retained candidate, so memory use stays bounded by the sample size.
    candidates: list[tuple[int, str, str, str, str, str, str]] = []
    seen_ids: set[str] = set()
    seen_text_hashes: set[str] = set()
    eligible_rows = 0
    duplicate_ids = 0
    duplicate_texts = 0
    # Canonical speech texts can be larger than csv's conservative 128 KiB default.
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    with source_csv.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        missing = REQUIRED_SOURCE_COLUMNS - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"Source CSV is missing required columns: {', '.join(sorted(missing))}")
        for row in reader:
            if (row.get("hostility_eligible") or "").strip().lower() != "true":
                continue
            text = row.get("text_clean") or ""
            record_id = (row.get("record_id") or "").strip()
            turn_key = (row.get("turn_key") or "").strip()
            if not text.strip() or not record_id or not turn_key:
                continue
            eligible_rows += 1
            if record_id in seen_ids:
                duplicate_ids += 1
                continue
            seen_ids.add(record_id)
            text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if text_hash in seen_text_hashes:
                duplicate_texts += 1
                continue
            seen_text_hashes.add(text_hash)
            rank = int.from_bytes(
                hashlib.sha256(f"{seed}\0{turn_key}".encode("utf-8")).digest(), "big"
            )
            candidate = (
                -rank,
                record_id,
                text,
                (row.get("speech_date") or "").strip(),
                (row.get("chamber") or "").strip(),
                (row.get("calculated_word_count") or "").strip(),
                text_hash,
            )
            if len(candidates) < limit:
                heapq.heappush(candidates, candidate)
            elif rank < -candidates[0][0]:
                heapq.heapreplace(candidates, candidate)

    if len(candidates) < limit:
        raise ValueError(
            f"Only {len(candidates)} unique eligible records found; {limit} requested."
        )

    ordered = sorted(candidates, key=lambda item: (-item[0], item[1]))

    def write_csv(path: Path) -> None:
        with path.open("w", encoding="utf-8", newline="") as destination:
            writer = csv.DictWriter(destination, fieldnames=OUTPUT_COLUMNS, lineterminator="\n")
            writer.writeheader()
            for _, record_id, text, speech_date, chamber, word_count, _ in ordered:
                writer.writerow(
                    {
                        "external_id": record_id,
                        "text": text,
                        "speech_date": speech_date,
                        "chamber": chamber,
                        "word_count": word_count,
                    }
                )

    _atomic_write(output_csv, write_csv)
    manifest: dict[str, Any] = {
        "format": "pta-private-hansard-rehearsal-v1",
        "purpose": "Local application workflow rehearsal; not a research evaluation sample.",
        "source_filename": source_csv.name,
        "selection": {
            "method": "SHA-256 rank over seed and source turn key; lowest ranks selected",
            "seed": seed,
            "requested_records": limit,
            "selected_records": len(ordered),
            "eligible_rows_seen": eligible_rows,
            "duplicate_ids_skipped": duplicate_ids,
            "duplicate_texts_skipped": duplicate_texts,
            "selection_id_list_sha256": hashlib.sha256(
                "\n".join(item[1] for item in ordered).encode("utf-8")
            ).hexdigest(),
            "ordered_text_hashes_sha256": hashlib.sha256(
                "\n".join(item[6] for item in ordered).encode("ascii")
            ).hexdigest(),
        },
        "export": {
            "filename": output_csv.name,
            "sha256": sha256_file(output_csv),
            "bytes": output_csv.stat().st_size,
            "columns": list(OUTPUT_COLUMNS),
            "contains_source_text": True,
            "contains_prior_labels_or_ai_outputs": False,
        },
        "handling": "Private local data. Do not commit, upload, or share without rights review.",
    }

    def write_manifest(path: Path) -> None:
        path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    _atomic_write(manifest_path, write_manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Local canonical source CSV")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "private-rehearsal" / "hansard-1000.csv",
        help="Output CSV; must remain beneath this repository's ignored data/ directory",
    )
    parser.add_argument("--seed", default="pta-private-hansard-rehearsal-v1")
    parser.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args()
    try:
        manifest = prepare_sample(args.source, args.output, seed=args.seed, limit=args.limit)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({"output": str(args.output.resolve()), "manifest": manifest}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
