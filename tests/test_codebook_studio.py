from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient
from sqlalchemy import select

from political_annotator.app import create_app
from political_annotator.db import Job, Login, Project, Study, User, database, migrate
from political_annotator.presets import starter_config
from political_annotator.security import hash_password, token_digest
from political_annotator.worker import tick


def test_ai_codebook_proposal_is_reviewable_and_never_auto_publishes(tmp_path) -> None:
    secret = "codebook-test-secret-with-at-least-32-characters"
    raw_token = "codebook-test-session"
    csrf = "codebook-test-csrf"
    engine, factory = database(f"sqlite:///{tmp_path / 'codebook-studio.db'}")
    migrate(engine)
    original = starter_config("blank")
    with factory.begin() as session:
        user = User(username="codebook-owner", password=hash_password("codebook-password-123", 12), admin=True)
        session.add(user)
        session.flush()
        project = Project(name="Synthetic codebook project", owner_id=user.id, draft=original)
        session.add(project)
        session.flush()
        project_id = project.id
        session.add(Login(user_id=user.id, token_hash=token_digest(raw_token, secret), csrf=csrf,
                          expires=time.time() + 3600))

    client = TestClient(create_app(factory=factory, secret=secret))
    client.cookies.set("pta_session", raw_token)
    prepared = client.post(f"/p/{project_id}/draft-ai", data={
        "csrf": csrf, "provider": "openai", "model": "mock-model", "generation": "{}",
    }, follow_redirects=False)
    assert prepared.status_code == 303
    job_id = prepared.headers["location"].rsplit("/", 1)[-1]
    with factory() as session:
        job = session.get(Job, job_id)
        assert job and job.status == "preview"
        assert "human review" in job.config["request"]["system"].lower()
        assert "must never be published automatically" in job.config["request"]["system"].lower()

    started = client.post(f"/p/{project_id}/jobs/{job_id}/action",
                          data={"csrf": csrf, "action": "start"}, follow_redirects=False)
    assert started.status_code == 303, started.text
    proposal = starter_config("blank")
    proposal["name"] = "AI proposed synthetic codebook"
    proposal["decision_rules"] = "Use the explicitly stated position."
    assert tick(factory, lambda _provider, _request: {
        "complete": True, "values": {"study_json": json.dumps(proposal)},
    })

    with factory() as session:
        project = session.get(Project, project_id)
        job = session.get(Job, job_id)
        assert project and job and job.status == "completed"
        assert project.draft["name"] == original["name"]
        assert list(session.scalars(select(Study).where(Study.project_id == project_id))) == []
    job_page = client.get(f"/p/{project_id}/jobs/{job_id}")
    assert "Review the proposed configuration" in job_page.text
    assert "Apply reviewed proposal to draft" in job_page.text

    applied = client.post(f"/p/{project_id}/jobs/{job_id}/action", data={
        "csrf": csrf, "action": "apply_draft",
    }, follow_redirects=False)
    assert applied.status_code == 303
    with factory() as session:
        project = session.get(Project, project_id)
        assert project and project.draft["name"] == "AI proposed synthetic codebook"
        assert list(session.scalars(select(Study).where(Study.project_id == project_id))) == []
