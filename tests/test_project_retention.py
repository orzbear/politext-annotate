from __future__ import annotations

import time

from fastapi.testclient import TestClient
from sqlalchemy import select

from political_annotator.app import create_app
from political_annotator.db import Audit, Item, Job, Login, Project, User, database, migrate
from political_annotator.project_erasure import expire_project_data
from political_annotator.security import hash_password, token_digest


def test_project_data_expires_as_a_unit_and_keeps_only_account_and_marker(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    monkeypatch.setenv("PTA_ARTIFACT_ROOT", str(artifacts))
    engine, factory = database(f"sqlite:///{tmp_path / 'project-retention.db'}")
    migrate(engine)
    deadline = 2_000_000.0
    with factory.begin() as session:
        user = User(username="expiry-owner", password="synthetic")
        session.add(user)
        session.flush()
        project = Project(name="Expiry project", owner_id=user.id,
                          data_retention_days=30, data_retention_expires_at=deadline)
        session.add(project)
        session.flush()
        job = Job(project_id=project.id, kind="annotation", status="completed",
                  config={}, result={})
        session.add(job)
        session.flush()
        session.add(Item(job_id=job.id, record_id=None, status="success"))
        user_id, project_id, job_id = user.id, project.id, job.id

    job_dir = artifacts / job_id
    job_dir.mkdir(parents=True)
    (job_dir / "generated.bin").write_bytes(b"synthetic generated artifact")

    assert expire_project_data(factory, now=deadline - 1) == 0
    with factory() as session:
        assert session.get(Project, project_id) is not None

    assert expire_project_data(factory, now=deadline) == 1
    assert not job_dir.exists()
    with factory() as session:
        assert session.get(Project, project_id) is None
        assert session.get(User, user_id) is not None
        assert session.get(Job, job_id) is None
        marker = session.scalar(select(Audit).where(
            Audit.action == "project_data_expired", Audit.project_id.is_(None),
        ))
        assert marker and marker.actor_id is None
        assert marker.detail["project_id"] == project_id
    engine.dispose()


def test_project_expiry_pauses_claims_and_waits_for_inflight_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv("PTA_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    engine, factory = database(f"sqlite:///{tmp_path / 'inflight.db'}")
    migrate(engine)
    with factory.begin() as session:
        user = User(username="inflight-owner", password="synthetic")
        session.add(user)
        session.flush()
        project = Project(name="In-flight project", owner_id=user.id,
                          data_retention_days=30, data_retention_expires_at=1_000.0)
        session.add(project)
        session.flush()
        job = Job(project_id=project.id, kind="annotation", status="running", config={}, result={})
        session.add(job)
        session.flush()
        item = Item(job_id=job.id, record_id=None, status="inflight")
        session.add(item)
        session.flush()
        project_id, job_id, item_id = project.id, job.id, item.id

    assert expire_project_data(factory, now=1_000.0) == 0
    with factory() as session:
        assert session.get(Project, project_id) is not None
        assert session.get(Job, job_id).status == "paused"
        assert session.get(Item, item_id).status == "inflight"

    with factory.begin() as session:
        session.get(Item, item_id).status = "failed"
    assert expire_project_data(factory, now=1_001.0) == 1
    with factory() as session:
        assert session.get(Project, project_id) is None
    engine.dispose()


def test_project_is_inaccessible_after_deadline_before_worker_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("PTA_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    secret = "project-retention-secret-with-32-characters"
    engine, factory = database(f"sqlite:///{tmp_path / 'access.db'}")
    migrate(engine)
    token = "project-retention-session"
    with factory.begin() as session:
        user = User(username="deadline-owner", password=hash_password("password-123456", 12), admin=True)
        session.add(user)
        session.flush()
        project = Project(name="Expired project", owner_id=user.id,
                          data_retention_days=30, data_retention_expires_at=time.time() - 1)
        session.add(project)
        session.flush()
        session.add(Login(user_id=user.id, token_hash=token_digest(token, secret), csrf="token",
                          expires=time.time() + 3600))
        project_id = project.id

    client = TestClient(create_app(factory=factory, secret=secret))
    client.cookies.set("pta_session", token)
    assert client.get(f"/p/{project_id}?tab=privacy").status_code == 410
    with factory() as session:
        assert session.get(Project, project_id) is not None
    engine.dispose()
