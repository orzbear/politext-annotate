"""Preview and validate complete imports before opening a write transaction."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from political_annotator.db import Dataset, DatasetVersion, Record, digest

MAX_UPLOAD = int(os.environ.get("PTA_MAX_UPLOAD_MB", "20")) * 1024 * 1024
MAX_COMBINED_UPLOAD = 2 * MAX_UPLOAD


def parse_upload(name: str, content: bytes) -> list[dict[str, Any]]:
    if len(content) > MAX_UPLOAD:
        raise ValueError("Maximum upload is 20 MiB per file")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("File must use UTF-8 encoding") from exc
    suffix = name.lower().rsplit(".", 1)[-1]
    if suffix == "txt":
        return [{"text": text, "filename": name}]
    if suffix == "csv":
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("CSV needs unique column headers")
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError("CSV rows must match the header column count")
        return rows
    if suffix == "jsonl":
        rows = []
        for index, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                raise ValueError(f"Line {index}: empty JSONL record")
            try:
                row = json.loads(line)
            except ValueError as exc:
                raise ValueError(f"Line {index}: invalid JSON") from exc
            if not isinstance(row, dict):
                raise ValueError(f"Line {index}: expected an object")
            rows.append(row)
        return rows
    raise ValueError("Upload CSV, JSONL, or TXT files")


def map_records(rows: list[dict[str, Any]], text_key: str, id_key: str = "",
                metadata_keys: list[str] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    result, errors = [], []
    seen: set[str] = set()
    occurrences: dict[str, list[int]] = {}
    for position, row in enumerate(rows, 1):
        text = row.get(text_key)
        external = row.get(id_key) if id_key else f"record-{position:08d}"
        reasons = []
        if not isinstance(text, str) or not text.strip():
            reasons.append("Text must be a nonempty string")
        if not isinstance(external, (str, int)) or isinstance(external, bool) or not str(external).strip():
            reasons.append("ID must be nonempty text or an integer")
        external = str(external)
        occurrences.setdefault(external, []).append(position)
        if external in seen:
            reasons.append("Duplicate ID")
        seen.add(external)
        metadata = {key: row[key] for key in (metadata_keys if metadata_keys is not None else list(row)) if key in row and key not in {text_key, id_key}}
        try:
            digest(metadata)
        except (ValueError, TypeError):
            reasons.append("Metadata is not valid JSON")
        if reasons:
            errors.append({"row": position, "id": external, "errors": reasons})
        else:
            result.append({"external_id": external, "text": text, "metadata": metadata, "position": position})
    duplicate_ids = {external for external, positions in occurrences.items() if len(positions) > 1}
    if duplicate_ids:
        result = [row for row in result if row["external_id"] not in duplicate_ids]
        existing_duplicate_rows = {int(row["row"]) for row in errors if "Duplicate ID" in row.get("errors", [])}
        for external in sorted(duplicate_ids):
            for position in occurrences[external]:
                if position not in existing_duplicate_rows:
                    errors.append({"row": position, "id": external, "errors": ["Duplicate ID"]})
    if not rows:
        errors.append({"row": 0, "errors": ["Dataset is empty"]})
    return result, errors


def import_records(session: Session, project_id: str, name: str, records: list[dict[str, Any]],
                   source: dict[str, Any], dataset_id: str | None = None) -> DatasetVersion:
    if dataset_id:
        dataset = session.scalar(select(Dataset).where(Dataset.id == dataset_id, Dataset.project_id == project_id).with_for_update())
        if not dataset:
            raise ValueError("Dataset does not belong to this project")
    else:
        dataset = Dataset(project_id=project_id, name=name)
        session.add(dataset)
        session.flush()
    number = (session.scalar(select(func.max(DatasetVersion.number)).where(DatasetVersion.dataset_id == dataset.id)) or 0) + 1
    version = DatasetVersion(dataset_id=dataset.id, number=number,
                             manifest={"source": source, "count": len(records), "sha256": digest(records)})
    session.add(version)
    session.flush()
    for row in records:
        session.add(Record(version_id=version.id, external_id=row["external_id"], text=row["text"],
                           text_hash=hashlib.sha256(row["text"].encode()).hexdigest(), position=row["position"], metadata_json=row["metadata"]))
    return version
