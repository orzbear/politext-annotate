from __future__ import annotations

from sqlalchemy import select

from political_annotator.db import Audit, Job, Project, User, database, migrate
from political_annotator.exports import expire_export_artifacts, export_artifacts_expired


def test_expired_export_artifacts_are_removed_and_job_history_retained(tmp_path, monkeypatch):
    artifact_root = tmp_path / "artifacts"
    monkeypatch.setenv("PTA_ARTIFACT_ROOT", str(artifact_root))
    engine, factory = database(f"sqlite:///{tmp_path / 'retention.db'}")
    migrate(engine)
    now = 2_000_000.0
    with factory.begin() as session:
        owner = User(username="retention-owner", password="synthetic")
        session.add(owner)
        session.flush()
        project = Project(name="Retention test", owner_id=owner.id, artifact_retention_days=7)
        session.add(project)
        session.flush()
        job = Job(project_id=project.id, kind="export", status="completed",
                  config={}, result={"files": ["research-package.zip"],
                                    "export_completed_at": now - 8 * 86400})
        session.add(job)
        session.flush()
        project_id, job_id = project.id, job.id

    folder = artifact_root / job_id
    folder.mkdir(parents=True)
    artifact = folder / "research-package.zip"
    artifact.write_bytes(b"synthetic export")

    with factory() as session:
        project, job = session.get(Project, project_id), session.get(Job, job_id)
        assert project and job and export_artifacts_expired(project, job, now)

    assert expire_export_artifacts(factory, now) == 1
    assert not folder.exists()
    assert expire_export_artifacts(factory, now) == 0
    with factory() as session:
        job = session.get(Job, job_id)
        event = session.scalar(select(Audit).where(
            Audit.project_id == project_id, Audit.action == "export_artifacts_expired",
        ))
        assert job and job.status == "completed"
        assert job.result["export_completed_at"] == now - 8 * 86400
        assert job.result["artifacts_deleted_at"] == now
        assert event and event.detail == {"job_id": job_id, "retention_days": 7}
    engine.dispose()


def test_default_and_unverifiable_export_age_do_not_expire(tmp_path, monkeypatch):
    artifact_root = tmp_path / "artifacts"
    monkeypatch.setenv("PTA_ARTIFACT_ROOT", str(artifact_root))
    engine, factory = database(f"sqlite:///{tmp_path / 'retention-default.db'}")
    migrate(engine)
    with factory.begin() as session:
        owner = User(username="retention-default-owner", password="synthetic")
        session.add(owner)
        session.flush()
        project = Project(name="Keep by default", owner_id=owner.id)
        session.add(project)
        session.flush()
        job = Job(project_id=project.id, kind="export", status="completed", config={}, result={})
        session.add(job)
        session.flush()
        project_id, job_id = project.id, job.id

    folder = artifact_root / job_id
    folder.mkdir(parents=True)
    (folder / "research-package.zip").write_bytes(b"synthetic export")
    assert expire_export_artifacts(factory, now=10_000_000.0) == 0
    assert folder.is_dir()
    with factory() as session:
        project, job = session.get(Project, project_id), session.get(Job, job_id)
        assert project and job and not export_artifacts_expired(project, job, now=10_000_000.0)
    engine.dispose()
