"""Project-level controls for text sent to external annotation providers."""
from __future__ import annotations

import hashlib
import re
import time
from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from political_annotator.db import (
    Attempt,
    Dataset,
    DatasetVersion,
    Item,
    Job,
    Project,
    Record,
    RetrievalQuery,
    Study,
    digest,
)

DEFAULT_PROVIDER_POLICY = {
    "allow_external_provider": True,
    "redaction_terms": [],
}

DEFAULT_EXPORT_PRIVACY = {
    "include_source_text": True,
    "include_metadata": True,
    "include_identifiers": True,
    "include_free_text_values": True,
    "include_prompt_content": True,
    "include_provider_provenance": True,
}


def normalize_export_privacy(value: Any = None) -> dict[str, bool]:
    """Validate frozen export privacy choices; legacy exports retain full inclusion."""
    if value is None:
        return dict(DEFAULT_EXPORT_PRIVACY)
    if not isinstance(value, dict) or set(value) != set(DEFAULT_EXPORT_PRIVACY):
        raise ValueError("Export privacy choices are incomplete or invalid")
    if any(type(value[key]) is not bool for key in DEFAULT_EXPORT_PRIVACY):
        raise ValueError("Export privacy choices must be enabled or disabled")
    return dict(value)


def normalize_provider_policy(value: Any) -> dict[str, Any]:
    """Validate the small, literal-redaction policy stored with a project."""
    if value in (None, {}):
        value = DEFAULT_PROVIDER_POLICY
    if not isinstance(value, dict) or set(value) != set(DEFAULT_PROVIDER_POLICY):
        raise ValueError("Provider policy must include external-provider permission and redaction terms")
    allowed = value["allow_external_provider"]
    terms = value["redaction_terms"]
    if type(allowed) is not bool:
        raise ValueError("External-provider permission must be on or off")
    if (not isinstance(terms, list) or len(terms) > 50
            or any(not isinstance(term, str) or not term.strip() or len(term) > 200 for term in terms)):
        raise ValueError("Supply at most 50 nonempty literal redaction terms, each at most 200 characters")
    normalized_terms = [term.strip() for term in terms]
    if len({term.casefold() for term in normalized_terms}) != len(normalized_terms):
        raise ValueError("Redaction terms must be unique")
    return {"allow_external_provider": allowed, "redaction_terms": normalized_terms}


def redact_provider_request(request: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    """Apply case-insensitive literal redactions to rendered provider messages."""
    result = dict(request)
    terms = sorted(policy["redaction_terms"], key=len, reverse=True)
    for key in ("system", "user"):
        message = result.get(key)
        if isinstance(message, str):
            for term in terms:
                message = re.sub(re.escape(term), "[REDACTED]", message, flags=re.IGNORECASE)
            result[key] = message
    return result


def redact_stored_value(value: Any, terms: list[str], key: str = "") -> tuple[Any, int]:
    """Replace configured literals recursively in stored text and JSON values."""
    normalized_key = key.casefold()
    if (normalized_key in {"id", "record_ids", "status", "kind", "number", "revision"}
            or normalized_key.endswith(("_id", "_ids", "_sha256", "_hash"))):
        return value, 0
    if isinstance(value, str):
        changed = value
        count = 0
        for term in sorted(terms, key=len, reverse=True):
            changed, replacements = re.subn(re.escape(term), "[REDACTED]", changed,
                                            flags=re.IGNORECASE)
            count += replacements
        return changed, count
    if isinstance(value, list):
        result, count = [], 0
        for item in value:
            redacted, replacements = redact_stored_value(item, terms, key)
            result.append(redacted)
            count += replacements
        return result, count
    if isinstance(value, dict):
        result, count = {}, 0
        for key, item in value.items():
            redacted, replacements = redact_stored_value(item, terms, str(key))
            result[key] = redacted
            count += replacements
        return result, count
    return value, 0


def redact_project_stored_data(session: Session, project: Project,
                               terms: list[str]) -> dict[str, int]:
    """Redact configured literals from project metadata, prompts, responses and retrieval events.

    This is intentionally manager-triggered and irreversible. Active work is refused so
    a worker cannot write an unredacted response after the scrub. Export files are removed
    because they may contain copies of the pre-redaction values.
    """
    if not terms:
        raise ValueError("Add at least one literal term before redacting stored data")
    from political_annotator.exports import export_artifact_folder, remove_export_artifact_folder

    project_id = project.id
    jobs = list(session.scalars(select(Job).where(Job.project_id == project_id).with_for_update()))
    job_ids = [job.id for job in jobs]
    if any(job.status in {"queued", "running"} for job in jobs):
        raise ValueError("Pause or finish queued/running jobs before redacting stored data")
    if job_ids and session.scalar(select(Item.id).where(
        Item.job_id.in_(job_ids), Item.status == "inflight",
    ).limit(1)):
        raise ValueError("Wait for in-flight work before redacting stored data")
    for job_id in job_ids:
        export_artifact_folder(job_id)

    counts: dict[str, int] = {}

    def scrub(label: str, rows: list[Any], attribute: str) -> None:
        touched = 0
        replacements = 0
        for row in rows:
            redacted, number = redact_stored_value(getattr(row, attribute), terms)
            if number:
                setattr(row, attribute, redacted)
                touched += 1
                replacements += number
        counts[label] = touched
        counts[f"{label}_replacements"] = replacements

    datasets = select(Dataset.id).where(Dataset.project_id == project_id)
    versions = select(DatasetVersion.id).where(DatasetVersion.dataset_id.in_(datasets))
    scrub("project_draft", [project], "draft")
    scrub("record_metadata", list(session.scalars(select(Record).where(
        Record.version_id.in_(versions)))), "metadata_json")
    scrub("study_prompts", list(session.scalars(select(Study).where(
        Study.project_id == project_id))), "config")
    scrub("job_configs", jobs, "config")
    scrub("job_results", jobs, "result")
    items = list(session.scalars(select(Item).where(Item.job_id.in_(job_ids)))) if job_ids else []
    scrub("item_results", items, "result")
    item_ids = [item.id for item in items]
    attempts = list(session.scalars(select(Attempt).where(
        Attempt.item_id.in_(item_ids)))) if item_ids else []
    scrub("provider_requests", attempts, "request")
    scrub("provider_responses", attempts, "response")
    events = list(session.scalars(select(RetrievalQuery).where(
        RetrievalQuery.project_id == project_id)))
    event_touched = 0
    event_replacements = 0
    for event in events:
        changed = False
        for attribute in ("query", "parameters", "selected_items", "ranking", "rendered_context"):
            redacted, number = redact_stored_value(getattr(event, attribute), terms)
            if number:
                setattr(event, attribute, redacted)
                event_replacements += number
                changed = True
        if changed:
            event.rendered_context_sha256 = hashlib.sha256(
                event.rendered_context.encode("utf-8")).hexdigest()
            event_values = {
                "project_id": event.project_id,
                "source_version_id": event.source_version_id,
                "source_version_sha256": event.source_version_sha256,
                "actor_id": event.actor_id,
                "target_record_id": event.target_record_id,
                "target_text_sha256": event.target_text_sha256,
                "query": event.query,
                "method": event.method,
                "parameters": event.parameters,
                "selected_items": event.selected_items,
                "ranking": event.ranking,
                "rendered_context": event.rendered_context,
                "rendered_context_sha256": event.rendered_context_sha256,
            }
            event.sha256 = digest(event_values)
            event_touched += 1
    counts["retrieval_events"] = event_touched
    counts["retrieval_events_replacements"] = event_replacements

    # Keep run-item copies of retrieval provenance synchronized with the rewritten event hashes.
    event_by_id = {event.id: event for event in events}
    for row in [*items, *attempts, *jobs]:
        attributes = (("result",) if isinstance(row, Item) else
                      ("response",) if isinstance(row, Attempt) else ("config", "result"))
        for attribute in attributes:
            value = deepcopy(getattr(row, attribute))
            if not isinstance(value, dict):
                continue
            changed = False
            for key in ("retrieval_provenance",):
                provenance = value.get(key)
                if not isinstance(provenance, dict):
                    continue
                event = event_by_id.get(provenance.get("query_id"))
                if event:
                    provenance.update({
                        "query_sha256": event.sha256,
                        "source_version_sha256": event.source_version_sha256,
                        "selected_items": event.selected_items,
                        "rendered_context": event.rendered_context,
                        "rendered_context_sha256": event.rendered_context_sha256,
                    })
                    changed = True
            if changed:
                setattr(row, attribute, value)

    invalidated_jobs = 0
    for job in jobs:
        if job.status in {"preview", "paused", "needs_attention"}:
            job.status = "redacted"
            invalidated_jobs += 1
    counts["jobs_invalidated"] = invalidated_jobs
    for job_id in job_ids:
        remove_export_artifact_folder(job_id)
    counts["artifact_directories_removed"] = len(job_ids)
    counts["redacted_at"] = int(time.time())
    return counts
