from __future__ import annotations

from datetime import datetime

from fastapi.testclient import TestClient

from political_annotator.app import create_app
from political_annotator.db import Login, Project, User, database, migrate
from political_annotator.ingest import MAX_UPLOAD
from political_annotator.security import hash_password, token_digest
from political_annotator.study import DEFAULT


def test_oversized_upload_returns_error_page_instead_of_detached_instance_error(tmp_path) -> None:
    secret = "test-secret-with-at-least-32-characters"
    engine, factory = database(f"sqlite:///{tmp_path / 'app.db'}")
    migrate(engine)
    session_token = "test-session-token"
    with factory.begin() as session:
        user = User(username="owner", password=hash_password("password123456", 12), admin=True)
        session.add(user)
        session.flush()
        session.add(Login(user_id=user.id, token_hash=token_digest(session_token, secret),
                          csrf="test-csrf", expires=datetime.now().timestamp() + 3600))
        session.add(Project(name="Upload test", owner_id=user.id, draft=DEFAULT))
        session.flush()
        project_id = session.query(Project).one().id

    app = create_app(factory=factory, secret=secret)
    with TestClient(app) as client:
        response = client.post(
            f"/p/{project_id}/import/preview",
            cookies={"pta_session": session_token},
            data={"csrf": "test-csrf"},
            files={"files": ("large.csv", b"x" * (MAX_UPLOAD + 1), "text/csv")},
        )

    assert response.status_code == 400
    assert "Maximum upload is 20 MiB per file" in response.text
