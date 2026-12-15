"""Human-readable reports assembled from immutable research snapshots."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from political_annotator.db import (
    Dataset,
    DatasetVersion,
    Evaluation,
    Job,
    Selection,
    Study,
    digest,
)

_PROMPT_CONFIG_KEYS = {"system_prompt", "user_prompt", "prompt_sections", "metadata_keys", "example_ids", "examples"}


def _code(value: Any) -> str:
    text = str(value)
    fence = "`" * max(1, max((len(part) for part in text.split("`")), default=0) + 1)
    return f"{fence}{text}{fence}"


def _block(value: Any) -> str:
    text = str(value or "")
    fence = "`" * max(3, max((len(part) for part in text.split("`")), default=0) + 1)
    return f"{fence}\n{text.rstrip()}\n{fence}"


def _json(value: Any) -> str:
    return _block(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def build_methods_report(session: Session, project_id: str, evaluation_id: str) -> str:
    """Build a standalone Markdown methods report using only frozen project records."""
    evaluation = session.get(Evaluation, evaluation_id)
    if not evaluation or evaluation.project_id != project_id:
        raise ValueError("Choose an evaluation report from this project")
    manifest = evaluation.manifest
    study = session.get(Study, manifest.get("study_id"))
    selection = session.get(Selection, manifest.get("selection_id"))
    if (not study or study.project_id != project_id or study.sha256 != manifest.get("study_sha256")
            or not selection or selection.project_id != project_id
            or selection.record_ids != manifest.get("record_ids")
            or bool(manifest.get("heldout")) != (selection.purpose == "heldout")):
        raise ValueError("The evaluation's frozen codebook or sample is unavailable")
    version = session.get(DatasetVersion, selection.version_id)
    dataset = session.get(Dataset, version.dataset_id) if version else None
    if not version or not dataset or dataset.project_id != project_id:
        raise ValueError("The evaluation's frozen corpus version is unavailable")

    run = None
    run_selection = None
    run_record_ids: list[str] = []
    if manifest.get("job_id"):
        run = session.get(Job, manifest["job_id"])
        run_study = run.config.get("study") if run else None
        run_codebook = ({key: value for key, value in run_study.items() if key not in _PROMPT_CONFIG_KEYS}
                        if isinstance(run_study, dict) else None)
        published_codebook = {key: value for key, value in study.config.items()
                              if key not in _PROMPT_CONFIG_KEYS}
        if (not run or run.project_id != project_id or run.kind != "annotation"
                or run.config.get("study_id") != study.id
                or run.config.get("study_sha256") != study.sha256
                or run_codebook != published_codebook):
            raise ValueError("The evaluation's frozen annotation run is unavailable")
        run_selection = session.get(Selection, run.config.get("selection_id"))
        if not run_selection or run_selection.project_id != project_id:
            raise ValueError("The annotation run's frozen sample is unavailable")
        run_record_ids = run.config.get("record_ids", [])
        if (not isinstance(run_record_ids, list) or len(run_record_ids) != len(set(run_record_ids))
                or not set(run_record_ids).issubset(set(run_selection.record_ids))):
            raise ValueError("The annotation run's frozen record scope is invalid")

    record_ids = list(manifest["record_ids"])
    overlap_count = len(set(record_ids) & set(run_record_ids)) if run else 0
    created = datetime.fromtimestamp(evaluation.created, timezone.utc).isoformat(timespec="seconds")
    config = run.config["study"] if run else study.config
    lines = [
        "# Methods report",
        "",
        f"Generated from frozen evaluation `{evaluation.id}` at {created} UTC.",
        "",
        "> This report uses the evaluation's pinned codebook, selection, run, and metrics. It excludes source text, record IDs, individual annotation values, and retrieved examples. It includes user-authored codebook and prompt text; review that text for quotations or sensitive content before sharing.",
        "",
        "## Corpus and sample",
        "",
        f"- Corpus: {_code(dataset.name)}",
        f"- Dataset version: {_code(version.id)} (version {version.number}; {version.manifest.get('count', 'unknown')} source records)",
        "- Annotation unit: one imported record from the frozen selection",
        f"- Selection: `{selection.id}` ({selection.purpose}); {len(record_ids)} records",
        f"- Selection seed: {selection.seed}",
        "- Selection ordering: records are ordered deterministically by SHA-256 of the seed and external record identifier.",
        f"- Frozen ordered-sample SHA-256: `{digest(record_ids)}`",
        "",
        "## Annotation protocol",
        "",
        f"- Codebook: {_code(config.get('name', study.config.get('name', 'Unnamed study')))}",
        f"- Frozen study: `{study.id}`",
        f"- Codebook SHA-256: `{study.sha256}`",
        "- Research question:",
        "",
        _block(config.get("question", "")),
        "",
        "- Instructions:",
        "",
        _block(config.get("instructions", "")),
        "",
        "- Decision rules:",
        "",
        _block(config.get("decision_rules", "")),
        "",
        "### Codebook fields",
        "",
    ]
    for field in config.get("fields", []):
        lines.extend([
            f"#### {field.get('label', field.get('key', 'Field'))} ({_code(field.get('key', ''))})",
            "",
            f"- Type: {_code(field.get('type', 'unspecified'))}",
            f"- Measurement level: {_code(field.get('measurement_level', 'unspecified'))}",
            f"- Required: {'yes' if field.get('required') else 'no'}",
        ])
        for label in ("help", "definition", "include", "exclude"):
            value = field.get(label)
            if value:
                lines.append(f"- {label.title()}: {_code(value)}")
        for choice in field.get("choices", []):
            lines.append(f"- Choice {_code(choice.get('code', ''))}: {_code(choice.get('label', ''))}")
            for guidance in ("definition", "include", "exclude"):
                if choice.get(guidance):
                    lines.append(f"  - {guidance.title()}: {_code(choice[guidance])}")
        lines.append("")

    lines.extend(["## Run and prompt", ""])
    if run:
        provider = run.config.get("provider", {})
        run_overlap = overlap_count
        lines.extend([
            f"- Run: `{run.id}`",
            f"- Run selection: `{run_selection.id}` ({run_selection.purpose}); {len(run_record_ids)} target records",
            f"- Run targets overlapping evaluation sample: {run_overlap} of {len(record_ids)} evaluation records",
            f"- Provider/model: {_code(provider.get('provider', 'unknown'))} / {_code(provider.get('model', 'unknown'))}",
            f"- Generation settings: {_code(json.dumps(provider.get('generation', {}), sort_keys=True))}",
            f"- Prompt version: `{run.config.get('prompt_version', 'not recorded')}`",
            f"- Prompt SHA-256: `{run.config.get('prompt_sha256', 'not recorded')}`",
            "",
            "### Frozen system prompt template",
            "",
            _block(config.get("system_prompt", "")),
            "",
            "### Frozen user prompt template",
            "",
            _block(config.get("user_prompt", "")),
            "",
        ])
        if config.get("prompt_sections"):
            lines.extend(["### Ordered prompt sections", "", _json(config["prompt_sections"]), ""])
        lines.append("Target-specific rendered requests and provider attempts remain available from the run's per-record inspection page.")
    elif manifest.get("kind") == "team_agreement":
        pinned_pairs = manifest.get("pair_annotation_versions", {})
        pinned_revision_count = sum(len(records) * 2 for records in pinned_pairs.values())
        lines.extend([
            f"- No AI run was part of this report; {evaluation.report.get('annotator_count', 0)} human annotators contributed.",
            f"- Pairwise comparisons: {evaluation.report.get('pair_count', 0)}",
            f"- Pair-record comparisons: {evaluation.report.get('pairwise_compared_record_count', 0)}",
            f"- Pinned submitted annotation revisions: {pinned_revision_count}",
            "- Agreement scores are pairwise; field means give equal weight to pairs with a defined score.",
        ])
    else:
        lines.extend([
            "- No AI run was part of this report; this is a two-annotator agreement evaluation.",
            f"- Pinned first-annotator revisions: {len(manifest.get('reference_versions', {}))}",
            f"- Pinned second-annotator revisions: {len(manifest.get('comparison_versions', {}))}",
        ])
    lines.extend([
        "",
        "## Evaluation",
        "",
        f"- Evaluation kind: {_code(manifest.get('kind', 'unspecified'))}",
        f"- Evaluation report: `{evaluation.id}`",
        f"- Held-out sample: {'yes' if manifest.get('heldout') else 'no'}",
        f"- First evaluation of this held-out sample: {'yes' if evaluation.report.get('heldout_first_evaluation') else 'no'}",
        f"- Held-out sample reused: {'yes' if evaluation.report.get('heldout_reused') else 'no'}",
        f"- Requested records: {evaluation.report.get('requested_count', len(record_ids))}",
        f"- Reference records: {evaluation.report.get('reference_count', 0)}",
        f"- Valid reference/prediction pairs: {evaluation.report.get('valid_prediction_count', 0)}",
        f"- Missing references: {evaluation.report.get('missing_reference_count', 0)}",
        f"- Missing model outputs: {evaluation.report.get('missing_output_count', 0)}",
        f"- Invalid model outputs: {evaluation.report.get('invalid_output_count', 0)}",
        f"- Abstained outputs: {evaluation.report.get('abstained_count', 0)}",
        f"- Refused outputs: {evaluation.report.get('refused_count', 0)}",
        f"- Failed outputs: {evaluation.report.get('failed_count', 0)}",
        "",
        "### Aggregate field metrics",
        "",
        _json(evaluation.report.get("fields", {})),
        "",
        "## Frozen provenance identifiers",
        "",
        f"- Evaluation: `{evaluation.id}`",
        f"- Study: `{study.id}` ({study.sha256})",
        f"- Selection: `{selection.id}`",
        f"- Run: `{run.id if run else 'not applicable'}`",
        "",
        "This report is a summary, not a replacement for the frozen study, run, selection, evaluation, or the full research export.",
        "",
    ])
    return "\n".join(lines)
