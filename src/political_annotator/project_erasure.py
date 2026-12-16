"""Explicit, project-scoped deletion of research data and provider history."""
from __future__ import annotations

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from political_annotator.db import (
    Adjudication,
    AdjudicationRevision,
    Annotation,
    Assignment,
    Attempt,
    Audit,
    Dataset,
    DatasetVersion,
    Evaluation,
    ExampleUse,
    Experiment,
    ExperimentRun,
    Item,
    Job,
    Member,
    Project,
    Record,
    RetrievalQuery,
    RetrievalSource,
    RetrievalSourceVersion,
    Selection,
    Study,
)
from political_annotator.exports import export_artifact_folder, remove_export_artifact_folder


def erase_project_data(session: Session, project: Project, actor_id: str | None,
                       audit_action: str = "project_data_deleted") -> dict[str, int]:
    """Erase a project's database rows and generated artifacts after preflight checks."""
    session.refresh(project, with_for_update=True)
    project_id = project.id
    jobs = list(session.scalars(select(Job).where(Job.project_id == project_id).with_for_update()))
    job_ids = [job.id for job in jobs]
    active_statuses = {"queued", "running"}
    if any(job.status in active_statuses for job in jobs):
        raise ValueError("Pause or finish queued/running jobs before deleting the project")
    if job_ids and session.scalar(select(Item.id).where(
        Item.job_id.in_(job_ids), Item.status == "inflight",
    ).limit(1)):
        raise ValueError("Wait for in-flight work to finish before deleting the project")

    # Validate every target before removing any files; identifiers are generated
    # by the app and the resolver rejects symlinked or out-of-root paths.
    for job_id in job_ids:
        export_artifact_folder(job_id)
    for job_id in job_ids:
        remove_export_artifact_folder(job_id)

    experiment_ids = select(Experiment.id).where(Experiment.project_id == project_id)
    source_ids = select(RetrievalSource.id).where(RetrievalSource.project_id == project_id)
    assignment_ids = select(Assignment.id).where(Assignment.project_id == project_id)
    adjudication_ids = select(Adjudication.id).where(Adjudication.project_id == project_id)
    item_ids = select(Item.id).where(Item.job_id.in_(job_ids)) if job_ids else select(Item.id).where(False)

    counts: dict[str, int] = {}

    def remove(label, statement):
        counts[label] = max(0, session.execute(statement).rowcount or 0)

    remove("adjudication_revisions", delete(AdjudicationRevision).where(
        AdjudicationRevision.adjudication_id.in_(adjudication_ids)))
    remove("adjudications", delete(Adjudication).where(Adjudication.project_id == project_id))
    remove("experiment_runs", delete(ExperimentRun).where(ExperimentRun.experiment_id.in_(experiment_ids)))
    remove("experiments", delete(Experiment).where(Experiment.project_id == project_id))
    remove("attempts", delete(Attempt).where(Attempt.item_id.in_(item_ids)))
    remove("items", delete(Item).where(Item.job_id.in_(job_ids)) if job_ids else delete(Item).where(False))
    remove("annotations", delete(Annotation).where(Annotation.assignment_id.in_(assignment_ids)))
    remove("assignments", delete(Assignment).where(Assignment.project_id == project_id))
    remove("evaluations", delete(Evaluation).where(Evaluation.project_id == project_id))
    remove("retrieval_queries", delete(RetrievalQuery).where(RetrievalQuery.project_id == project_id))
    remove("retrieval_source_versions", delete(RetrievalSourceVersion).where(
        RetrievalSourceVersion.source_id.in_(source_ids)))
    remove("retrieval_sources", delete(RetrievalSource).where(RetrievalSource.project_id == project_id))
    remove("example_uses", delete(ExampleUse).where(ExampleUse.project_id == project_id))
    remove("jobs", delete(Job).where(Job.project_id == project_id))
    remove("selections", delete(Selection).where(Selection.project_id == project_id))
    remove("records_unlinked", update(Record).where(Record.version_id.in_(
        select(DatasetVersion.id).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .where(Dataset.project_id == project_id))).values(parent_record_id=None))
    remove("records", delete(Record).where(Record.version_id.in_(
        select(DatasetVersion.id).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .where(Dataset.project_id == project_id))))
    remove("dataset_versions", delete(DatasetVersion).where(DatasetVersion.dataset_id.in_(
        select(Dataset.id).where(Dataset.project_id == project_id))))
    remove("datasets", delete(Dataset).where(Dataset.project_id == project_id))
    remove("studies", delete(Study).where(Study.project_id == project_id))
    remove("members", delete(Member).where(Member.project_id == project_id))
    remove("project_audit_events", delete(Audit).where(Audit.project_id == project_id))
    remove("projects", delete(Project).where(Project.id == project_id))

    # Keep only a non-content audit marker outside the deleted project.
    session.add(Audit(
        project_id=None,
        actor_id=actor_id,
        action=audit_action,
        detail={"project_id": project_id, "deleted_counts": counts,
                "generated_artifact_directories": len(job_ids)},
    ))
    return counts


def expire_project_data(factory, now: float | None = None) -> int:
    """Erase projects after their configured deadline and stop new worker claims."""
    import time

    now = time.time() if now is None else now
    erased = 0
    with factory.begin() as session:
        projects = list(session.scalars(select(Project).where(
            Project.data_retention_expires_at.is_not(None),
            Project.data_retention_expires_at <= now,
        ).with_for_update(skip_locked=True)))
        for project in projects:
            jobs = list(session.scalars(select(Job).where(
                Job.project_id == project.id,
            ).with_for_update()))
            for job in jobs:
                if job.status in {"queued", "running"}:
                    job.status = "paused"
            session.flush()
            job_ids = [job.id for job in jobs]
            in_flight = session.scalar(select(Item.id).where(
                Item.job_id.in_(job_ids), Item.status == "inflight",
            ).limit(1)) if job_ids else None
            if in_flight:
                continue
            erase_project_data(
                session, project, actor_id=None, audit_action="project_data_expired",
            )
            erased += 1
    return erased
