from __future__ import annotations

import hashlib
import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from political_annotator.app import create_app
from political_annotator.db import (
    Attempt,
    Audit,
    Dataset,
    DatasetVersion,
    Item,
    Job,
    Login,
    Member,
    Project,
    Record,
    RetrievalQuery,
    RetrievalSource,
    RetrievalSourceVersion,
    Selection,
    Study,
    User,
    database,
    digest,
    migrate,
)
from political_annotator.presets import starter_config
from political_annotator.providers import ProviderError
from political_annotator.retrieval import verify_retrieval_query
from political_annotator.security import hash_password, token_digest
from political_annotator.services import plan_run
from political_annotator.worker import tick


@pytest.fixture
def worker_environment(tmp_path):
    secret = "worker-test-secret-with-at-least-32-characters"
    engine, factory = database(f"sqlite:///{tmp_path / 'worker.db'}")
    migrate(engine)
    token = "worker-test-session"
    with factory.begin() as session:
        user = User(username="worker-owner", password=hash_password("worker-password-123", 12), admin=True)
        session.add(user)
        session.flush()
        project = Project(name="Synthetic worker test", owner_id=user.id, draft=starter_config("blank"))
        session.add(project)
        session.flush()
        dataset = Dataset(project_id=project.id, name="Synthetic data")
        session.add(dataset)
        session.flush()
        version = DatasetVersion(dataset_id=dataset.id, number=1, manifest={"count": 1})
        session.add(version)
        session.flush()
        text = "Synthetic policy statement."
        record = Record(version_id=version.id, external_id="synthetic-1", text=text,
                        text_hash=hashlib.sha256(text.encode()).hexdigest(), position=0, metadata_json={})
        session.add(record)
        session.flush()
        config = starter_config("blank")
        study = Study(project_id=project.id, number=1, config=config, sha256=digest(config))
        session.add(study)
        selection = Selection(project_id=project.id, version_id=version.id, name="Synthetic annotation",
                              purpose="annotation", seed=1, record_ids=[record.id])
        session.add(selection)
        session.flush()
        job = plan_run(session, project.id, study, selection, {"provider": "openai", "model": "mock-model", "generation": {}})
        job.status = "queued"
        session.add(Login(user_id=user.id, token_hash=token_digest(token, secret), csrf="worker-test-csrf",
                          expires=time.time() + 3600))
        values = {"project_id": project.id, "job_id": job.id}
        session.flush()
        values["item_id"] = session.scalar(select(Item.id).where(Item.job_id == job.id))
    return {"factory": factory, "secret": secret, "token": token, **values}


def test_worker_claims_once_and_persists_attempt_request_and_response(worker_environment) -> None:
    factory = worker_environment["factory"]
    requests = []

    def complete(config, request):
        requests.append((config, request))
        return {"complete": True, "values": {"label": "category_b"}, "raw": {"synthetic": True}}

    assert tick(factory, complete) is True
    assert tick(factory, complete) is False
    with factory() as session:
        item = session.get(Item, worker_environment["item_id"])
        job = session.get(Job, worker_environment["job_id"])
        attempts = list(session.scalars(select(Attempt).where(Attempt.item_id == item.id).order_by(Attempt.number)))
        assert item and item.status == "success" and item.attempt_count == 1
        assert job and job.status == "completed"
        assert len(attempts) == 1 and attempts[0].status == "success"
        assert attempts[0].request == requests[0][1]
        assert attempts[0].response["values"] == {"label": "category_b"}


def test_worker_sends_only_redacted_messages_and_persists_the_same_request(worker_environment) -> None:
    factory = worker_environment["factory"]
    with factory.begin() as session:
        project = session.get(Project, worker_environment["project_id"])
        old_job = session.get(Job, worker_environment["job_id"])
        assert project and old_job
        old_job.status = "paused"
        project.provider_policy = {"allow_external_provider": True,
                                   "redaction_terms": ["Synthetic policy"]}
        study = session.get(Study, old_job.config["study_id"])
        selection = session.get(Selection, old_job.config["selection_id"])
        assert study and selection
        job = plan_run(session, project.id, study, selection,
                       {"provider": "openai", "model": "mock-model", "generation": {}})
        job.status = "queued"
        job_id = job.id

    sent = []
    def complete(_config, request):
        sent.append(request)
        assert "Synthetic policy" not in request["user"]
        assert "[REDACTED] statement." in request["user"]
        return {"complete": True, "values": {"label": "category_b"}}

    assert tick(factory, complete)
    with factory() as session:
        item = session.scalar(select(Item).where(Item.job_id == job_id))
        attempt = session.scalar(select(Attempt).where(Attempt.item_id == item.id))
        job = session.get(Job, job_id)
        assert item and attempt and job
        assert item.status == "success"
        assert attempt.request == sent[0]
        assert job.config["provider_policy_sha256"]


def test_worker_blocks_provider_submission_when_policy_is_disabled_or_changed(worker_environment) -> None:
    factory = worker_environment["factory"]
    with factory.begin() as session:
        project = session.get(Project, worker_environment["project_id"])
        assert project
        project.provider_policy = {"allow_external_provider": False, "redaction_terms": []}
    submitted = []

    assert tick(factory, lambda *_: submitted.append(True))
    assert submitted == []
    with factory() as session:
        item = session.get(Item, worker_environment["item_id"])
        job = session.get(Job, worker_environment["job_id"])
        assert item and job
        assert item.status == "failed"
        assert "disabled by project policy" in item.result["error"]
        assert job.status == "needs_attention"


def test_manager_can_disable_providers_and_save_private_redaction_terms(worker_environment) -> None:
    factory = worker_environment["factory"]
    client = TestClient(create_app(factory=factory, secret=worker_environment["secret"]))
    client.cookies.set("pta_session", worker_environment["token"])
    project_id = worker_environment["project_id"]

    page = client.get(f"/p/{project_id}?tab=privacy")
    assert page.status_code == 200
    assert "External provider and text redaction" in page.text
    saved = client.post(f"/p/{project_id}/privacy", data={
        "csrf": "worker-test-csrf", "redaction_terms": "Synthetic policy\nprivate name",
    }, follow_redirects=False)
    assert saved.status_code == 303
    with factory() as session:
        project = session.get(Project, project_id)
        assert project
        assert project.provider_policy == {
            "allow_external_provider": False,
            "redaction_terms": ["Synthetic policy", "private name"],
        }
        assert "Synthetic policy" not in str(session.scalars(select(Audit.detail).where(
            Audit.project_id == project_id,
            Audit.action == "project_provider_policy_saved",
        )).one())


def test_manager_can_explicitly_redact_existing_stored_data(worker_environment, tmp_path, monkeypatch):
    from pathlib import Path

    factory = worker_environment["factory"]
    project_id = worker_environment["project_id"]
    job_id = worker_environment["job_id"]
    item_id = worker_environment["item_id"]
    phrase = "Confidential Token"
    monkeypatch.setenv("PTA_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    with factory.begin() as session:
        project = session.get(Project, project_id)
        record = session.scalar(select(Record).join(DatasetVersion).join(Dataset)
                                .where(Dataset.project_id == project_id))
        study = session.scalar(select(Study).where(Study.project_id == project_id))
        job = session.get(Job, job_id)
        item = session.get(Item, item_id)
        assert project and record and study and job and item
        project.draft = {**project.draft, "system_prompt": phrase}
        record.metadata_json = {"source": phrase}
        study.config = {**study.config, "system_prompt": phrase}
        job.config = {**job.config, "study": {**study.config}, "private": phrase}
        item.result = {"raw": phrase}
        session.add(Attempt(item_id=item_id, number=1, request={"user": phrase},
                            response={"raw": phrase}, status="success"))
        source = RetrievalSource(project_id=project_id, name="privacy-test")
        session.add(source)
        session.flush()
        source_version = RetrievalSourceVersion(source_id=source.id, number=1,
                                                manifest={}, sha256=digest({}))
        session.add(source_version)
        session.flush()
        event_values = {
            "project_id": project_id, "source_version_id": source_version.id,
            "source_version_sha256": source_version.sha256, "actor_id": None,
            "target_record_id": "", "target_text_sha256": "", "query": phrase,
            "method": "lexical", "parameters": {}, "selected_items": [], "ranking": [],
            "rendered_context": phrase,
            "rendered_context_sha256": __import__("hashlib").sha256(phrase.encode()).hexdigest(),
        }
        session.add(RetrievalQuery(**event_values, sha256=digest(event_values)))

    artifact_dir = Path(tmp_path / "artifacts" / job_id)
    artifact_dir.mkdir(parents=True)
    (artifact_dir / "private.txt").write_text(phrase, encoding="utf-8")
    client = TestClient(create_app(factory=factory, secret=worker_environment["secret"]))
    client.cookies.set("pta_session", worker_environment["token"])

    # The active job prevents any partial redaction or file deletion.
    blocked = client.post(f"/p/{project_id}/privacy", data={
        "csrf": "worker-test-csrf", "action": "apply_stored_redactions",
        "redaction_terms": phrase, "confirm_project_name": "Synthetic worker test",
    }, follow_redirects=False)
    assert blocked.status_code == 400
    assert (artifact_dir / "private.txt").exists()

    with factory.begin() as session:
        session.get(Job, job_id).status = "paused"
    rejected = client.post(f"/p/{project_id}/privacy", data={
        "csrf": "worker-test-csrf", "action": "apply_stored_redactions",
        "redaction_terms": phrase, "confirm_project_name": "wrong name",
    }, follow_redirects=False)
    assert rejected.status_code == 400
    assert (artifact_dir / "private.txt").exists()

    applied = client.post(f"/p/{project_id}/privacy", data={
        "csrf": "worker-test-csrf", "action": "apply_stored_redactions",
        "redaction_terms": phrase, "confirm_project_name": "Synthetic worker test",
    }, follow_redirects=False)
    assert applied.status_code == 303
    assert not artifact_dir.exists()
    with factory() as session:
        project = session.get(Project, project_id)
        record = session.get(Record, record.id)
        study = session.get(Study, study.id)
        job = session.get(Job, job_id)
        item = session.get(Item, item_id)
        attempt = session.scalar(select(Attempt).where(Attempt.item_id == item_id))
        event = session.scalar(select(RetrievalQuery).where(
            RetrievalQuery.project_id == project_id))
        assert project and record and study and job and item and attempt and event
        serialized = str((project.draft, record.metadata_json, study.config, job.config,
                          job.result, item.result, attempt.request, attempt.response,
                          event.query, event.rendered_context))
        assert phrase.casefold() not in serialized.casefold()
        assert "[REDACTED]" in project.draft["system_prompt"]
        assert "[REDACTED]" in record.metadata_json["source"]
        assert "[REDACTED]" in study.config["system_prompt"]
        assert "[REDACTED]" in job.config["private"]
        assert "[REDACTED]" in item.result["raw"]
        assert "[REDACTED]" in attempt.request["user"]
        assert "[REDACTED]" in attempt.response["raw"]
        assert "[REDACTED]" in event.query and "[REDACTED]" in event.rendered_context
        assert job.status == "redacted"
        assert verify_retrieval_query(event)
        audit_row = session.scalar(select(Audit).where(
            Audit.action == "project_stored_data_redacted", Audit.project_id == project_id))
        assert audit_row and phrase not in str(audit_row.detail)


def test_project_annotator_cannot_read_or_change_provider_privacy_policy(worker_environment) -> None:
    factory = worker_environment["factory"]
    annotator_token = "privacy-annotator-session"
    with factory.begin() as session:
        user = User(username="privacy-annotator", password="test-password")
        session.add(user)
        session.flush()
        session.add(Member(project_id=worker_environment["project_id"], user_id=user.id,
                           role="annotator"))
        session.add(Login(user_id=user.id, token_hash=token_digest(annotator_token,
                                                                   worker_environment["secret"]),
                          csrf="privacy-annotator-csrf", expires=time.time() + 3600))
    client = TestClient(create_app(factory=factory, secret=worker_environment["secret"]))
    client.cookies.set("pta_session", annotator_token)

    response = client.get(
        f"/p/{worker_environment['project_id']}?tab=privacy", follow_redirects=False,
    )
    blocked = client.post(
        f"/p/{worker_environment['project_id']}/privacy",
        data={"csrf": "privacy-annotator-csrf", "redaction_terms": "private"},
    )

    assert response.status_code == 303
    assert blocked.status_code == 403


def test_malformed_structured_output_is_invalid_and_visible(worker_environment) -> None:
    factory = worker_environment["factory"]
    assert tick(factory, lambda *_: {"complete": True, "values": None, "raw": {"synthetic": "malformed"}})
    with factory() as session:
        item = session.get(Item, worker_environment["item_id"])
        job = session.get(Job, worker_environment["job_id"])
        assert item and item.status == "invalid"
        assert item.result["errors"] == {"_form": "Expected an object"}
        assert job and job.status == "needs_attention"

    app = create_app(factory=factory, secret=worker_environment["secret"])
    with TestClient(app) as client:
        client.cookies.set("pta_session", worker_environment["token"])
        detail = client.get(f"/p/{worker_environment['project_id']}/items/{worker_environment['item_id']}")
        assert detail.status_code == 200
        assert "invalid" in detail.text
        assert "Expected an object" in detail.text


@pytest.mark.parametrize(
    ("provider_result", "expected_status", "expected_label"),
    [
        ({"complete": True, "refused": True, "refusal_reason": "Synthetic refusal", "values": None},
         "refused", "Provider refusal"),
        ({"complete": True, "values": {"label": None}}, "abstained", "Model abstention"),
    ],
    ids=["refused", "abstained"],
)
def test_refusal_and_abstention_are_distinct_and_inspectable(
    worker_environment, provider_result, expected_status, expected_label
) -> None:
    factory = worker_environment["factory"]
    assert tick(factory, lambda *_: dict(provider_result))
    with factory() as session:
        item = session.get(Item, worker_environment["item_id"])
        attempt = session.scalar(select(Attempt).where(Attempt.item_id == worker_environment["item_id"]))
        assert item and item.status == expected_status
        assert item.result["prompt_version"]
        assert item.result["request_sha256"]
        assert attempt and attempt.status == expected_status

    app = create_app(factory=factory, secret=worker_environment["secret"])
    with TestClient(app) as client:
        client.cookies.set("pta_session", worker_environment["token"])
        detail = client.get(
            f"/p/{worker_environment['project_id']}/items/{worker_environment['item_id']}"
        )
        assert detail.status_code == 200
        assert expected_label in detail.text
        if expected_status == "refused":
            assert "Synthetic refusal" in detail.text
        else:
            assert "All schema fields were explicitly null" in detail.text


def test_worker_rejects_a_changed_rendered_request_before_provider_call(worker_environment) -> None:
    factory = worker_environment["factory"]
    with factory.begin() as session:
        job = session.get(Job, worker_environment["job_id"])
        assert job
        config = dict(job.config)
        item = session.get(Item, worker_environment["item_id"])
        assert item and item.record_id
        config["request_sha256_by_record"] = {item.record_id: "0" * 64}
        job.config = config
    provider_calls = []

    def should_not_call_provider(*args):
        provider_calls.append(args)
        return {"complete": True, "values": {"label": "category_b"}}

    assert tick(factory, should_not_call_provider)
    assert provider_calls == []
    with factory() as session:
        item = session.get(Item, worker_environment["item_id"])
        attempt = session.scalar(select(Attempt).where(Attempt.item_id == worker_environment["item_id"]))
        assert item and item.status == "invalid"
        assert item.result["error_type"] == "ValueError"
        assert item.result["request_sha256"] != "0" * 64
        assert attempt and attempt.status == "invalid"
        assert attempt.response["request_sha256"] == item.result["request_sha256"]


def test_worker_retries_transient_failure_after_backoff(worker_environment) -> None:
    factory = worker_environment["factory"]
    calls = 0

    def retry_then_complete(_config, _request):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ProviderError("Provider HTTP 429", retryable=True)
        return {"complete": True, "values": {"label": "category_b"}}

    assert tick(factory, retry_then_complete) is True
    with factory.begin() as session:
        item = session.get(Item, worker_environment["item_id"])
        assert item and item.status == "pending" and item.attempt_count == 1
        assert item.available > time.time()
        item.available = 0
    assert tick(factory, retry_then_complete) is True
    with factory() as session:
        item = session.get(Item, worker_environment["item_id"])
        attempts = list(session.scalars(select(Attempt).where(Attempt.item_id == item.id).order_by(Attempt.number)))
        assert item and item.status == "success" and item.attempt_count == 2
        assert [attempt.number for attempt in attempts] == [1, 2]


def test_worker_ambiguous_outcome_requires_explicit_acknowledged_retry(worker_environment) -> None:
    factory = worker_environment["factory"]
    assert tick(factory, lambda *_: (_ for _ in ()).throw(ProviderError("Network outcome unknown", ambiguous=True)))
    with factory() as session:
        item = session.get(Item, worker_environment["item_id"])
        job = session.get(Job, worker_environment["job_id"])
        attempt = session.scalar(select(Attempt).where(Attempt.item_id == item.id))
        assert item and item.status == "ambiguous"
        assert job and job.status == "needs_attention"
        assert attempt and attempt.status == "ambiguous"
        assert "unknown" in attempt.response["error"]
    assert tick(factory, lambda *_: pytest.fail("Ambiguous item must not retry automatically")) is False

    app = create_app(factory=factory, secret=worker_environment["secret"])
    with TestClient(app) as client:
        client.cookies.set("pta_session", worker_environment["token"])
        action = f"/p/{worker_environment['project_id']}/jobs/{worker_environment['job_id']}/action"
        rejected = client.post(action, data={"csrf": "worker-test-csrf", "action": "retry"})
        assert rejected.status_code == 400
        accepted = client.post(action, data={"csrf": "worker-test-csrf", "action": "retry", "acknowledge": "yes"},
                               follow_redirects=False)
        assert accepted.status_code == 303
    assert tick(factory, lambda *_: {"complete": True, "values": {"label": "category_b"}})
    with factory() as session:
        item = session.get(Item, worker_environment["item_id"])
        assert item and item.status == "success" and item.attempt_count == 2


def test_worker_recovers_expired_lease_as_ambiguous(worker_environment) -> None:
    factory = worker_environment["factory"]
    with factory.begin() as session:
        item = session.get(Item, worker_environment["item_id"])
        assert item
        item.status, item.lease_until, item.claim, item.attempt_count = "inflight", time.time() - 1, "stale-claim", 1
        session.add(Attempt(item_id=item.id, number=1, request={"synthetic": True}, status="inflight"))

    assert tick(factory, lambda *_: pytest.fail("Expired in-flight call must not be silently replayed")) is True
    with factory() as session:
        item = session.get(Item, worker_environment["item_id"])
        job = session.get(Job, worker_environment["job_id"])
        attempt = session.scalar(select(Attempt).where(Attempt.item_id == item.id))
        assert item and item.status == "ambiguous"
        assert job and job.status == "needs_attention"
        assert attempt and attempt.status == "ambiguous"


def test_pause_resume_controls_worker_claims(worker_environment) -> None:
    factory = worker_environment["factory"]
    app = create_app(factory=factory, secret=worker_environment["secret"])
    action = f"/p/{worker_environment['project_id']}/jobs/{worker_environment['job_id']}/action"
    with TestClient(app) as client:
        client.cookies.set("pta_session", worker_environment["token"])
        paused = client.post(action, data={"csrf": "worker-test-csrf", "action": "pause"}, follow_redirects=False)
        assert paused.status_code == 303
        assert tick(factory, lambda *_: pytest.fail("Paused job must not be claimed")) is False
        resumed = client.post(action, data={"csrf": "worker-test-csrf", "action": "resume"}, follow_redirects=False)
        assert resumed.status_code == 303
    assert tick(factory, lambda *_: {"complete": True, "values": {"label": "category_b"}}) is True


def test_job_items_are_paginated_and_alternative_model_is_preview_only(worker_environment) -> None:
    factory = worker_environment["factory"]
    app = create_app(factory=factory, secret=worker_environment["secret"])
    project_id, job_id = worker_environment["project_id"], worker_environment["job_id"]
    with factory.begin() as session:
        source = session.get(Job, job_id)
        assert source
        source_config = dict(source.config)
        session.add_all(Item(job_id=job_id, record_id=None) for _ in range(26))

    with TestClient(app) as client:
        client.cookies.set("pta_session", worker_environment["token"])
        first = client.get(f"/p/{project_id}/jobs/{job_id}?page_number=1&page_size=25")
        assert first.status_code == 200
        assert "Items 1 to 25 of 27" in first.text
        assert "pending: 27" in first.text
        assert "data-auto-refresh=\"10\"" in first.text
        second = client.get(f"/p/{project_id}/jobs/{job_id}?page_number=2&page_size=25")
        assert second.status_code == 200
        assert "Items 26 to 27 of 27" in second.text
        assert "Previous page" in second.text
        assert client.get(f"/p/{project_id}/jobs/{job_id}?page_size=7").status_code == 400

        alternative = client.post(
            f"/p/{project_id}/jobs/{job_id}/alternative-model",
            data={"csrf": "worker-test-csrf", "provider": "openai", "model": "mock-alternative-model",
                  "generation": json.dumps(source_config["provider"]["generation"])},
            follow_redirects=False,
        )
        assert alternative.status_code == 303
        alternative_id = alternative.headers["location"].rsplit("/", 1)[-1]
        same_model = client.post(
            f"/p/{project_id}/jobs/{job_id}/alternative-model",
            data={"csrf": "worker-test-csrf", "provider": "openai", "model": "mock-model",
                  "generation": json.dumps(source_config["provider"]["generation"])},
        )
        assert same_model.status_code == 400
        with factory.begin() as session:
            selection = session.get(Selection, source_config["selection_id"])
            assert selection
            selection.purpose = "heldout"
        heldout_model = client.post(
            f"/p/{project_id}/jobs/{job_id}/alternative-model",
            data={"csrf": "worker-test-csrf", "provider": "openai", "model": "another-model",
                  "generation": json.dumps(source_config["provider"]["generation"])},
        )
        assert heldout_model.status_code == 400
        with factory.begin() as session:
            selection = session.get(Selection, source_config["selection_id"])
            assert selection
            selection.purpose = "annotation"

    with factory() as session:
        original = session.get(Job, job_id)
        alternate = session.get(Job, alternative_id)
        assert original and original.config == source_config
        assert alternate and alternate.status == "preview"
        assert alternate.config["alternative_model_of"] == job_id
        assert alternate.config["provider"]["model"] == "mock-alternative-model"
        assert alternate.config["provider"]["generation"] == source_config["provider"]["generation"]
        assert alternate.config["record_ids"] == source_config["record_ids"]
        assert alternate.config["study_sha256"] == source_config["study_sha256"]
        assert all(item.status == "pending" for item in session.scalars(
            select(Item).where(Item.job_id == alternative_id)
        ))
