from __future__ import annotations

import hashlib
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from political_annotator.app import create_app
from political_annotator.db import (
    Attempt,
    Dataset,
    DatasetVersion,
    Item,
    Job,
    Login,
    Project,
    Record,
    Selection,
    Study,
    User,
    database,
    digest,
    migrate,
)
from political_annotator.presets import starter_config
from political_annotator.providers import ProviderError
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
