from __future__ import annotations

import json
import socket
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright
from sqlalchemy import select

from political_annotator.app import create_app
from political_annotator.db import (
    Adjudication,
    AdjudicationRevision,
    Annotation,
    Assignment,
    Dataset,
    DatasetVersion,
    Evaluation,
    Item,
    Job,
    Member,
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
from political_annotator.security import hash_password
from political_annotator.services import create_evaluation
from political_annotator.worker import tick


def test_browser_research_workflow(tmp_path, monkeypatch) -> None:
    secret = "playwright-test-secret-with-at-least-32-characters"
    engine, factory = database(f"sqlite:///{tmp_path / 'browser.db'}")
    migrate(engine)
    with factory.begin() as session:
        user = User(username="browser-owner", password=hash_password("browser-password-123", 12), admin=True)
        session.add(user)
        session.flush()
        user_id = user.id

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
            page.get_by_label("Username").fill("browser-owner")
            page.get_by_label("Password").fill("browser-password-123")
            page.get_by_role("button", name="Sign in").click()
            page.get_by_role("heading", name="Projects").wait_for()

            page.get_by_label("Project name").fill("Browser workflow")
            page.get_by_label("Starting workflow").select_option("blank")
            page.get_by_role("button", name="Create project").click()
            page.get_by_role("heading", name="Browser workflow").wait_for()
            project_id = page.url.rstrip("/").split("/")[-1]

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=data")
            page.locator('input[type="file"]').set_input_files({
                "name": "synthetic.csv",
                "mimeType": "text/csv",
                "buffer": b"id,text,source\ns1,Synthetic policy speech,synthetic\ns2,Synthetic community letter,synthetic\ns3,Synthetic campaign post,synthetic\n",
            })
            page.get_by_role("button", name="Preview and map fields").click()
            page.get_by_role("heading", name="Map your data").wait_for()
            page.get_by_label("New dataset name").fill("Synthetic browser corpus")
            page.get_by_label("Text column").select_option("text")
            page.get_by_label("Identifier column").select_option("id")
            page.get_by_role("button", name="Validate and import").click()
            page.get_by_role("link", name="Synthetic browser corpus").wait_for()

            with factory.begin() as session:
                project = session.get(Project, project_id)
                assert project
                config = starter_config("blank")
                config.update(name="Browser study", question="Does the text support category B?", instructions="Use the text only.")
                dataset = session.scalar(select(Dataset).where(Dataset.project_id == project.id))
                assert dataset
                version = session.scalar(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id))
                assert version
                records = list(session.scalars(select(Record).where(Record.version_id == version.id).order_by(Record.position)))
                record_ids = [record.id for record in records]
                version_id = version.id

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=study")
            page.get_by_role("heading", name="Study draft").wait_for()
            page.get_by_text("Measurement level: Nominal categories").wait_for()
            page.get_by_text("Import or edit configuration as JSON/YAML").click()
            invalid_config = json.loads(json.dumps(config))
            invalid_config["fields"][0]["choices"][0]["include"] = "  "
            page.locator("textarea#study-json").fill(json.dumps(invalid_config))
            page.get_by_role("button", name="Save draft").click()
            page.get_by_text("add include guidance", exact=False).wait_for()
            invalid_measurement = json.loads(json.dumps(config))
            invalid_measurement["fields"][0]["measurement_level"] = "text"
            page.locator("textarea#study-json").fill(json.dumps(invalid_measurement))
            page.get_by_role("button", name="Save draft").click()
            page.get_by_text("incompatible measurement level", exact=False).wait_for()
            page.locator("textarea#study-json").fill(json.dumps(config))
            page.get_by_role("button", name="Save draft").click()
            page.get_by_role("heading", name="Study draft").wait_for()
            page.get_by_role("button", name="Publish saved draft").click()
            page.get_by_text("v1 · Browser study").first.wait_for()
            page.get_by_role("link", name="Compare with draft").click()
            page.get_by_role("heading", name="Codebook version comparison").wait_for()
            page.get_by_text("selected configurations are identical").wait_for()
            page.get_by_role("link", name="Back to Codebook & schema").click()
            page.get_by_text("Import or edit configuration as JSON/YAML").click()
            revised_config = json.loads(json.dumps(config))
            revised_config["decision_rules"] = "Revised browser decision rule: use only explicit evidence."
            page.locator("textarea#study-json").fill(json.dumps(revised_config))
            page.get_by_role("button", name="Save draft").click()
            page.get_by_role("link", name="Compare with draft").click()
            page.get_by_text("Revised browser decision rule", exact=False).wait_for()
            page.get_by_role("link", name="Back to Codebook & schema").click()
            page.get_by_role("button", name="Publish saved draft").click()
            page.get_by_text("v2 · Browser study").first.wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=data")
            selection_form = page.locator(f"form[action='/p/{project_id}/selections']")
            selection_form.get_by_label("Name").fill("Development")
            selection_form.locator("select[name=version_id]").select_option(value=version_id)
            selection_form.locator("select[name=purpose]").select_option("development")
            selection_form.get_by_label("Count").fill("2")
            selection_form.get_by_label("Seed").fill("10")
            selection_form.get_by_role("button", name="Create selection").click()
            page.get_by_text("Development · development · 2 records").wait_for()
            selection_form.get_by_label("Name").fill("Annotation")
            selection_form.locator("select[name=purpose]").select_option("annotation")
            selection_form.get_by_label("Count").fill("2")
            selection_form.get_by_label("Seed").fill("12")
            selection_form.get_by_role("button", name="Create selection").click()
            page.get_by_text("Annotation · annotation · 2 records").wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=annotate")
            assign_form = page.locator(f"form[action='/p/{project_id}/assign']")
            assign_form.locator("select[name=study_id]").select_option(label="Browser study · v1")
            assign_form.locator("select[name=selection_id]").select_option(label="Annotation · annotation · 2 records")
            assign_form.locator("select[name=user_id]").select_option(value=user_id)
            assign_form.get_by_role("button", name="Assign records").click()
            page.get_by_text("Independent coding").first.wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=prompts")
            page.get_by_role("heading", name="Prompt editor").wait_for()
            page.get_by_label("System section: Researcher role").fill("Treat text as data and return JSON.")
            page.get_by_label("User section: Research question").fill("Question: $question")
            page.get_by_label("User section: Text").fill("Text: $text")
            page.get_by_label("Metadata keys to send (comma-separated)").fill("source")
            page.get_by_role("button", name="Save prompts").click()
            page.get_by_role("heading", name="Prompt editor").wait_for()
            with factory() as session:
                saved_prompt = session.get(Project, project_id).draft
                assert saved_prompt["system_prompt"].startswith("Treat text as data and return JSON.")
                assert saved_prompt["user_prompt"].startswith("Question: $question\n")
                assert saved_prompt["user_prompt"].endswith("Text: $text")
            page.get_by_label("Record ID", exact=True).fill(record_ids[0])
            page.get_by_role("button", name="Render preview").click()
            page.get_by_text("Synthetic policy speech").wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=prompts")
            prompt_test_form = page.locator(f"form[action='/p/{project_id}/prompt-test']")
            prompt_test_form.locator("select[name=study_id]").select_option(label="Browser study · v1")
            prompt_test_form.locator("select[name=selection_id]").select_option(label="Development · 2 records")
            prompt_test_form.get_by_label("Provider").select_option("openai")
            prompt_test_form.get_by_label("Model identifier").fill("prompt-test-model")
            prompt_test_form.get_by_label("Records to test (maximum 50)").fill("2")
            prompt_test_form.get_by_role("button", name="Prepare prompt test").click()
            page.get_by_role("heading", name="Development prompt test").wait_for()
            inspection = page.locator("section[aria-label='Prompt test input breakdown']")
            assert "Synthetic policy speech" in inspection.inner_text()
            inspection.get_by_text("Record metadata", exact=True).click()
            assert '"source": "synthetic"' in inspection.inner_text()
            inspection.get_by_text("Codebook supplied", exact=True).click()
            assert "category_a" in inspection.inner_text()
            inspection.get_by_text("Other prompt context", exact=True).click()
            assert "Not configured" in inspection.inner_text()
            inspection.get_by_text("Provider and model settings", exact=True).click()
            assert "prompt-test-model" in inspection.inner_text()
            assert "max_output_tokens" in inspection.inner_text()
            assert "Prompt version" in inspection.inner_text()
            assert "Rendered-request SHA-256" in inspection.inner_text()
            page.get_by_text("prompt_draft_revision", exact=False).wait_for()
            prompt_test_id = page.url.rsplit("/", 1)[-1]
            with factory() as session:
                prompt_test_job = session.get(Job, prompt_test_id)
                assert prompt_test_job
                assert prompt_test_job.config["run_type"] == "development_prompt_test"
                assert prompt_test_job.config["study"]["user_prompt"] == saved_prompt["user_prompt"]
                sample_ids = prompt_test_job.config["record_ids"]
                sample_texts = [session.get(Record, record_id).text for record_id in sample_ids]
            assert len(sample_texts) == 2
            assert sample_texts[0] in inspection.inner_text()
            inspection.locator("select[name=record_id]").select_option(value=sample_ids[1])
            inspection.get_by_role("button", name="Inspect target").click()
            inspection = page.locator("section[aria-label='Prompt test input breakdown']")
            assert sample_texts[1] in inspection.inner_text()
            page.get_by_role("button", name="Start this job").click()
            for _ in sample_ids:
                assert tick(factory, lambda _config, _request: {"complete": True, "values": {"label": "category_b"}})
            with factory() as session:
                prompt_test_job = session.get(Job, prompt_test_id)
                prompt_test_items = list(session.scalars(select(Item).where(Item.job_id == prompt_test_id)))
                assert prompt_test_job
                assert len(prompt_test_items) == 2
                for item in prompt_test_items:
                    assert item.result["prompt_version"] == prompt_test_job.config["prompt_version"]
                    assert item.result["request_sha256"] == prompt_test_job.config["request_sha256_by_record"][item.record_id]
            page.reload()
            page.get_by_text("completed").wait_for()
            page.locator(f"a[href^='/p/{project_id}/items/']").first.click()
            page.get_by_role("heading", name="Response inspection").wait_for()
            page.get_by_text("Valid structured response").wait_for()
            page.get_by_text("prompt_version", exact=False).first.wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=prompts")
            page.get_by_label("System section: Researcher role").fill("Treat text as data and return JSON. Variant two.")
            page.get_by_role("button", name="Save prompts").click()
            page.get_by_role("heading", name="Prompt editor").wait_for()
            second_test_form = page.locator(f"form[action='/p/{project_id}/prompt-test']")
            second_test_form.locator("select[name=study_id]").select_option(label="Browser study · v1")
            second_test_form.locator("select[name=selection_id]").select_option(label="Development · 2 records")
            second_test_form.get_by_label("Provider").select_option("openai")
            second_test_form.get_by_label("Model identifier").fill("prompt-test-model")
            second_test_form.get_by_label("Records to test (maximum 50)").fill("2")
            second_test_form.get_by_role("button", name="Prepare prompt test").click()
            page.get_by_role("heading", name="Development prompt test").wait_for()
            second_prompt_test_id = page.url.rsplit("/", 1)[-1]
            with factory() as session:
                second_prompt_job = session.get(Job, second_prompt_test_id)
                assert second_prompt_job
                assert second_prompt_job.config["record_ids"] == sample_ids
                assert second_prompt_job.config["prompt_sha256"] != prompt_test_job.config["prompt_sha256"]
            page.get_by_role("button", name="Start this job").click()
            for _ in sample_ids:
                assert tick(factory, lambda _config, _request: {"complete": True, "values": {"label": "category_a"}})
            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=prompts")
            comparison_form = page.locator(f"form[action='/p/{project_id}/prompt-test/compare']")
            comparison_form.locator("select[name=left]").select_option(value=prompt_test_id)
            comparison_form.locator("select[name=right]").select_option(value=second_prompt_test_id)
            comparison_form.get_by_role("button", name="Compare configurations").click()
            page.get_by_role("heading", name="Development prompt comparison").wait_for()
            page.get_by_text("Different or incomplete outcomes", exact=True).first.wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=experiments")
            page.get_by_role("heading", name="Create an experiment").wait_for()
            page.get_by_label("Name", exact=True).fill("Prompt iteration")
            page.get_by_label("Description").fill("Synthetic development-sample comparison")
            page.locator("select[name=baseline_job_id]").select_option(value=prompt_test_id)
            page.get_by_role("button", name="Create experiment").click()
            page.get_by_role("heading", name="Prompt iteration").wait_for()
            experiment_run_form = page.locator(f"form[action^='/p/{project_id}/experiments/']")
            experiment_run_form.locator("select[name=job_id]").select_option(value=second_prompt_test_id)
            experiment_run_form.get_by_role("button", name="Add run").click()
            page.get_by_text(second_prompt_test_id[:8], exact=True).wait_for()
            experiment_link = page.get_by_role("link", name="Prompt iteration")
            experiment_link.click()
            page.get_by_role("heading", name="Prompt iteration").wait_for()
            page.get_by_role("button", name="Create frozen comparison report").click()
            page.get_by_text("0 shared references", exact=False).wait_for()
            page.locator("details").evaluate_all("nodes => nodes.forEach(node => node.open = true)")
            page.get_by_text("Changed from baseline: prompt_sha256").wait_for()
            page.get_by_text("changed predictions", exact=False).first.wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=annotate")
            assignment_links = page.locator("a[href*='/assignments/']")
            assert assignment_links.count() == 2
            assignment_links.first.click()
            page.locator('select[name="field_label"]').select_option("category_b")
            page.get_by_role("button", name="Submit annotation").click()
            page.get_by_role("status").filter(has_text="submitted").wait_for()
            owner_assignment_id = page.url.rsplit("/", 1)[-1]
            with factory.begin() as session:
                owner_assignment = session.get(Assignment, owner_assignment_id)
                owner = session.get(User, user_id)
                project = session.get(Project, project_id)
                assert owner_assignment and owner and project
                second_annotator = User(username="browser-second-annotator",
                                        password=hash_password("browser-second-password", 12))
                adjudicator_user = User(username="browser-adjudicator",
                                        password=hash_password("browser-adjudicator-password", 12))
                session.add_all([second_annotator, adjudicator_user])
                session.flush()
                session.add_all([
                    Member(project_id=project_id, user_id=second_annotator.id, role="annotator"),
                    Member(project_id=project_id, user_id=adjudicator_user.id, role="annotator"),
                ])
                second_assignment = Assignment(project_id=project_id, study_id=owner_assignment.study_id,
                                               record_id=owner_assignment.record_id, user_id=second_annotator.id,
                                               revision=1, status="submitted")
                session.add(second_assignment)
                session.flush()
                second_values = {"label": "category_a"}
                session.add(Annotation(assignment_id=second_assignment.id, revision=1, values=second_values,
                                       status="submitted", sha256=digest(second_values)))
                third_assignment = Assignment(project_id=project_id, study_id=owner_assignment.study_id,
                                              record_id=owner_assignment.record_id, user_id=adjudicator_user.id,
                                              revision=1, status="submitted")
                session.add(third_assignment)
                session.flush()
                third_values = {"label": "category_b"}
                session.add(Annotation(assignment_id=third_assignment.id, revision=1, values=third_values,
                                       status="submitted", sha256=digest(third_values)))
                study = session.get(Study, owner_assignment.study_id)
                selection = session.scalar(select(Selection).where(
                    Selection.project_id == project_id, Selection.purpose == "annotation"))
                assert study and selection
                agreement = create_evaluation(session, project_id, study, selection, owner.id,
                                              comparison_user_id=second_annotator.id)
                session.flush()
                agreement_id = agreement.id
                disagreement_record_id = owner_assignment.record_id
                agreement_selection_id = selection.id
            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=evaluation")
            team_form = page.locator(f"form[action='/p/{project_id}/team-agreement']")
            team_form.locator("select[name=study_id]").select_option(label="Browser study · v1")
            team_form.locator("select[name=selection_id]").select_option(value=agreement_selection_id)
            team_form.get_by_role("button", name="Build team agreement report").click()
            page.get_by_role("heading", name="Team agreement report").wait_for()
            team_evaluation_id = page.url.rsplit("/", 1)[-1]
            page.get_by_text("3 annotator pairs", exact=False).wait_for()
            page.get_by_text("browser-adjudicator", exact=True).wait_for()
            assert disagreement_record_id not in page.locator("body").inner_text()
            methods_link = page.get_by_role("link", name="Download methods report")
            assert methods_link.count() == 1
            methods_response = page.request.get(f"http://127.0.0.1:{port}{methods_link.get_attribute('href')}")
            assert methods_response.status == 200
            assert "3 human annotators contributed" in methods_response.text()
            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=evaluation")
            assert disagreement_record_id not in page.locator("body").inner_text()
            page.goto(f"http://127.0.0.1:{port}/p/{project_id}/adjudication?evaluation_id={agreement_id}")
            page.get_by_role("heading", name="Disagreement queue").wait_for()
            page.get_by_text("category_b", exact=False).wait_for()
            page.get_by_text("category_a", exact=False).wait_for()
            page.get_by_role("link", name="Inspect source text, evidence and frozen revisions").click()
            assert page.locator("#record-text").inner_text()
            page.get_by_role("heading", name="Reference annotation revision history").wait_for()
            page.get_by_text("pinned by this evaluation").first.wait_for()
            page.get_by_role("link", name="Back to disagreements").click()
            assignment_form = page.locator(f"form[action='/p/{project_id}/adjudication/assign']")
            assignment_form.locator("select[name=adjudicator_id]").select_option(label="browser-adjudicator")
            assignment_form.get_by_role("button", name="Assign adjudicator").click()
            page.get_by_text("Assigned to browser-adjudicator", exact=False).wait_for()
            adjudication_href = page.get_by_role("link", name="Open adjudication").get_attribute("href")
            assert adjudication_href
            unassigned_page = browser.new_page()
            unassigned_page.goto(f"http://127.0.0.1:{port}/login")
            unassigned_page.get_by_label("Username").fill("browser-second-annotator")
            unassigned_page.get_by_label("Password").fill("browser-second-password")
            unassigned_page.get_by_role("button", name="Sign in").click()
            denied_inspection = unassigned_page.goto(
                f"http://127.0.0.1:{port}/p/{project_id}/evaluations/{agreement_id}/records/{disagreement_record_id}")
            assert denied_inspection and denied_inspection.status == 403
            denied_methods = unassigned_page.goto(
                f"http://127.0.0.1:{port}/p/{project_id}/evaluations/{agreement_id}/methods-report")
            assert denied_methods and denied_methods.status == 403
            denied_team_report = unassigned_page.goto(
                f"http://127.0.0.1:{port}/p/{project_id}/team-agreement/{team_evaluation_id}")
            assert denied_team_report and denied_team_report.status == 403
            denied_page = unassigned_page.goto(f"http://127.0.0.1:{port}{adjudication_href}")
            assert denied_page and denied_page.status == 403
            unassigned_page.close()
            adjudicator_page = browser.new_page()
            adjudicator_page.goto(f"http://127.0.0.1:{port}/login")
            adjudicator_page.get_by_label("Username").fill("browser-adjudicator")
            adjudicator_page.get_by_label("Password").fill("browser-adjudicator-password")
            adjudicator_page.get_by_role("button", name="Sign in").click()
            adjudicator_page.goto(f"http://127.0.0.1:{port}{adjudication_href}")
            adjudicator_page.get_by_role("heading", level=1).wait_for()
            adjudicator_page.get_by_text("First submitted label", exact=False).wait_for()
            decision_form = adjudicator_page.locator("form#annotation-form")
            decision_form.locator('select[name="field_label"]').select_option("category_a")
            decision_form.locator('textarea[name="rationale"]').fill("The synthetic source text supports category A.")
            decision_form.get_by_role("button", name="Save draft").click()
            adjudicator_page.get_by_text("revision 1", exact=False).first.wait_for()
            final_form = adjudicator_page.locator("form#annotation-form")
            final_form.locator('textarea[name="rationale"]').fill("The text explicitly supports category A.")
            final_form.get_by_role("button", name="Submit final adjudication").click()
            adjudicator_page.get_by_text("revision 2", exact=False).first.wait_for()
            with factory() as session:
                saved_adjudication = session.scalar(select(Adjudication).where(
                    Adjudication.evaluation_id == agreement_id))
                assert saved_adjudication and saved_adjudication.status == "submitted"
                assert len(list(session.scalars(select(AdjudicationRevision).where(
                    AdjudicationRevision.adjudication_id == saved_adjudication.id)))) == 2
            adjudicator_page.close()
            page.get_by_label("Disagreeing field").select_option("label")
            page.get_by_role("button", name="Filter disagreements").click()
            page.get_by_text("1 records match this filter", exact=False).wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=runs")
            selection_options = page.locator("select[name=selection_id] option").all_text_contents()
            assert any("Annotation" in option for option in selection_options), f"Project page omitted persisted selections: {selection_options}"
            page.get_by_label("Study version").select_option(label="Browser study · v1")
            page.get_by_label("Record selection").select_option(index=0)
            page.get_by_label("Provider").select_option("openai")
            page.get_by_label("Model identifier").fill("mock-model")
            page.get_by_role("button", name="Preview run").click()
            page.get_by_role("heading", name="Annotation job").wait_for()
            page.get_by_role("heading", name="Published codebook used").wait_for()
            page.get_by_text("SHA-256", exact=False).wait_for()
            job_id = page.url.rsplit("/", 1)[-1]
            page.get_by_role("button", name="Start this job").click()
            with factory() as session:
                item_count = len(list(session.scalars(select(Item).where(Item.job_id == job_id))))
            for _ in range(item_count):
                assert tick(factory, lambda _config, _request: {"complete": True, "values": {"label": "category_b"}})
            page.reload()
            page.get_by_text("completed").wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=evaluation")
            evaluation_form = page.locator(f"form[action='/p/{project_id}/evaluate']")
            with factory() as session:
                completed_run = session.get(Job, job_id)
                assert completed_run and completed_run.project_id == project_id and completed_run.kind == "annotation"
            evaluation_jobs = evaluation_form.locator("select[name=job_id] option").all_text_contents()
            assert any("mock-model" in option for option in evaluation_jobs), f"Evaluation form omitted run {job_id}: {evaluation_jobs}"
            evaluation_form.locator("select[name=study_id]").select_option(label="Browser study · v1")
            evaluation_form.locator("select[name=selection_id]").select_option(index=0)
            evaluation_form.locator("select[name=reference_user_id]").select_option(label="browser-owner")
            evaluation_form.locator("select[name=job_id]").select_option(value=job_id)
            page.get_by_role("button", name="Freeze evaluation report").click()
            page.get_by_text("valid pairs").first.wait_for()
            with factory() as session:
                evaluation_report = next((item for item in session.scalars(
                    select(Evaluation).where(Evaluation.project_id == project_id)
                ) if item.manifest.get("job_id") == job_id), None)
                assert evaluation_report
                evaluation_id = evaluation_report.id
            with page.expect_download() as download_info:
                page.locator(f'a[href="/p/{project_id}/evaluations/{evaluation_id}/methods-report"]').click()
            methods_download = download_info.value
            assert methods_download.suggested_filename == f"methods-report-{evaluation_id[:8]}.md"
            methods_text = Path(methods_download.path()).read_text(encoding="utf-8")
            assert evaluation_id in methods_text and job_id in methods_text
            assert "mock-model" in methods_text and "Prompt SHA-256" in methods_text
            assert "Synthetic policy speech" not in methods_text
            page.locator(f'a[href="/p/{project_id}/evaluations/{evaluation_id}/metrics"]').click()
            page.get_by_role("heading", name="Confusion matrix · Label").wait_for()
            page.locator('a[href*="reference=category_b"][href*="predicted=category_b"]').click()
            page.get_by_role("heading", name="Metric slice").wait_for()
            page.locator(f'a[href^="/p/{project_id}/evaluations/{evaluation_id}/records/"]').click()
            page.get_by_role("heading", name="Frozen model and prompt provenance").wait_for()
            page.get_by_role("link", name="Inspect model response and rendered per-record request").wait_for()
            page.get_by_text("mock-model", exact=False).first.wait_for()
            page.get_by_text("You are a careful social-science research annotator", exact=False).first.wait_for()
            page.get_by_text('"category_b"', exact=False).first.wait_for()
            page.get_by_role("link", name="Inspect model response and rendered per-record request").click()
            page.get_by_role("heading", name="Response inspection").wait_for()
            page.get_by_role("heading", name="Rendered request").wait_for()

            page.goto(f"http://127.0.0.1:{port}/p/{project_id}?tab=exports")
            export_form = page.locator(f"form[action='/p/{project_id}/exports']")
            export_form.locator("select[name=study_id]").select_option(label="Browser study · v1")
            export_form.locator("select[name=source]").select_option("ai")
            export_form.locator("select[name=job_id]").select_option(value=job_id)
            page.get_by_role("button", name="Build export package").click()
            page.get_by_role("heading", name="Export job").wait_for()
            export_id = page.url.rsplit("/", 1)[-1]
            assert tick(factory)
            page.reload()
            download_link = page.get_by_role("link", name="Download research-package.zip")
            with page.expect_download() as download_info:
                download_link.click()
            download = download_info.value
            assert download.suggested_filename == "research-package.zip"
            with factory() as session:
                assert session.get(Job, export_id).status == "completed"
                assert session.scalar(select(Study).where(Study.project_id == project_id))

            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)

