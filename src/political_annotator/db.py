"""Fresh application schema; no dependency on Hansard migrations or data."""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


def uid() -> str:
    return str(uuid.uuid4())


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Base(DeclarativeBase):
    pass


class Row(Base):
    __abstract__ = True
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    created: Mapped[float] = mapped_column(Float, default=time.time)


class Migration(Base):
    __tablename__ = "schema_migrations"
    version: Mapped[int] = mapped_column(primary_key=True)


class User(Row):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(100), unique=True)
    password: Mapped[str] = mapped_column(Text)
    admin: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[float] = mapped_column(Float, default=0)


class Login(Row):
    __tablename__ = "sessions"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf: Mapped[str] = mapped_column(String(100))
    expires: Mapped[float] = mapped_column(Float)
    touched: Mapped[float] = mapped_column(Float, default=time.time)


class Project(Row):
    __tablename__ = "projects"
    name: Mapped[str] = mapped_column(String(200))
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    draft: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    provider_policy: Mapped[dict[str, Any]] = mapped_column(JSON, default=lambda: {
        "allow_external_provider": True, "redaction_terms": [],
    })
    artifact_retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_retention_expires_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class Member(Row):
    __tablename__ = "members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(String(30))


class Dataset(Row):
    __tablename__ = "datasets"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))


class DatasetVersion(Row):
    __tablename__ = "dataset_versions"
    __table_args__ = (UniqueConstraint("dataset_id", "number"),)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"))
    number: Mapped[int] = mapped_column(Integer)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)


class Record(Row):
    __tablename__ = "records"
    __table_args__ = (UniqueConstraint("version_id", "external_id"),)
    version_id: Mapped[str] = mapped_column(ForeignKey("dataset_versions.id"), index=True)
    external_id: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64))
    position: Mapped[int] = mapped_column(Integer)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    parent_record_id: Mapped[str | None] = mapped_column(ForeignKey("records.id"), nullable=True)
    segment_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    segmentation_sha256: Mapped[str] = mapped_column(String(64), default="")


class Study(Row):
    __tablename__ = "study_versions"
    __table_args__ = (UniqueConstraint("project_id", "number"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))


class Selection(Row):
    __tablename__ = "selections"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("dataset_versions.id"))
    name: Mapped[str] = mapped_column(String(200))
    purpose: Mapped[str] = mapped_column(String(30))
    seed: Mapped[int] = mapped_column(Integer)
    record_ids: Mapped[list[str]] = mapped_column(JSON)


class RetrievalSource(Row):
    __tablename__ = "retrieval_sources"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(50), default="labelled_development_examples")


class RetrievalSourceVersion(Row):
    __tablename__ = "retrieval_source_versions"
    __table_args__ = (UniqueConstraint("source_id", "number"),)
    source_id: Mapped[str] = mapped_column(ForeignKey("retrieval_sources.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))


class RetrievalQuery(Row):
    """Content-hashed provenance for one retrieval and its rendered example context."""
    __tablename__ = "retrieval_queries"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    source_version_id: Mapped[str] = mapped_column(ForeignKey("retrieval_source_versions.id"), index=True)
    source_version_sha256: Mapped[str] = mapped_column(String(64))
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    target_record_id: Mapped[str] = mapped_column(String(36), default="")
    target_text_sha256: Mapped[str] = mapped_column(String(64), default="")
    query: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(30))
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON)
    selected_items: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    ranking: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    rendered_context: Mapped[str] = mapped_column(Text)
    rendered_context_sha256: Mapped[str] = mapped_column(String(64))
    sha256: Mapped[str] = mapped_column(String(64))


class Experiment(Row):
    __tablename__ = "experiments"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    selection_id: Mapped[str] = mapped_column(ForeignKey("selections.id"))
    record_ids: Mapped[list[str]] = mapped_column(JSON)


class ExperimentRun(Row):
    __tablename__ = "experiment_runs"
    __table_args__ = (
        UniqueConstraint("experiment_id", "job_id"),
        UniqueConstraint("experiment_id", "position"),
    )
    experiment_id: Mapped[str] = mapped_column(ForeignKey("experiments.id"), index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)


class ExampleUse(Row):
    __tablename__ = "example_uses"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("records.id"))
    text_hash: Mapped[str] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(30))


class Assignment(Row):
    __tablename__ = "assignments"
    __table_args__ = (UniqueConstraint("study_id", "record_id", "user_id", "prediction_id"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    study_id: Mapped[str] = mapped_column(ForeignKey("study_versions.id"))
    record_id: Mapped[str] = mapped_column(ForeignKey("records.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    prediction_id: Mapped[str] = mapped_column(String(36), default="")
    revision: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="assigned")


class Annotation(Row):
    __tablename__ = "annotation_versions"
    __table_args__ = (UniqueConstraint("assignment_id", "revision"),)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    values: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(30))
    sha256: Mapped[str] = mapped_column(String(64))


class Job(Row):
    __tablename__ = "jobs"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(30), default="preview")
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Item(Row):
    __tablename__ = "job_items"
    __table_args__ = (UniqueConstraint("job_id", "record_id"),)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    record_id: Mapped[str | None] = mapped_column(ForeignKey("records.id"))
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    available: Mapped[float] = mapped_column(Float, default=0)
    lease_until: Mapped[float] = mapped_column(Float, default=0)
    claim: Mapped[str] = mapped_column(String(36), default="")
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Attempt(Row):
    __tablename__ = "attempts"
    item_id: Mapped[str] = mapped_column(ForeignKey("job_items.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    request: Mapped[dict[str, Any]] = mapped_column(JSON)
    response: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(30), default="inflight")
    completed_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class Evaluation(Row):
    __tablename__ = "evaluations"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)
    report: Mapped[dict[str, Any]] = mapped_column(JSON)


class Adjudication(Row):
    """Current assignment state for resolving one frozen human disagreement."""
    __tablename__ = "adjudications"
    __table_args__ = (UniqueConstraint("evaluation_id", "record_id"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    evaluation_id: Mapped[str] = mapped_column(ForeignKey("evaluations.id"), index=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("records.id"), index=True)
    reference_annotation_id: Mapped[str] = mapped_column(ForeignKey("annotation_versions.id"))
    comparison_annotation_id: Mapped[str] = mapped_column(ForeignKey("annotation_versions.id"))
    assigned_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    assigned_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="assigned")


class AdjudicationRevision(Row):
    """Append-only record of each adjudicator draft or submitted decision."""
    __tablename__ = "adjudication_revisions"
    __table_args__ = (UniqueConstraint("adjudication_id", "revision"),)
    adjudication_id: Mapped[str] = mapped_column(ForeignKey("adjudications.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    values: Mapped[dict[str, Any]] = mapped_column(JSON)
    rationale: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30))
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    sha256: Mapped[str] = mapped_column(String(64))


class Audit(Row):
    __tablename__ = "audit_events"
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id"))
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(100))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON)


def database(url: str | None = None):
    url = url or os.environ.get("PTA_DATABASE_URL")
    if not url:
        raise ValueError("Set PTA_DATABASE_URL (PostgreSQL required for deployment)")
    engine = create_engine(url, pool_pre_ping=True)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
    return engine, sessionmaker(engine, expire_on_commit=False)


def migrate(engine) -> None:
    """Create the initial schema and apply numbered, transactional upgrades."""
    with engine.begin() as connection:
        if engine.dialect.name == "postgresql":
            connection.exec_driver_sql("SELECT pg_advisory_xact_lock(726401)")
        Migration.__table__.create(connection, checkfirst=True)
        with Session(bind=connection) as session:
            versions = {version for (version,) in session.query(Migration.version).all()}
            if any(version > 10 for version in versions):
                raise ValueError("Database schema is newer than this application")
            if any(version not in {1, 2, 3, 4, 5, 6, 7, 8, 9, 10} for version in versions):
                raise ValueError("Database schema has an unsupported migration history")
            if not versions:
                Base.metadata.create_all(connection)
                session.add(Migration(version=1))
                session.flush()
                versions.add(1)
            if 1 not in versions:
                raise ValueError("Database schema has an unsupported migration history")
            if 2 not in versions:
                Experiment.__table__.create(connection, checkfirst=True)
                ExperimentRun.__table__.create(connection, checkfirst=True)
                session.add(Migration(version=2))
                session.flush()
                versions.add(2)
            if 3 not in versions:
                attempt_columns = {column["name"] for column in connection.dialect.get_columns(connection, "attempts")}
                if "completed_at" not in attempt_columns:
                    connection.exec_driver_sql("ALTER TABLE attempts ADD COLUMN completed_at FLOAT")
                session.add(Migration(version=3))
                session.flush()
                versions.add(3)
            if 4 not in versions:
                Adjudication.__table__.create(connection, checkfirst=True)
                AdjudicationRevision.__table__.create(connection, checkfirst=True)
                session.add(Migration(version=4))
                session.flush()
                versions.add(4)
            if 5 not in versions:
                RetrievalSource.__table__.create(connection, checkfirst=True)
                RetrievalSourceVersion.__table__.create(connection, checkfirst=True)
                session.add(Migration(version=5))
                session.flush()
                versions.add(5)
            if 6 not in versions:
                RetrievalQuery.__table__.create(connection, checkfirst=True)
                session.add(Migration(version=6))
                session.flush()
                versions.add(6)
            if 7 not in versions:
                record_columns = {
                    column["name"] for column in connection.dialect.get_columns(connection, "records")
                }
                additions = {
                    "parent_record_id": "VARCHAR(36) REFERENCES records(id)",
                    "segment_index": "INTEGER",
                    "start_offset": "INTEGER",
                    "end_offset": "INTEGER",
                    "segmentation_sha256": "VARCHAR(64) NOT NULL DEFAULT ''",
                }
                for name, sql_type in additions.items():
                    if name not in record_columns:
                        connection.exec_driver_sql(
                            f"ALTER TABLE records ADD COLUMN {name} {sql_type}"
                        )
                session.add(Migration(version=7))
                session.flush()
                versions.add(7)
            if 8 not in versions:
                project_columns = {
                    column["name"] for column in connection.dialect.get_columns(connection, "projects")
                }
                if "provider_policy" not in project_columns:
                    connection.exec_driver_sql(
                        "ALTER TABLE projects ADD COLUMN provider_policy JSON NOT NULL "
                        "DEFAULT '{\"allow_external_provider\": true, \"redaction_terms\": []}'"
                    )
                session.add(Migration(version=8))
                session.flush()
                versions.add(8)
            if 9 not in versions:
                project_columns = {
                    column["name"] for column in connection.dialect.get_columns(connection, "projects")
                }
                if "artifact_retention_days" not in project_columns:
                    connection.exec_driver_sql(
                        "ALTER TABLE projects ADD COLUMN artifact_retention_days INTEGER"
                    )
                session.add(Migration(version=9))
                session.flush()
                versions.add(9)
            if 10 not in versions:
                project_columns = {
                    column["name"] for column in connection.dialect.get_columns(connection, "projects")
                }
                additions = {
                    "data_retention_days": "INTEGER",
                    "data_retention_expires_at": "FLOAT",
                }
                for name, sql_type in additions.items():
                    if name not in project_columns:
                        connection.exec_driver_sql(
                            f"ALTER TABLE projects ADD COLUMN {name} {sql_type}"
                        )
                session.add(Migration(version=10))
                session.flush()


def artifact_root() -> Path:
    return Path(os.environ.get("PTA_ARTIFACT_ROOT", "data/artifacts")).resolve()


def audit(session: Session, action: str, project: str | None = None,
          actor: str | None = None, **detail: Any) -> None:
    session.add(Audit(project_id=project, actor_id=actor, action=action, detail=detail))
