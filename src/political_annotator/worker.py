"""Durable claims and conservative recovery for synchronous provider requests."""
from __future__ import annotations

import json
import time

from sqlalchemy import select, update

from political_annotator.db import Attempt, Item, Job, Record, uid
from political_annotator.exports import write_export
from political_annotator.providers import ProviderError, generate
from political_annotator.services import rendered_request_hash
from political_annotator.study import parse_config, render, validate_values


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
        if job.kind == "annotation":
            record = session.get(Record, item.record_id)
            assert record
            request = render(job.config["study"], record.text, record.metadata_json,
                             record.id, record.text_hash)
            request_sha256 = rendered_request_hash(job.config["provider"], request)
        else:
            request = job.config.get("request", {})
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
        if kind != "annotation":
            job.result = result
    return True


def watch(factory) -> None:
    while True:
        try:
            worked = tick(factory)
        except Exception as exc:
            print(json.dumps({"event": "worker_error", "type": type(exc).__name__}), flush=True)
            worked = False
        if not worked:
            time.sleep(2)
