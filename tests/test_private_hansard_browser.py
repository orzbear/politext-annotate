"""Opt-in Chromium acceptance of the local private 1,000-record rehearsal file.

Run with PTA_PRIVATE_REHEARSAL_CSV pointing to the ignored local CSV. The app
uses an isolated SQLite database; the test never starts the annotation worker.
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import sync_playwright
from sqlalchemy import select

from political_annotator.app import create_app
from political_annotator.db import (
    Dataset,
    DatasetVersion,
    Job,
    Project,
    Record,
    Selection,
    Study,
    User,
    database,
    migrate,
)
from political_annotator.presets import starter_config
from political_annotator.security import hash_password

SAMPLE = os.environ.get("PTA_PRIVATE_REHEARSAL_CSV")
pytestmark = pytest.mark.skipif(not SAMPLE, reason="set PTA_PRIVATE_REHEARSAL_CSV to opt in to the local Hansard sample")


def _save_study(page, config: dict) -> None:
    page.goto(page.url.split("?", 1)[0] + "?tab=study")
    page.get_by_text("Import or edit configuration as JSON/YAML").click()
    page.locator("#study-json").fill(json.dumps(config))
    page.get_by_role("button", name="Save draft").click()
    page.get_by_role("button", name="Publish saved draft").click()
    page.locator("p").filter(has_text=config["name"]).first.wait_for()


def test_private_hansard_sample_imports_and_research_setup_stays_local(tmp_path, monkeypatch) -> None:
    sample_path = Path(SAMPLE or "").resolve(strict=True)
    assert sample_path.is_file() and sample_path.stat().st_size < 20 * 1024 * 1024

    secret = "private-rehearsal-test-secret-long-enough-123"
    engine, factory = database(f"sqlite:///{tmp_path / 'private-rehearsal.db'}")
    migrate(engine)
    with factory.begin() as session:
        user = User(
            username="private-rehearsal-owner",
            password=hash_password("private-rehearsal-password-123", 12),
            admin=True,
        )
        session.add(user)
        session.flush()

    monkeypatch.setenv("PTA_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    app = create_app(factory=factory, secret=secret)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}/login")
            page.get_by_label("Username").fill("private-rehearsal-owner")
            page.get_by_label("Password").fill("private-rehearsal-password-123")
            page.get_by_role("button", name="Sign in").click()
            page.get_by_role("heading", name="Projects").wait_for()

            page.get_by_label("Project name").fill("Private Hansard rehearsal")
            page.get_by_label("Starting workflow").select_option("blank")
            page.get_by_role("button", name="Create project").click()
            page.get_by_role("heading", name="Private Hansard rehearsal").wait_for()
            project_id = page.url.rstrip("/").split("/")[-1]

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=data")
            page.locator('input[type="file"]').set_input_files(str(sample_path))
            page.get_by_role("button", name="Preview and map fields").click()
            page.get_by_role("heading", name="Map your data").wait_for()
            page.get_by_label("New dataset name").fill("Private Hansard rehearsal sample")
            page.get_by_label("Text column").select_option("text")
            page.get_by_label("Identifier column").select_option("external_id")
            metadata = page.locator("fieldset").filter(has=page.get_by_text("Metadata columns to preserve"))
            for checkbox in metadata.locator('input[type="checkbox"]').all():
                if checkbox.is_checked():
                    checkbox.uncheck()
            for key in ("speech_date", "chamber", "word_count"):
                metadata.get_by_label(key).check()
            page.get_by_role("button", name="Validate and import").click()
            page.get_by_role("link", name="Private Hansard rehearsal sample").wait_for()

            with factory.begin() as session:
                project = session.get(Project, project_id)
                dataset = session.scalar(select(Dataset).where(Dataset.project_id == project_id))
                assert project and dataset
                version = session.scalar(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id))
                assert version and version.manifest["count"] == 1000
                records = list(session.scalars(select(Record).where(Record.version_id == version.id).order_by(Record.position)))
                assert len(records) == 1000 and len({r.external_id for r in records}) == 1000
                assert all(r.text.strip() for r in records)
                version_id = version.id

            for name, purpose, seed in (("Development", "development", 1401), ("Held-out", "heldout", 1402)):
                page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=data")
                form = page.locator(f"form[action='/p/{project_id}/selections']")
                form.get_by_label("Name").fill(name)
                form.locator("select[name=version_id]").select_option(value=version_id)
                form.locator("select[name=purpose]").select_option(purpose)
                form.get_by_label("Count").fill("30")
                form.get_by_label("Seed").fill(str(seed))
                form.get_by_role("button", name="Create selection").click()

            policy = starter_config("blank")
            policy.update(
                name="Policy-domain workflow check",
                question="Which broad policy domain is most central to this speech?",
                instructions="Use the published definitions and evidence in the speech only.",
                decision_rules="Select the most central supported domain; do not infer unstated policy positions.",
            )
            for choice, code, definition in zip(
                policy["fields"][0]["choices"],
                ("health", "economy"),
                ("Public health and health services.", "Economic activity, employment, and taxation."),
                strict=True,
            ):
                choice.update(code=code, label=code.title(), definition=definition,
                              include=definition, exclude="Do not use when another domain is more central.",
                              examples="Workflow-check definition; review against the full codebook before research use.")
            _save_study(page, policy)

            hostility = starter_config("evidence")
            hostility.update(
                name="Partisan-hostility workflow check",
                question="Does the speech express targeted hostility, and what exact passage supports the decision?",
                instructions="Distinguish targeted hostility from ordinary policy disagreement and unendorsed quotation.",
                decision_rules="Use only the speech text; select an exact evidence span when the decision is yes.",
            )
            hostility["fields"][0].update(
                key="hostility_present", label="Targeted hostility present",
                help="Code targeted negative rhetoric toward an identifiable target.",
            )
            hostility["fields"][1].update(
                key="evidence_span", label="Evidence span",
                help="Select the exact passage supporting a positive decision.",
                visible_when={"field": "hostility_present", "equals": True},
            )
            hostility["fields"].append({
                "key": "target_relationship", "label": "Target relationship", "type": "single_choice",
                "required": False, "help": "Classify the target's partisan relationship when identifiable.",
                "choices": [
                    {"code": "opposing_partisan", "label": "Opposing partisan", "definition": "Clearly opposing partisan actor or bloc.", "include": "The text identifies the opposing partisan target.", "exclude": "Do not infer partisan alignment from criticism alone.", "examples": "A clearly named opposing party."},
                    {"code": "other_target", "label": "Other target", "definition": "A political or non-political target not established as an opposing partisan.", "include": "The target is identifiable but not clearly an opposing partisan.", "exclude": "Do not infer a target when none is identifiable.", "examples": "A policy, institution, or non-aligned actor."},
                    {"code": "uncertain", "label": "Uncertain", "definition": "The relationship cannot be determined from the text.", "include": "Use when available evidence is insufficient.", "exclude": "Do not use when the relationship is explicit.", "examples": "Ambiguous partisan alignment."},
                ],
            })
            _save_study(page, hostility)

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=prompts")
            page.get_by_role("button", name="Save prompts").click()
            with factory() as session:
                assert len(list(session.scalars(select(Study).where(Study.project_id == project_id)))) == 2
                assert len(list(session.scalars(select(Selection).where(Selection.project_id == project_id)))) == 2
                dataset_records = list(session.scalars(select(Record).where(Record.version_id == version_id)))
                dev = session.scalar(select(Selection).where(Selection.project_id == project_id, Selection.purpose == "development"))
                heldout = session.scalar(select(Selection).where(Selection.project_id == project_id, Selection.purpose == "heldout"))
                assert dev and heldout and len(dev.record_ids) == len(heldout.record_ids) == 30
                assert set(dev.record_ids).isdisjoint(heldout.record_ids)
                hashes = {r.id: r.text_hash for r in dataset_records}
                assert {hashes[x] for x in dev.record_ids}.isdisjoint(hashes[x] for x in heldout.record_ids)
                preview_record_id = dev.record_ids[0]
                heldout_record_id = heldout.record_ids[0]
                assert all(r.project_id == project_id for r in session.scalars(select(Job).where(Job.project_id == project_id)))

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=prompts")
            page.set_default_timeout(7000)
            preview = page.locator(f"form[action='/p/{project_id}/prompt-preview']")
            preview.get_by_label("Record ID").fill(preview_record_id)
            with page.expect_response(lambda response: "/prompt-preview" in response.url) as preview_response:
                preview.get_by_role("button", name="Render preview").click()
            response_status = preview_response.value.status
            heading = page.locator("main h1").first.text_content() or "missing"
            error_detail = page.locator("[role=alert]").first.text_content() if page.locator("[role=alert]").count() else ""
            assert response_status == 200 and heading == "Rendered prompt preview", (
                f"Prompt preview did not render (HTTP {response_status}, page heading {heading[:80]!r}, "
                f"error {error_detail[:120]!r})"
            )
            has_hostility_field = page.locator("main pre").evaluate_all(
                "elements => elements.some(element => element.textContent.includes('hostility_present'))"
            )
            assert has_hostility_field, "Rendered prompt preview omitted the hostility field schema."

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=prompts")
            preview = page.locator(f"form[action='/p/{project_id}/prompt-preview']")
            preview.get_by_label("Record ID").fill(heldout_record_id)
            with page.expect_response(lambda response: "/prompt-preview" in response.url) as heldout_response:
                preview.get_by_role("button", name="Render preview").click()
            assert heldout_response.value.status == 400
            assert "Held-out texts" in page.locator("[role=alert]").inner_text()

            with factory() as session:
                assert [job.kind for job in session.scalars(select(Job).where(Job.project_id == project_id))] == ["import"]
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        engine.dispose()
