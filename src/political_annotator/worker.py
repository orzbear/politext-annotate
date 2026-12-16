"""Durable claims and conservative recovery for synchronous provider requests."""
from __future__ import annotations

import json
import time

from sqlalchemy import select, update

from political_annotator.db import Attempt, Item, Job, Project, Record, digest, uid
from political_annotator.exports import expire_export_artifacts, write_export
from political_annotator.privacy import normalize_provider_policy, redact_provider_request
from political_annotator.project_erasure import expire_project_data
from political_annotator.providers import ProviderError, generate
from political_annotator.retrieval import verify_retrieval_prediction
from political_annotator.services import rendered_request_hash
from political_annotator.study import parse_config, render, validate_values


class ProviderPolicyBlocked(Exception):
    """A project's current provider policy prevents this frozen request."""


def tick(factory, generate_fn=generate) -> bool:
    now = time.time()
    with factory.begin() as session:
        stale = list(session.scalars(select(Item).where(Item.status == "inflight", Item.lease_until < now).with_for_update(skip_locked=True)))
        for item in stale:
            job = session.get(Job, item.job_id)
            assert job
            item.status = "pending" if job.kind == "export" else "ambiguous"
            item.result = {"error": "Worker stopped during request; inspect provider activity before explicit retry"}
            session.execute(update(Attempt).where(Attempt.item_id == item.id, Attempt.status == "inflight")
                            .values(status="ambiguous", completed_at=now))
        item = session.scalar(select(Item).join(Job).where(Job.status.in_(["queued", "running"]), Item.status == "pending",
                              Item.available <= now).order_by(Item.created).with_for_update(skip_locked=True).limit(1))
        if item is None:
            # Resolve jobs whose last request was recovered as ambiguous.
            for job in session.scalars(select(Job).where(Job.status.in_(["queued", "running"]))):
                statuses = list(session.scalars(select(Item.status).where(Item.job_id == job.id)))
                if statuses and not any(s in {"pending", "inflight"} for s in statuses):
                    job.status = "completed" if all(s == "success" for s in statuses) else "needs_attention"
            return bool(stale)
        item_id, record_id, claim = item.id, item.record_id, uid()
        # Conditional update also protects the SQLite unit-test backend.
        claimed = session.execute(update(Item).where(Item.id == item.id, Item.status == "pending")
                                  .values(status="inflight", lease_until=now + 600, claim=claim, attempt_count=Item.attempt_count + 1))
        if claimed.rowcount != 1:
            return False
        session.refresh(item)
        job = session.get(Job, item.job_id)
        assert job
        job.status = "running"
        request_sha256 = None
        request_error = None
        policy_blocked = False
        retrieval_event = None
        provider_policy = None
        if job.kind in {"annotation", "drafting", "connection"}:
            project = session.get(Project, job.project_id)
            try:
                if not project:
                    raise ValueError
                provider_policy = normalize_provider_policy(
                    job.config.get("provider_policy", project.provider_policy)
                )
                current_policy = normalize_provider_policy(project.provider_policy)
                frozen_policy_hash = job.config.get("provider_policy_sha256", digest(provider_policy))
                if not current_policy["allow_external_provider"]:
                    request_error = "External provider submission is disabled by project policy"
                    policy_blocked = True
                elif digest(provider_policy) != frozen_policy_hash or digest(current_policy) != frozen_policy_hash:
                    request_error = "Project provider policy changed after this request was prepared"
                    policy_blocked = True
                elif not provider_policy["allow_external_provider"]:
                    request_error = "External provider submission is disabled by frozen project policy"
                    policy_blocked = True
            except (ValueError, TypeError):
                request_error = "Project provider policy is invalid; request blocked"
                policy_blocked = True
        if job.kind == "annotation" and not request_error:
            record = session.get(Record, item.record_id)
            assert record
            try:
                provenance = job.config.get("retrieval_provenance")
                if job.config.get("phase6_condition") == "retrieved_examples" and not provenance:
                    raise ValueError("Retrieved condition is missing its query provenance")
                if provenance:
                    retrieval_event = verify_retrieval_prediction(
                        session, job.project_id, provenance,
                        job.config["study"].get("examples", []),
                        selection_id=job.config.get("selection_id", ""),
                        record_ids=job.config.get("record_ids", []),
                    )
                request = redact_provider_request(render(
                    job.config["study"], record.text, record.metadata_json,
                    record.id, record.text_hash,
                ), provider_policy)
                request_sha256 = rendered_request_hash(job.config["provider"], request)
            except (ValueError, TypeError, KeyError, AttributeError):
                request_error = "Frozen retrieval or prompt configuration failed integrity checks"
                request = {"_configuration_error": request_error}
        else:
            request = job.config.get("request", {})
            if job.kind in {"drafting", "connection"} and provider_policy:
                request = redact_provider_request(request, provider_policy)
        attempt = Attempt(item_id=item.id, number=item.attempt_count, request=request)
        session.add(attempt)
        session.flush()
        attempt_id, kind, config = attempt.id, job.kind, job.config
    status, result, delay = "success", {}, 0
    try:
        if kind == "export":
            with factory() as session:
                current_job = session.get(Job, job.id)
                assert current_job
                result = write_export(session, current_job)
        else:
            if request_error:
                if policy_blocked:
                    raise ProviderPolicyBlocked(request_error)
                raise ValueError(request_error)
            if kind == "annotation":
                expected_hash = config.get("request_sha256_by_record", {}).get(record_id)
                if expected_hash and request_sha256 != expected_hash:
                    raise ValueError("Rendered request differs from its frozen hash")
            result = generate_fn(config["provider"], request)
            if result.get("refused"):
                status = "refused"
                result["values"] = None
            elif not result.get("complete"):
                status = "invalid"
                result["errors"] = {"_form": "Provider did not finish a complete structured response"}
            elif kind == "drafting":
                proposed = parse_config(result.get("values", {}).get("study_json", ""))
                proposed["example_ids"] = config["example_ids"]
                proposed["examples"] = []
                result["draft"] = proposed
            elif kind == "connection":
                if result.get("values") != {"ok": True}:
                    status = "invalid"
            else:
                raw_values = result.get("values")
                expected_fields = {field["key"] for field in config["study"]["fields"]}
                if isinstance(raw_values, dict) and set(raw_values) == expected_fields and all(
                    value is None for value in raw_values.values()
                ):
                    status = "abstained"
                    result["abstention_reason"] = "All schema fields were explicitly null"
                else:
                    values, errors = validate_values(config["study"], raw_values, record.text)
                    result["values"], result["errors"] = values, errors
                    if errors:
                        status = "invalid"
    except ProviderError as exc:
        status = "ambiguous" if exc.ambiguous else "api_failure"
        result = {"error": str(exc)}
        if exc.retryable and item.attempt_count < 3:
            status, delay = "pending", 30 * 2 ** (item.attempt_count - 1)
    except ProviderPolicyBlocked as exc:
        status = "failed"
        result = {"error": str(exc)}
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        status = "invalid"
        result = {**result, "error": "Invalid provider output or configuration", "error_type": type(exc).__name__}
    except Exception as exc:
        # Persist a safe diagnostic, never exception bodies or environment values.
        status = "failed" if kind == "export" else "ambiguous"
        result = {"error": "Worker operation failed", "error_type": type(exc).__name__}
    if kind == "annotation":
        result.update({
            "prompt_version": config.get("prompt_version"),
            "prompt_sha256": config.get("prompt_sha256"),
            "request_sha256": request_sha256,
        })
        if retrieval_event:
            result["retrieval_provenance"] = {
                "query_id": retrieval_event.id,
                "query_sha256": retrieval_event.sha256,
                "source_version_id": retrieval_event.source_version_id,
                "source_version_sha256": retrieval_event.source_version_sha256,
                "selected_items": retrieval_event.selected_items,
                "rendered_context": retrieval_event.rendered_context,
                "rendered_context_sha256": retrieval_event.rendered_context_sha256,
            }
    with factory.begin() as session:
        item = session.scalar(select(Item).where(Item.id == item_id).with_for_update())
        assert item
        if item.claim != claim or item.status != "inflight":
            return True
        item.status, item.result, item.available = status, result, time.time() + delay
        attempt = session.get(Attempt, attempt_id)
        assert attempt
        attempt.status, attempt.response, attempt.completed_at = status, result, time.time()
        job = session.scalar(select(Job).where(Job.id == item.job_id).with_for_update())
        assert job
        session.flush()
        statuses = list(session.scalars(select(Item.status).where(Item.job_id == job.id)))
        if not any(s in {"pending", "inflight"} for s in statuses):
            if job.status != "paused":
                job.status = "completed" if all(s == "success" for s in statuses) else "needs_attention"
                if kind == "export" and job.status == "completed":
                    result = {**result, "export_completed_at": time.time()}
        if kind != "annotation":
            job.result = result
    return True


def watch(factory) -> None:
    last_expiration_check = 0.0
    while True:
        now = time.time()
        if now - last_expiration_check >= 300:
            try:
                expire_export_artifacts(factory, now)
                expire_project_data(factory, now)
            except Exception as exc:
                print(json.dumps({"event": "retention_cleanup_error", "type": type(exc).__name__}), flush=True)
            last_expiration_check = now
        try:
            worked = tick(factory)
        except Exception as exc:
            print(json.dumps({"event": "worker_error", "type": type(exc).__name__}), flush=True)
            worked = False
        if not worked:
            time.sleep(2)
