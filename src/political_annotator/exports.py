"""Snapshot exports, streamed to disk by the background worker."""
from __future__ import annotations

import csv
import hashlib
import shutil
import time
import zipfile
from copy import deepcopy
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from political_annotator.db import (
    Annotation,
    Assignment,
    Audit,
    Evaluation,
    Item,
    Job,
    Project,
    Record,
    Study,
    artifact_root,
    canonical,
    digest,
)
from political_annotator.methods_report import build_export_methods_report
from political_annotator.privacy import normalize_export_privacy, normalize_provider_policy


def plan_export(session: Session, project_id: str, study: Study, source: str,
                user_id: str | None, prediction_job: Job | None,
                privacy_options: dict[str, bool] | None = None) -> Job:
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
    privacy = normalize_export_privacy(privacy_options)
    config = {"study": study.config, "study_id": study.id, "study_sha256": study.sha256, "source": source,
              "entries": entries, "evaluations": evaluations,
              "run": prediction_job.config if prediction_job else None,
              "run_job_id": prediction_job.id if prediction_job else None,
              "privacy_options": privacy}
    job = Job(project_id=project_id, kind="export", status="queued", config=config)
    session.add(job)
    session.flush()
    session.add(Item(job_id=job.id, record_id=None))
    return job


def safe_cell(value: Any) -> str:
    text = value if isinstance(value, str) else canonical(value)
    # Spreadsheet formula protection affects CSV only; JSONL retains exact original data.
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def strip_prompt_content(config: dict[str, Any]) -> dict[str, Any]:
    """Keep schema structure while removing user-authored prompt/codebook prose."""
    result = deepcopy(config)
    for key in ("name", "question", "instructions", "decision_rules", "system_prompt",
                "user_prompt", "prompt_sections", "examples", "example_ids"):
        result.pop(key, None)
    for field in result.get("fields", []):
        if not isinstance(field, dict):
            continue
        for key in ("label", "help", "definition", "include", "exclude", "examples"):
            field.pop(key, None)
        for choice in field.get("choices", []):
            if isinstance(choice, dict):
                for key in ("label", "definition", "include", "exclude", "examples"):
                    choice.pop(key, None)
    return result


def strip_export_identifiers(value: Any) -> Any:
    """Remove source and database identifiers from nested exported provenance."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            normalized = str(key).casefold()
            if normalized in {
                "id", "record_id", "record_ids", "external_id", "external_ids", "text_hash",
                "text_sha256", "record_set_sha256", "record_hashes", "selection_sha256",
                "target_selection_record_ids", "target_selection_text_hashes",
                "reference_versions", "comparison_versions", "reference_record_ids",
                "request_sha256_by_record",
            } or normalized.endswith(("_id", "_ids")):
                continue
            result[key] = strip_export_identifiers(item)
        return result
    if isinstance(value, list):
        return [strip_export_identifiers(item) for item in value]
    return value


def write_export(session: Session, job: Job) -> dict[str, Any]:
    folder = artifact_root() / job.id
    folder.mkdir(parents=True, exist_ok=True)
    privacy = normalize_export_privacy(job.config.get("privacy_options"))
    fields = job.config["study"]["fields"]
    columns = []
    if privacy["include_identifiers"]:
        columns.extend(["record_id", "external_id", "text_sha256"])
    if privacy["include_source_text"]:
        columns.append("text")
    if privacy["include_metadata"]:
        columns.append("metadata")
    columns.extend(["label_source"])
    if privacy["include_identifiers"]:
        columns.append("label_version")
    columns.append("study_sha256")
    columns += [f"value.{field['key']}" for field in fields]
    columns += [f"label.{field['key']}" for field in fields]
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
            values = dict(values)
            if not privacy["include_free_text_values"]:
                for field in fields:
                    if field.get("type") in {"short_text", "long_text", "evidence"}:
                        values[field["key"]] = None
            row = {"label_source": job.config["source"], "study_sha256": job.config["study_sha256"]}
            if privacy["include_identifiers"]:
                row.update({"record_id": record.id, "external_id": record.external_id,
                            "text_sha256": record.text_hash, "label_version": version})
            if privacy["include_source_text"]:
                row["text"] = record.text
            if privacy["include_metadata"]:
                row["metadata"] = record.metadata_json
            jsonl_record = {**row, "values": values}
            if privacy["include_identifiers"]:
                jsonl_record["provenance"] = entry
            jsonl.write(canonical(jsonl_record) + "\n")
            for field in fields:
                key = field["key"]
                labels = {c["code"]: c["label"] for c in field.get("choices", [])}
                value = values.get(key)
                row["value." + key] = value
                row["label." + key] = [labels.get(v, v) for v in value] if isinstance(value, list) and field["type"] == "multiple_choice" else labels.get(value, value) if isinstance(value, str) else value
            writer.writerow({k: safe_cell(v) for k, v in row.items()})
    methods_report = build_export_methods_report(session, job.project_id, job, privacy)
    (folder / "methods-report.md").write_text(methods_report, encoding="utf-8")
    study_snapshot = deepcopy(job.config["study"])
    study_snapshot.pop("examples", None)
    if not privacy["include_prompt_content"]:
        study_snapshot = strip_prompt_content(study_snapshot)
    run_snapshot = deepcopy(job.config["run"])
    if run_snapshot:
        run_snapshot.get("study", {}).pop("examples", None)
        # A preview may contain rendered target or example passages. Method settings
        # and request hashes remain in the snapshot; raw rendered content stays out.
        run_snapshot.pop("preview", None)
        retrieval = run_snapshot.get("retrieval_provenance")
        if retrieval:
            retrieval.pop("selected_items", None)
            retrieval.pop("rendered_context", None)
        provider_policy = run_snapshot.pop("provider_policy", None)
        provider_policy_sha256 = run_snapshot.pop("provider_policy_sha256", None)
        if provider_policy is not None:
            provider_policy = normalize_provider_policy(provider_policy)
            run_snapshot["provider_policy_summary"] = {
                "allow_external_provider": provider_policy["allow_external_provider"],
                "redaction_term_count": len(provider_policy["redaction_terms"]),
                "sha256": provider_policy_sha256 or digest(provider_policy),
            }
        if not privacy["include_prompt_content"]:
            run_snapshot["study"] = strip_prompt_content(run_snapshot.get("study", {}))
            run_snapshot.pop("prompt_version", None)
            run_snapshot.pop("prompt_sha256", None)
            run_snapshot.pop("request_sha256_by_record", None)
        if not privacy["include_provider_provenance"]:
            for key in ("provider", "provider_policy_summary", "provider_policy_sha256",
                        "source_run_id", "alternative_model_of"):
                run_snapshot.pop(key, None)
    evaluations_snapshot = deepcopy(job.config["evaluations"])
    if not privacy["include_identifiers"]:
        if run_snapshot:
            run_snapshot = strip_export_identifiers(run_snapshot)
        study_snapshot.pop("example_ids", None)
        evaluations_snapshot = strip_export_identifiers(evaluations_snapshot)
    package = {"study": study_snapshot, "source": job.config["source"],
               "entries": job.config["entries"] if privacy["include_identifiers"] else [],
               "entry_count": len(job.config["entries"]),
               "evaluations": evaluations_snapshot, "run": run_snapshot,
               "run_job_id": (job.config.get("run_job_id")
                              if privacy["include_provider_provenance"] and privacy["include_identifiers"]
                              else None),
               "privacy_options": privacy,
               "methods_report_sha256": file_hash(folder / "methods-report.md")}
    (folder / "study.json").write_text(canonical(package["study"]), encoding="utf-8")
    (folder / "provenance.json").write_text(canonical(package), encoding="utf-8")
    checksums = {name: file_hash(folder / name) for name in ("annotations.jsonl", "annotations.csv", "study.json", "provenance.json", "methods-report.md")}
    manifest = {"format_version": 3, "count": len(job.config["entries"]), "study_sha256": job.config["study_sha256"],
                "source": job.config["source"], "privacy_options": privacy,
                "snapshot_sha256": digest(package), "sha256": checksums,
                "csv_note": "CSV formula-like strings are prefixed with an apostrophe. Included JSONL text and values are exact."}
    (folder / "manifest.json").write_text(canonical(manifest), encoding="utf-8")
    with zipfile.ZipFile(folder / "research-package.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in [*checksums, "manifest.json"]:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            with (folder / name).open("rb") as source, archive.open(info, "w") as target:
                while block := source.read(1024 * 1024):
                    target.write(block)
    return {"manifest": manifest, "files": ["annotations.csv", "annotations.jsonl", "methods-report.md", "research-package.zip"]}


def file_hash(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def export_artifact_folder(job_id: str) -> Path:
    """Resolve one export directory and refuse symlink/path traversal escapes."""
    root = artifact_root().resolve()
    folder = root / job_id
    if folder.name != job_id or folder.is_symlink() or folder.resolve().parent != root:
        raise ValueError("Export artifact path is invalid")
    return folder


def remove_export_artifact_folder(job_id: str) -> bool:
    folder = export_artifact_folder(job_id)
    if folder.exists():
        shutil.rmtree(folder)
        if folder.exists():
            raise OSError("Export artifacts could not be fully deleted")
        return True
    return False


def export_artifacts_expired(project: Project, job: Job, now: float | None = None) -> bool:
    if project.artifact_retention_days is None or job.result.get("artifacts_deleted_at"):
        return False
    completed_at = job.result.get("export_completed_at")
    if not isinstance(completed_at, (int, float)):
        return False
    now = time.time() if now is None else now
    return now >= completed_at + project.artifact_retention_days * 86400


def expire_export_artifacts(factory, now: float | None = None) -> int:
    """Delete completed exports past their project's configured retention window."""
    now = time.time() if now is None else now
    deleted = 0
    with factory.begin() as session:
        projects = list(session.scalars(select(Project).where(Project.artifact_retention_days.is_not(None))))
        for project in projects:
            jobs = list(session.scalars(select(Job).where(
                Job.project_id == project.id, Job.kind == "export", Job.status == "completed",
            )))
            for job in jobs:
                if not export_artifacts_expired(project, job, now):
                    continue
                remove_export_artifact_folder(job.id)
                job.result = {**job.result, "artifacts_deleted_at": now}
                session.add(Audit(
                    project_id=project.id, actor_id=None, action="export_artifacts_expired",
                    detail={"job_id": job.id, "retention_days": project.artifact_retention_days},
                ))
                deleted += 1
    return deleted
