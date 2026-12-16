"""Human-readable reports assembled from immutable research snapshots."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from political_annotator.db import (
    Annotation,
    Assignment,
    Dataset,
    DatasetVersion,
    Evaluation,
    Item,
    Job,
    Record,
    RetrievalQuery,
    RetrievalSource,
    RetrievalSourceVersion,
    Selection,
    Study,
    digest,
)
from political_annotator.privacy import normalize_export_privacy, normalize_provider_policy
from political_annotator.retrieval import verify_retrieval_prediction, verify_retrieval_query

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


def build_export_methods_report(session: Session, project_id: str, export_job: Job,
                                privacy_options: dict[str, bool] | None = None) -> str:
    """Build a procedure report from a frozen export snapshot without source rows or labels."""
    if export_job.project_id != project_id or export_job.kind != "export":
        raise ValueError("Choose an export job from this project")
    snapshot = export_job.config
    privacy = normalize_export_privacy(
        privacy_options if privacy_options is not None else snapshot.get("privacy_options")
    )
    study_config = snapshot.get("study")
    study = session.get(Study, snapshot.get("study_id"))
    source = snapshot.get("source")
    entries = snapshot.get("entries")
    if (not study or study.project_id != project_id or study.sha256 != snapshot.get("study_sha256")
            or digest(study_config) != study.sha256 or study.config != study_config
            or source not in {"human", "ai", "reviewed_ai"}
            or not isinstance(entries, list) or not entries):
        raise ValueError("The export's frozen codebook or label snapshot is unavailable")
    record_ids = [entry.get("record_id") for entry in entries if isinstance(entry, dict)]
    if (len(record_ids) != len(entries) or any(not isinstance(record_id, str) for record_id in record_ids)
            or len(record_ids) != len(set(record_ids))):
        raise ValueError("The export's frozen label entries are invalid")

    records = list(session.scalars(
        select(Record)
        .join(DatasetVersion, DatasetVersion.id == Record.version_id)
        .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .where(Record.id.in_(record_ids), Dataset.project_id == project_id)
    ))
    record_by_id = {record.id: record for record in records}
    if set(record_by_id) != set(record_ids):
        raise ValueError("The export references records outside its project")

    run_config = snapshot.get("run")
    run_job_id = snapshot.get("run_job_id")
    run_job = session.get(Job, run_job_id) if run_job_id else None
    run_selection = None
    run_record_ids: list[str] = []
    if run_config is not None:
        if not isinstance(run_config, dict):
            raise ValueError("The export's frozen model run is invalid")
        config_to_verify = dict(run_config)
        config_sha256 = config_to_verify.pop("sha256", None)
        if (not config_sha256 or digest(config_to_verify) != config_sha256
                or run_config.get("study_id") != study.id
                or run_config.get("study_sha256") != study.sha256):
            raise ValueError("The export's frozen model run failed its integrity check")
        if run_job_id and (not run_job or run_job.project_id != project_id
                           or run_job.kind != "annotation" or run_job.config != run_config):
            raise ValueError("The export's source annotation run is unavailable")
        run_record_ids = run_config.get("record_ids", [])
        run_selection = session.get(Selection, run_config.get("selection_id"))
        if (not isinstance(run_record_ids, list) or not run_record_ids
                or len(run_record_ids) != len(set(run_record_ids))
                or not run_selection or run_selection.project_id != project_id
                or not set(run_record_ids).issubset(set(run_selection.record_ids))):
            raise ValueError("The export's source run sample is invalid")
    elif run_job_id:
        raise ValueError("The export's source run configuration is missing")

    for entry in entries:
        record = record_by_id[entry["record_id"]]
        if source == "ai":
            item = session.get(Item, entry.get("item_id"))
            if (not item or item.record_id != record.id or item.status != "success"
                    or not run_job_id or item.job_id != run_job_id):
                raise ValueError("An exported AI label no longer matches its frozen prediction")
        else:
            annotation = session.get(Annotation, entry.get("annotation_id"))
            assignment = session.get(Assignment, annotation.assignment_id) if annotation else None
            if (not annotation or annotation.status != "submitted" or not assignment
                    or assignment.project_id != project_id or assignment.study_id != study.id
                    or assignment.record_id != record.id or assignment.status != "submitted"):
                raise ValueError("An exported human label no longer matches its frozen annotation")
            if source == "human" and assignment.prediction_id:
                raise ValueError("A human-label export contains a reviewed prediction")
            if source == "reviewed_ai":
                prediction = session.get(Item, entry.get("prediction_id"))
                if (not prediction or assignment.prediction_id != prediction.id
                        or prediction.status != "success"
                        or not run_job_id or prediction.job_id != run_job_id):
                    raise ValueError("A reviewed label no longer matches its frozen prediction")

    versions: dict[str, dict[str, Any]] = {}
    for record in records:
        version = session.get(DatasetVersion, record.version_id)
        dataset = session.get(Dataset, version.dataset_id) if version else None
        if not version or not dataset or dataset.project_id != project_id:
            raise ValueError("The export's dataset version is unavailable")
        group = versions.setdefault(version.id, {
            "dataset": dataset, "version": version, "count": 0,
        })
        group["count"] += 1

    source_job_created = run_job.created if run_job else export_job.created
    run_study = run_config.get("study", {}) if run_config else {}
    if run_config:
        run_codebook = {key: value for key, value in run_study.items() if key not in _PROMPT_CONFIG_KEYS}
        published_codebook = {key: value for key, value in study.config.items() if key not in _PROMPT_CONFIG_KEYS}
        if run_codebook != published_codebook:
            raise ValueError("The export's run codebook differs from the frozen published version")

    lines = [
        "# Methods report",
        "",
        f"Generated from frozen research export `{export_job.id}` at {datetime.fromtimestamp(source_job_created, timezone.utc).isoformat(timespec='seconds')} UTC.",
        "",
        "> This report summarizes the frozen procedure and label source. It excludes source passages, record IDs, per-record labels, retrieved example text, and annotator identities. It includes dataset names and user-authored codebook, prompt, and retrieval-query text; review those values for sensitive content or quotations before sharing.",
        "",
        "## Corpus and annotation unit",
        "",
    ]
    for version_id, group in sorted(versions.items(), key=lambda entry: (entry[1]["dataset"].name, entry[1]["version"].number)):
        version, dataset = group["version"], group["dataset"]
        source_manifest = version.manifest.get("source", {})
        lines.append(
            f"- {_code(dataset.name)} · dataset version `{version_id}` v{version.number}: "
            f"{group['count']} exported units of {version.manifest.get('count', 'unknown')}."
        )
        if source_manifest.get("type") == "structural_segmentation":
            segmentation = version.manifest.get("segmentation", {})
            lines.append(
                f"  - Unit: {segmentation.get('unit', 'structural segment')} produced by "
                f"{_code(segmentation.get('algorithm', 'unspecified'))}; parent version "
                f"`{source_manifest.get('dataset_version_id', 'unavailable')}`; segmentation SHA-256 "
                f"`{version.manifest.get('segmentation_sha256', 'unavailable')}`."
            )
        else:
            lines.append("  - Unit: one imported dataset record; the original source's substantive unit is not recorded in this version manifest.")
    lines.extend([
        "",
        "## Sampling and exported label set",
        "",
        f"- Exported records: {len(entries)}; ordered export record-set SHA-256: `{digest(record_ids)}`.",
        "- Export entries are ordered by record ID. Record identifiers and individual labels are in the accompanying annotation files, not repeated in this report.",
    ])
    if run_config and run_selection:
        lines.extend([
            f"- Run selection: `{run_selection.id}` ({run_selection.purpose}); seed {run_selection.seed}; "
            f"{len(run_record_ids)} ordered run targets; selection SHA-256 `{digest(run_selection.record_ids)}`.",
            f"- Export/run target overlap: {len(set(record_ids) & set(run_record_ids))} of {len(entries)} exported records.",
            f"- Run target record-set SHA-256: `{digest(run_record_ids)}`.",
        ])
    else:
        lines.append("- No model-run selection was attached. The final label set is the submitted annotation entries frozen by the export job; assignment rows do not retain their original selection ID, seed, or sampling method, so those cannot be recovered from this export.")

    lines.extend([
        "",
        "## Codebook",
        "",
        f"- Study: `{study.id}` v{study.number}; SHA-256 `{study.sha256}`.",
        f"- Name: {_code(study_config.get('name', 'Unnamed study'))}.",
        "- Research question:",
        "",
        _block(study_config.get("question", "")),
        "",
        "- Coding instructions:",
        "",
        _block(study_config.get("instructions", "")),
        "",
        "- Decision rules:",
        "",
        _block(study_config.get("decision_rules", "")),
        "",
    ])
    for field in study_config.get("fields", []):
        lines.extend([
            f"### {field.get('label', field.get('key', 'Field'))} ({_code(field.get('key', ''))})",
            "",
            f"- Type / measurement: {_code(field.get('type', 'unspecified'))} / {_code(field.get('measurement_level', 'unspecified'))}.",
            f"- Required: {'yes' if field.get('required') else 'no'}.",
        ])
        for guidance in ("help", "definition", "include", "exclude"):
            if field.get(guidance):
                lines.append(f"- {guidance.title()}: {_code(field[guidance])}")
        for choice in field.get("choices", []):
            lines.append(f"- Choice {_code(choice.get('code', ''))}: {_code(choice.get('label', ''))}")
            for guidance in ("definition", "include", "exclude"):
                if choice.get(guidance):
                    lines.append(f"  - {guidance.title()}: {_code(choice[guidance])}")
        lines.append("")

    lines.extend(["## Prompt and model", ""])
    if run_config:
        provider = run_config.get("provider", {})
        provider_policy = normalize_provider_policy(run_config.get("provider_policy", {}))
        lines.extend([
            f"- Annotation run: `{run_job_id or 'run ID not retained in this legacy export'}`.",
            f"- Provider/model: {_code(provider.get('provider', 'unknown'))} / {_code(provider.get('model', 'unknown'))}.",
            f"- Generation settings: {_code(json.dumps(provider.get('generation', {}), sort_keys=True))}.",
            f"- External provider allowed at run preparation: {'yes' if provider_policy['allow_external_provider'] else 'no'}; literal message redactions: {len(provider_policy['redaction_terms'])}; policy SHA-256 `{run_config.get('provider_policy_sha256', digest(provider_policy))}`. Redaction terms are not included in this report.",
            f"- Prompt version: `{run_config.get('prompt_version', 'not recorded')}`; SHA-256 `{run_config.get('prompt_sha256', 'not recorded')}`.",
            f"- Metadata keys sent: {_code(', '.join(run_study.get('metadata_keys', [])) or 'none recorded')}.",
            f"- Fixed prompt example count: {len(run_study.get('examples', []))}; example text and labels are omitted from this report.",
            "",
            "### Frozen system prompt template",
            "",
            _block(run_study.get("system_prompt", "")),
            "",
            "### Frozen user prompt template",
            "",
            _block(run_study.get("user_prompt", "")),
            "",
        ])
        if run_study.get("prompt_sections"):
            lines.extend(["### Ordered prompt sections", "", _json(run_study["prompt_sections"]), ""])
        if run_config.get("alternative_model_of"):
            lines.append(f"- Alternative-model run was prepared from annotation run `{run_config['alternative_model_of']}`.")
    else:
        lines.append("- This export has no attached AI annotation run; labels are human submitted annotations.")

    retrieval = run_config.get("retrieval_provenance") if run_config else None
    lines.extend(["", "## Retrieval", ""])
    if retrieval:
        event = session.get(RetrievalQuery, retrieval.get("query_id"))
        source_version = session.get(RetrievalSourceVersion, retrieval.get("source_version_id"))
        retrieval_source = session.get(RetrievalSource, source_version.source_id) if source_version else None
        if (not event or event.project_id != project_id or not verify_retrieval_query(event)
                or event.sha256 != retrieval.get("query_sha256")
                or not source_version or source_version.sha256 != digest(source_version.manifest)
                or source_version.sha256 != retrieval.get("source_version_sha256")
                or not retrieval_source or retrieval_source.project_id != project_id
                or event.source_version_id != source_version.id
                or event.source_version_sha256 != source_version.sha256
                or retrieval.get("source_version_id") != source_version.id):
            raise ValueError("The export's retrieval provenance failed its integrity check")
        if not run_job_id or not run_selection:
            raise ValueError("The export's retrieval run reference is unavailable")
        try:
            verify_retrieval_prediction(
                session, project_id, retrieval, run_study.get("examples", []),
                selection_id=run_selection.id, record_ids=run_record_ids,
            )
        except (ValueError, TypeError):
            raise ValueError("The export's frozen retrieval prediction failed its integrity check") from None
        params = event.parameters
        target_selection = session.get(Selection, params.get("target_selection_id"))
        manifest = source_version.manifest
        target_records = list(session.scalars(select(Record).where(
            Record.id.in_(target_selection.record_ids if target_selection else [])
        )))
        target_hashes_by_id = {record.id: record.text_hash for record in target_records}
        expected_target_hashes = [target_hashes_by_id.get(record_id) for record_id in target_selection.record_ids] if target_selection else []
        if (not target_selection or target_selection.project_id != project_id
                or target_selection.purpose != "development"
                or params.get("target_selection_record_ids") != target_selection.record_ids
                or params.get("target_selection_text_hashes") != expected_target_hashes
                or params.get("target_selection_sha256") != digest({
                    "selection_id": target_selection.id,
                    "version_id": target_selection.version_id,
                    "purpose": target_selection.purpose,
                    "record_ids": target_selection.record_ids,
                    "text_hashes": expected_target_hashes,
                })
                or manifest.get("study_sha256") != study.sha256
                or len(event.selected_items) != len(retrieval.get("selected_items", []))):
            raise ValueError("The export's retrieval source or target selection is inconsistent")
        lines.extend([
            f"- Retrieval query event: `{event.id}`; SHA-256 `{event.sha256}`.",
            f"- Source: {_code(retrieval_source.name)} v{source_version.number}; version SHA-256 `{source_version.sha256}`.",
            f"- Source dataset version: `{manifest.get('dataset_version_id', 'unavailable')}`; "
            f"source selection `{manifest.get('selection_id', 'unavailable')}`; source sample SHA-256 `{manifest.get('selection_sha256', 'unavailable')}`.",
            f"- Method: {_code(event.method)}; retrieved {len(event.selected_items)} examples.",
            f"- Target development selection: `{target_selection.id}`; target selection SHA-256 `{params.get('target_selection_sha256', 'unavailable')}`.",
            f"- Parameters: {_code(json.dumps({key: params.get(key) for key in ('limit', 'lexical_weight', 'balance_field') if params.get(key) is not None}, sort_keys=True))}.",
            f"- Ordered pins: {len(params.get('pinned_record_ids', []))}; rendered context SHA-256 `{event.rendered_context_sha256}`.",
            "- Exact passages and labels are omitted here; the frozen run/provenance stores the selected items and rendered context.",
            "",
            "### Retrieval query",
            "",
            _block(event.query),
        ])
    else:
        fixed_examples = len(run_study.get("examples", [])) if run_config else 0
        lines.append(f"- No retrieval event is attached. Frozen prompt example count: {fixed_examples}.")

    lines.extend(["", "## Validation", ""])
    evaluations = [evaluation for evaluation in snapshot.get("evaluations", [])
                   if evaluation.get("manifest", {}).get("study_id") == study.id]
    if not evaluations:
        lines.append("- No frozen evaluation reports for this study were included in the export.")
    for evaluation in evaluations:
        manifest = evaluation.get("manifest", {})
        report = evaluation.get("report", {})
        lines.extend([
            f"### {_code(manifest.get('kind', 'evaluation'))} · `{evaluation.get('id', 'unknown')}`",
            "",
            f"- Sample: {'held-out' if manifest.get('heldout') else 'development / exploratory'}; "
            f"first held-out use: {'yes' if report.get('heldout_first_evaluation') else 'no'}; "
            f"previously used: {'yes' if report.get('heldout_reused') else 'no'}.",
            f"- Requested: {report.get('requested_count', report.get('selection_count', 0))}; "
            f"references: {report.get('reference_count', 0)}; valid prediction/reference pairs: {report.get('valid_prediction_count', 0)}.",
            f"- Missing references: {report.get('missing_reference_count', 0)}; missing, invalid, abstained, refused, failed outputs: "
            f"{report.get('missing_output_count', 0)}, {report.get('invalid_output_count', 0)}, "
            f"{report.get('abstained_count', 0)}, {report.get('refused_count', 0)}, {report.get('failed_count', 0)}.",
            f"- Pinned independent reference revisions: {len(manifest.get('reference_versions', {}))}; "
            f"comparison revisions: {len(manifest.get('comparison_versions', {}))}.",
            "",
            "Aggregate metrics:",
            "",
            _json(report.get("fields", {})),
            "",
        ])

    source_description = {
        "human": "submitted human annotations; annotator identities are omitted",
        "ai": "raw, valid AI predictions; not reviewed by a human",
        "reviewed_ai": "human-reviewed AI predictions; reviewer identities are omitted",
    }[source]
    lines.extend([
        "## Final label source",
        "",
        f"- Source: `{source}` ({source_description}).",
        f"- Exported final label rows: {len(entries)}.",
        f"- Study SHA-256: `{study.sha256}`; label entry-set SHA-256: `{digest(entries)}`.",
        "- Exact final values and immutable annotation/prediction references are in the accompanying annotations and provenance files.",
        "",
        "## Reproducibility references",
        "",
        f"- Export job: `{export_job.id}`.",
        f"- Study: `{study.id}` ({study.sha256}).",
        f"- Annotation run: `{run_job_id or 'none'}`.",
        f"- Frozen evaluation reports: {', '.join(f'`{item.get("id", "unknown")}`' for item in evaluations) or 'none'}.",
        "- The report is covered by the research-package manifest checksum; the package also retains study, run, evaluation, and label-entry provenance.",
        "",
        "This report summarizes method and validation choices. Review its user-authored text before sharing; it is not research-validity certification.",
        "",
    ])
    report = "\n".join(lines)
    if not privacy["include_prompt_content"]:
        start = report.find("## Codebook\n")
        end = report.find("## Prompt and model\n", start)
        if start >= 0 and end > start:
            report = (report[:start] + "## Codebook\n\n"
                      "User-authored codebook and prompt content was omitted by the export privacy choices.\n\n"
                      + report[end:])
        start = report.find("### Frozen system prompt template\n")
        end = report.find("## Retrieval\n", start)
        if start >= 0 and end > start:
            report = report[:start] + "Prompt templates and fixed-example content omitted.\n\n" + report[end:]
        start = report.find("### Retrieval query\n")
        end = report.find("## Validation\n", start)
        if start >= 0 and end > start:
            report = report[:start] + "Retrieval query text omitted by export privacy choices.\n\n" + report[end:]
        report = report.replace(
            "It includes dataset names and user-authored codebook, prompt, and retrieval-query text; "
            "review those values for sensitive content or quotations before sharing.",
            "Prompt templates, examples, query text, and user-authored procedure content were omitted.",
        )
    if not privacy["include_provider_provenance"]:
        report = "\n".join(line for line in report.splitlines() if not line.startswith((
            "- Provider/model:", "- Generation settings:",
            "- External provider allowed at run preparation:",
            "- Annotation run:",
            "- Alternative-model run was prepared from annotation run ",
        )))
    if not privacy["include_source_text"]:
        report = report.replace("## Corpus and annotation unit\n", "## Corpus and annotation unit\n\nSource text was omitted from annotation files.\n")
    if not privacy["include_metadata"]:
        report = report.replace("## Corpus and annotation unit\n", "## Corpus and annotation unit\n\nImported record metadata was omitted.\n")
    if not privacy["include_identifiers"]:
        identifiers = {export_job.id, study.id, *(str(key) for key in versions)}
        if run_job_id:
            identifiers.add(run_job_id)
        if run_selection:
            identifiers.add(run_selection.id)
        if "event" in locals() and event:
            identifiers.add(event.id)
            if source_version:
                identifiers.add(source_version.id)
            if target_selection:
                identifiers.add(target_selection.id)
        identifiers.update(str(item.get("id")) for item in evaluations if item.get("id"))
        for identifier in sorted(identifiers, key=len, reverse=True):
            report = report.replace(identifier, "[identifier omitted]")
        sensitive_hashes = {digest(record_ids), digest(entries)}
        if run_selection:
            sensitive_hashes.add(digest(run_selection.record_ids))
        if run_record_ids:
            sensitive_hashes.add(digest(run_record_ids))
        for value in sensitive_hashes:
            report = report.replace(value, "[record-derived hash omitted]")
        report = "\n".join(line for line in report.splitlines() if not any(
            marker in line for marker in (
                "Run selection:", "Run target record-set SHA-256:",
                "ordered export record-set SHA-256:", "Export job:",
            )
        ))
        report = report.replace(
            "Record identifiers and individual labels are in the accompanying annotation files, not repeated in this report.",
            "Record identifiers were omitted from the export.",
        )
    if not privacy["include_free_text_values"]:
        report = report.replace("## Final label source\n", "## Final label source\n\nFree-text and evidence annotation values were omitted.\n")
    return report
