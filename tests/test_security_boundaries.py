from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from political_annotator.app import create_app
from political_annotator.db import Job, Login, Member, Project, User, database, migrate
from political_annotator.security import hash_password, token_digest
from political_annotator.study import DEFAULT


@pytest.fixture
def secured_app(tmp_path, monkeypatch):
    secret = "security-test-secret-with-at-least-32-characters"
    engine, factory = database(f"sqlite:///{tmp_path / 'security.db'}")
    migrate(engine)
    monkeypatch.setenv("PTA_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    with factory.begin() as session:
        owner = User(username="owner", password=hash_password("owner-password-123", 12), admin=True)
        annotator = User(username="annotator", password=hash_password("annotator-password-123", 12))
        outsider = User(username="outsider", password=hash_password("outsider-password-123", 12))
        session.add_all([owner, annotator, outsider])
        session.flush()
        project = Project(name="Private synthetic project", owner_id=owner.id, draft=DEFAULT)
        other_project = Project(name="Other synthetic project", owner_id=outsider.id, draft=DEFAULT)
        session.add_all([project, other_project])
        session.flush()
        session.add(Member(project_id=project.id, user_id=annotator.id, role="annotator"))
        identities = {"owner": owner.id, "annotator": annotator.id, "outsider": outsider.id}
        project_ids = {"private": project.id, "other": other_project.id}
        tokens = {name: f"{name}-session-token" for name in identities}
        for name, user in (("owner", owner), ("annotator", annotator), ("outsider", outsider)):
            session.add(Login(user_id=user.id, token_hash=token_digest(tokens[name], secret), csrf=f"{name}-csrf",
                              expires=time.time() + 3600))
    return {"factory": factory, "secret": secret, "identities": identities, "projects": project_ids, "tokens": tokens}


def authenticated_client(app, secured_app, name: str) -> TestClient:
    client = TestClient(app)
    client.cookies.set("pta_session", secured_app["tokens"][name])
    return client


def test_expired_session_and_invalid_login_csrf_are_rejected(secured_app) -> None:
    factory = secured_app["factory"]
    with factory.begin() as session:
        session.add(Login(user_id=secured_app["identities"]["owner"],
                          token_hash=token_digest("expired-token", secured_app["secret"]), csrf="expired-csrf",
                          expires=time.time() - 1))
    app = create_app(factory=factory, secret=secured_app["secret"])
    with TestClient(app) as client:
        client.cookies.set("pta_session", "expired-token")
        assert client.get("/", follow_redirects=False).status_code == 303
        login = client.get("/login")
        assert login.status_code == 200
        assert client.post("/login", data={"login_csrf": "forged", "username": "owner", "password": "owner-password-123"}).status_code == 403


def test_project_isolation_and_annotator_manager_boundary(secured_app) -> None:
    app = create_app(factory=secured_app["factory"], secret=secured_app["secret"])
    private_project = secured_app["projects"]["private"]
    with authenticated_client(app, secured_app, "outsider") as outsider:
        assert outsider.get(f"/p/{private_project}?tab=study").status_code == 404
        assert outsider.post("/projects", data={"csrf": "outsider-csrf", "name": "New project", "preset": "blank"},
                             follow_redirects=False).status_code == 303
    with authenticated_client(app, secured_app, "annotator") as annotator:
        response = annotator.get(f"/p/{private_project}?tab=study", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"].endswith("?tab=annotate")
        assert annotator.get(f"/p/{private_project}/adjudication").status_code == 403
        assert annotator.post(
            f"/p/{private_project}/adjudication/assign",
            data={"csrf": "annotator-csrf", "evaluation_id": "untrusted", "record_id": "untrusted",
                  "adjudicator_id": "untrusted"},
            follow_redirects=False,
        ).status_code == 403
        assert annotator.post(
            f"/p/{private_project}/delete",
            data={"csrf": "annotator-csrf", "project_name": "Private synthetic project",
                  "confirm_delete": "yes"}, follow_redirects=False,
        ).status_code == 403
        denied = annotator.post(f"/p/{private_project}/assign", data={"csrf": "annotator-csrf"}, follow_redirects=False)
        assert denied.status_code == 403
    with authenticated_client(app, secured_app, "owner") as owner:
        assert owner.get(f"/p/{private_project}/adjudication").status_code == 200


def test_authenticated_mutation_requires_valid_csrf(secured_app) -> None:
    app = create_app(factory=secured_app["factory"], secret=secured_app["secret"])
    with authenticated_client(app, secured_app, "owner") as client:
        response = client.post("/projects", data={"csrf": "wrong-token", "name": "Must not be created", "preset": "blank"},
                               follow_redirects=False)
    assert response.status_code == 403
    with secured_app["factory"]() as session:
        assert session.query(Project).filter(Project.name == "Must not be created").first() is None


def test_export_download_cannot_escape_job_artifact_directory(secured_app, tmp_path) -> None:
    app = create_app(factory=secured_app["factory"], secret=secured_app["secret"])
    private_project = secured_app["projects"]["private"]
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("private sentinel", encoding="utf-8")
    with secured_app["factory"].begin() as session:
        job = Job(project_id=private_project, kind="export", status="completed", config={})
        session.add(job)
        session.flush()
        job_id = job.id
    with authenticated_client(app, secured_app, "owner") as owner:
        assert owner.get(f"/p/{private_project}/exports/{job_id}/outside.txt").status_code == 404
        assert owner.get(f"/p/{private_project}/exports/{job_id}/../../outside.txt").status_code == 404
        assert owner.get(f"/p/{private_project}/exports/{job_id}/%2e%2e%2foutside.txt").status_code == 404
    with authenticated_client(app, secured_app, "annotator") as annotator:
        assert annotator.get(f"/p/{private_project}/exports/{job_id}/research-package.zip").status_code == 403
        assert annotator.post(
            f"/p/{private_project}/exports/{job_id}/delete-artifacts",
            data={"csrf": "annotator-csrf", "confirm_delete": "yes"}, follow_redirects=False,
        ).status_code == 403
    with authenticated_client(app, secured_app, "outsider") as outsider:
        assert outsider.get(f"/p/{private_project}/exports/{job_id}/research-package.zip").status_code == 404


def test_project_deletion_requires_exact_confirmation_and_no_active_jobs(secured_app) -> None:
    app = create_app(factory=secured_app["factory"], secret=secured_app["secret"])
    private_project = secured_app["projects"]["private"]
    with secured_app["factory"].begin() as session:
        session.add(Job(project_id=private_project, kind="annotation", status="queued", config={}))
    with authenticated_client(app, secured_app, "owner") as owner:
        wrong_name = owner.post(
            f"/p/{private_project}/delete",
            data={"csrf": "owner-csrf", "project_name": "not the project",
                  "confirm_delete": "yes"}, follow_redirects=False,
        )
        assert wrong_name.status_code == 400
        blocked = owner.post(
            f"/p/{private_project}/delete",
            data={"csrf": "owner-csrf", "project_name": "Private synthetic project",
                  "confirm_delete": "yes"}, follow_redirects=False,
        )
        assert blocked.status_code == 400
    with secured_app["factory"]() as session:
        assert session.get(Project, private_project) is not None
        assert session.scalar(select(Job).where(
            Job.project_id == private_project, Job.status == "queued",
        )) is not None
