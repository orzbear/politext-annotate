"""Prepare paired no-example, fixed-example, and retrieved-example runs."""
from __future__ import annotations

from copy import deepcopy
from string import Template

from sqlalchemy.orm import Session

from political_annotator.db import ExampleUse, Job, Selection, Study, digest, uid
from political_annotator.retrieval import (
    fixed_development_examples,
    retrieve_and_record,
    verify_retrieval_prediction,
)
from political_annotator.services import (
    add_experiment_run,
    create_experiment,
    plan_run,
    project_record,
)


def prepare_retrieval_comparison(
    session: Session,
    project_id: str,
    actor_id: str,
    name: str,
    study: Study,
    target_selection: Selection,
    source_version_id: str,
    query: str,
    example_count: int,
    provider: dict,
) -> tuple[object, list[Job]]:
    """Freeze three preview jobs with shared targets, codebook, prompt, and model."""
    name = name.strip()
    if not name or len(name) > 200:
        raise ValueError("Experiment name must contain 1–200 characters")
    if study.project_id != project_id or target_selection.project_id != project_id:
        raise ValueError("Codebook and target selection must belong to this project")
    if target_selection.purpose != "development" or not 1 <= len(target_selection.record_ids) <= 50:
        raise ValueError("Controlled comparisons require 1–50 development targets")
    if study.sha256 != digest(study.config):
        raise ValueError("Published codebook hash does not match its frozen configuration")
    if "examples" not in Template(study.config["user_prompt"]).get_identifiers():
        raise ValueError("The published user prompt must include the $examples placeholder")

    fixed = fixed_development_examples(
        session, project_id, source_version_id, target_selection.id, count=example_count,
    )
    retrieval_event = retrieve_and_record(
        session, project_id, source_version_id, query,
        target_selection_id=target_selection.id, actor_id=actor_id, limit=example_count,
    )
    if len(retrieval_event.selected_items) != example_count:
        raise ValueError("Retrieval returned fewer examples than the fixed-example condition")
    source_version_sha256 = retrieval_event.source_version_sha256
    source_items = {item["record_id"]: item for item in retrieval_event.selected_items}
    rankings = {item["record_id"]: item for item in retrieval_event.ranking}
    retrieved = []
    for selected in retrieval_event.selected_items:
        record = project_record(session, project_id, selected["record_id"])
        retrieved.append({
            **selected, "text": record.text,
            "source_version_id": retrieval_event.source_version_id,
            "source_version_sha256": source_version_sha256,
            "source_version_number": retrieval_event.parameters.get("source_version_number"),
            "rank": rankings[selected["record_id"]]["rank"],
            "score": rankings[selected["record_id"]]["score"],
        })
    if len(source_items) != example_count:
        raise ValueError("Retrieval event does not contain a complete selected example set")

    comparison_id = uid()
    base_config = deepcopy(study.config)
    base_config["examples"] = []
    base_config["example_ids"] = []
    retrieval_provenance = {
        "query_id": retrieval_event.id,
        "query_sha256": retrieval_event.sha256,
        "source_version_id": retrieval_event.source_version_id,
        "source_version_sha256": source_version_sha256,
        "target_selection_id": retrieval_event.parameters["target_selection_id"],
        "target_selection_sha256": retrieval_event.parameters["target_selection_sha256"],
        "selected_items": retrieval_event.selected_items,
        "ranking": retrieval_event.ranking,
        "rendered_context": retrieval_event.rendered_context,
        "rendered_context_sha256": retrieval_event.rendered_context_sha256,
    }
    verify_retrieval_prediction(
        session, project_id, retrieval_provenance, retrieved,
        selection_id=target_selection.id, record_ids=target_selection.record_ids,
    )
    conditions = [
        ("no_examples", []),
        ("fixed_examples", fixed),
        ("retrieved_examples", retrieved),
    ]
    jobs = []
    for condition, examples in conditions:
        config = deepcopy(base_config)
        config["examples"] = examples
        run_metadata = {
            "run_type": "phase6_retrieval_comparison",
            "phase6_comparison_id": comparison_id,
            "phase6_condition": condition,
            "phase6_example_count": len(examples),
        }
        if condition == "retrieved_examples":
            run_metadata["retrieval_provenance"] = retrieval_provenance
        job = plan_run(
            session, project_id, study, target_selection, provider,
            study_config=config, run_metadata=run_metadata,
        )
        jobs.append(job)
    for condition, examples in conditions[1:]:
        purpose = f"phase6_{condition}"
        for example in examples:
            record = project_record(session, project_id, example["record_id"])
            session.add(ExampleUse(
                project_id=project_id, record_id=record.id,
                text_hash=record.text_hash, purpose=purpose,
            ))

    experiment = create_experiment(
        session, project_id, name,
        "Controlled Phase 6 comparison: shared development targets, codebook, instructions, provider, model, and equal fixed/retrieved example counts.",
        jobs[0],
    )
    for job in jobs[1:]:
        add_experiment_run(session, project_id, experiment, job)
    return experiment, jobs
