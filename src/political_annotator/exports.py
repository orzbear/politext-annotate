"""Snapshot exports, streamed to disk by the background worker."""
from __future__ import annotations

import csv
import hashlib
import zipfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from political_annotator.db import (
    Annotation,
    Assignment,
    Evaluation,
    Item,
    Job,
    Record,
    Study,
    artifact_root,
    canonical,
    digest,
)


def plan_export(session: Session, project_id: str, study: Study, source: str,
                user_id: str | None, prediction_job: Job | None) -> Job:
    if study.project_id != project_id or source not in {"human", "ai", "reviewed_ai"}:
        raise ValueError("Choose a study and explicit label source")
    entries = []
    if source == "ai":
        if not prediction_job or prediction_job.project_id != project_id or prediction_job.config.get("study_id") != study.id:
            raise ValueError("Choose an AI run for this study")
        for item in session.scalars(select(Item).where(Item.job_id == prediction_job.id).order_by(Item.record_id)):
            if item.status == "success":
                entries.append({"record_id": item.record_id, "item_id": item.id})
    else:
        if not user_id:
            raise ValueError("Choose the annotator whose submitted labels should be exported")
        for assignment in session.scalars(select(Assignment).where(Assignment.project_id == project_id, Assignment.study_id == study.id,
                    Assignment.user_id == user_id, Assignment.status == "submitted").order_by(Assignment.record_id)):
            if bool(assignment.prediction_id) != (source == "reviewed_ai"):
                continue
            if source == "reviewed_ai":
                prediction = session.get(Item, assignment.prediction_id)
                if not prediction_job or not prediction or prediction.job_id != prediction_job.id:
                    continue
            annotation = session.scalar(select(Annotation).where(Annotation.assignment_id == assignment.id, Annotation.revision == assignment.revision))
            assert annotation
            entries.append({"record_id": assignment.record_id, "annotation_id": annotation.id,
                            "prediction_id": assignment.prediction_id or None})
    if not entries:
        raise ValueError("No submitted labels match this exact source")
    evaluations = [{"id": e.id, "manifest": e.manifest, "report": e.report} for e in session.scalars(select(Evaluation).where(Evaluation.project_id == project_id)) if e.manifest["study_id"] == study.id]
    config = {"study": study.config, "study_id": study.id, "study_sha256": study.sha256, "source": source,
              "entries": entries, "evaluations": evaluations,
              "run": prediction_job.config if prediction_job else None}
    job = Job(project_id=project_id, kind="export", status="queued", config=config)
    session.add(job)
    session.flush()
    session.add(Item(job_id=job.id, record_id=None))
    return job


def safe_cell(value: Any) -> str:
    text = value if isinstance(value, str) else canonical(value)
    # Spreadsheet formula protection affects CSV only; JSONL retains exact original data.
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def write_export(session: Session, job: Job) -> dict[str, Any]:
    folder = artifact_root() / job.id
    folder.mkdir(parents=True, exist_ok=True)
    fields = job.config["study"]["fields"]
    columns = ["record_id", "external_id", "text", "text_sha256", "metadata", "label_source", "label_version", "study_sha256"] + [f"value.{f['key']}" for f in fields] + [f"label.{f['key']}" for f in fields]
    with (folder / "annotations.jsonl").open("w", encoding="utf-8", newline="\n") as jsonl, (folder / "annotations.csv").open("w", encoding="utf-8-sig", newline="") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=columns)
        writer.writeheader()
        for entry in job.config["entries"]:
            record = session.get(Record, entry["record_id"])
            assert record
            if "annotation_id" in entry:
                annotation = session.get(Annotation, entry["annotation_id"])
                assert annotation
                values = annotation.values
                version = annotation.id
            else:
                item = session.get(Item, entry["item_id"])
                assert item and item.status == "success"
                values, version = item.result["values"], item.id
            row = {"record_id": record.id, "external_id": record.external_id, "text": record.text,
                   "text_sha256": record.text_hash, "metadata": record.metadata_json,
                   "label_source": job.config["source"], "label_version": version, "study_sha256": job.config["study_sha256"]}
            jsonl.write(canonical({**row, "values": values, "provenance": entry}) + "\n")
            for field in fields:
                key = field["key"]
                labels = {c["code"]: c["label"] for c in field.get("choices", [])}
                value = values.get(key)
                row["value." + key] = value
                row["label." + key] = [labels.get(v, v) for v in value] if isinstance(value, list) and field["type"] == "multiple_choice" else labels.get(value, value) if isinstance(value, str) else value
            writer.writerow({k: safe_cell(v) for k, v in row.items()})
    # Exclude user identities while retaining immutable annotation/version references.
    package = {"study": job.config["study"], "source": job.config["source"], "entries": job.config["entries"],
               "evaluations": job.config["evaluations"], "run": job.config["run"]}
    (folder / "study.json").write_text(canonical(package["study"]), encoding="utf-8")
    (folder / "provenance.json").write_text(canonical(package), encoding="utf-8")
    checksums = {name: file_hash(folder / name) for name in ("annotations.jsonl", "annotations.csv", "study.json", "provenance.json")}
    manifest = {"format_version": 1, "count": len(job.config["entries"]), "study_sha256": job.config["study_sha256"],
                "source": job.config["source"], "snapshot_sha256": digest(package), "sha256": checksums,
                "csv_note": "CSV formula-like strings are prefixed with an apostrophe. JSONL preserves exact text."}
    (folder / "manifest.json").write_text(canonical(manifest), encoding="utf-8")
    with zipfile.ZipFile(folder / "research-package.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in [*checksums, "manifest.json"]:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            with (folder / name).open("rb") as source, archive.open(info, "w") as target:
                while block := source.read(1024 * 1024):
                    target.write(block)
    return {"manifest": manifest, "files": ["annotations.csv", "annotations.jsonl", "research-package.zip"]}


def file_hash(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()
