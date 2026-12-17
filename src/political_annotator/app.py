"""Browser application. Project-scoped service operations share a transaction."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from copy import deepcopy
from difflib import unified_diff
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware

from political_annotator.db import (
    Adjudication,
    AdjudicationRevision,
    Annotation,
    Assignment,
    Attempt,
    Dataset,
    DatasetVersion,
    Evaluation,
    Experiment,
    ExperimentRun,
    Item,
    Job,
    Login,
    Member,
    Migration,
    Project,
    Record,
    RetrievalQuery,
    RetrievalSource,
    RetrievalSourceVersion,
    Selection,
    Study,
    User,
    audit,
    database,
    digest,
)
from political_annotator.exports import (
    export_artifact_folder,
    export_artifacts_expired,
    plan_export,
    remove_export_artifact_folder,
)
from political_annotator.ingest import (
    MAX_COMBINED_UPLOAD,
    MAX_UPLOAD,
    import_records,
    map_records,
    parse_upload,
)
from political_annotator.methods_report import build_methods_report
from political_annotator.presets import available_presets, starter_config
from political_annotator.privacy import (
    normalize_provider_policy,
    redact_project_stored_data,
    redact_provider_request,
)
from political_annotator.project_erasure import erase_project_data
from political_annotator.providers import connection_status, settings
from political_annotator.retrieval import retrieve_and_record, verify_retrieval_query
from political_annotator.retrieval_experiments import prepare_retrieval_comparison
from political_annotator.security import (
    hash_password,
    make_login_csrf,
    random_token,
    token_digest,
    verify_login_csrf,
    verify_password,
)
from political_annotator.segmentation import (
    create_segmented_dataset_version,
    structural_context_window,
)
from political_annotator.services import (
    add_experiment_run,
    adjudication_queue,
    adjudicator_candidates,
    assign,
    assign_adjudication,
    create_development_example_source_version,
    create_evaluation,
    create_experiment,
    create_experiment_comparison,
    create_team_agreement,
    evaluation_metric_slice,
    evaluation_record_inspection,
    mark_examples,
    plan_alternative_model_run,
    plan_prompt_test,
    plan_run,
    prepare_drafting,
    project_record,
    publish,
    rendered_request_hash,
    save_adjudication,
    save_annotation,
    save_draft,
    select_records,
    team_agreement_report,
)
from political_annotator.study import form_values, parse_config, render

ROOT = Path(__file__).parent


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def prompt_test_inspection(session: Session, job: Job, target_record_id: str | None = None) -> dict[str, Any] | None:
    """Build a record-level inspection view from a frozen prompt-test job."""
    if job.config.get("run_type") != "development_prompt_test":
        return None
    study = job.config["study"]
    record_ids = job.config["record_ids"]
    target_record_id = target_record_id or record_ids[0]
    if target_record_id not in record_ids:
        raise HTTPException(404, "Record is not part of this prompt test")
    records = {record.id: record for record in session.scalars(
        select(Record).join(DatasetVersion, Record.version_id == DatasetVersion.id)
        .join(Dataset, DatasetVersion.dataset_id == Dataset.id)
        .where(Record.id.in_(record_ids), Dataset.project_id == job.project_id)
    )}
    record = records.get(target_record_id)
    if not record:
        raise HTTPException(404, "Prompt-test record not found")
    project_record(session, job.project_id, record.id)
    examples = [example for example in study.get("examples", [])
                if example.get("record_id") != record.id
                and example.get("text_sha256") != record.text_hash]
    metadata_sent = {key: record.metadata_json[key]
                     for key in study.get("metadata_keys", []) if key in record.metadata_json}
    codebook = {"fields": study["fields"]}
    if "decision_rules" in study:
        codebook["decision_rules"] = study["decision_rules"]
    privacy_policy = normalize_provider_policy(job.config.get("provider_policy", {}))
    rendered_request = redact_provider_request(
        render(study, record.text, record.metadata_json, record.id, record.text_hash), privacy_policy,
    )
    request_sha256 = rendered_request_hash(job.config["provider"], rendered_request)
    frozen_request_sha256 = job.config.get("request_sha256_by_record", {}).get(record.id)
    if frozen_request_sha256 and frozen_request_sha256 != request_sha256:
        raise ValueError("Rendered request does not match this prompt test's frozen hash")
    return {
        "record_id": record.id,
        "external_id": record.external_id,
        "sample_index": record_ids.index(record.id) + 1,
        "sample_count": len(record_ids),
        "records": [{"id": record_id, "external_id": records[record_id].external_id}
                    for record_id in record_ids if record_id in records],
        "text": record.text,
        "metadata": record.metadata_json,
        "metadata_sent": metadata_sent,
        "examples": examples,
        "codebook": codebook,
        "context": {
            "research_question": study["question"],
            "instructions": study["instructions"],
            "document_context": "Not configured",
            "retrieved_context": [],
        },
        "provider": job.config["provider"]["provider"],
        "model": job.config["provider"]["model"],
        "generation_settings": job.config["provider"]["generation"],
        "prompt_version": job.config.get("prompt_version"),
        "prompt_sha256": job.config.get("prompt_sha256"),
        "request_sha256": request_sha256,
        "request": rendered_request,
    }


def create_app(factory=None, secret: str | None = None) -> FastAPI:
    secret = secret or os.environ.get("PTA_SECRET", "")
    if len(secret) < 32:
        raise ValueError("PTA_SECRET must contain at least 32 characters")
    if factory is None:
        _, factory = database()
    app = FastAPI(title="Political Text Annotator", docs_url=None, redoc_url=None)
    app.state.factory = factory
    secure = os.environ.get("PTA_COOKIE_SECURE", "false").lower() == "true"
    templates = Jinja2Templates(directory=str(ROOT / "templates"))
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=os.environ.get("PTA_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(","))

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
                                 "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"})
        return response

    def page(request: Request, template: str, **context):
        return templates.TemplateResponse(request=request, name=template,
            context={"user": getattr(request.state, "user", None), "csrf": getattr(request.state, "csrf", ""), **context})

    @app.exception_handler(ValueError)
    async def invalid(request: Request, exc: ValueError):
        return templates.TemplateResponse(request=request, name="error.html", context={"message": str(exc), "user": getattr(request.state, "user_view", None)}, status_code=400)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if exc.status_code == 401:
            return redirect("/login")
        return templates.TemplateResponse(request=request, name="error.html", context={"message": exc.detail, "user": getattr(request.state, "user_view", None)}, status_code=exc.status_code)

    async def context(request: Request):
        token = request.cookies.get("pta_session", "")
        with factory() as session:
            login = session.scalar(select(Login).where(Login.token_hash == token_digest(token, secret))) if token else None
            now = time.time()
            user = session.get(User, login.user_id) if login else None
            if not login or not user or not user.active or login.expires < now or login.touched < now - 3600:
                raise HTTPException(401, "Sign in")
            request.state.user, request.state.csrf = user, login.csrf
            # Error handlers run after this dependency rolls back and closes the
            # session, so keep a detached-safe view for the error template.
            request.state.user_view = {"username": user.username, "admin": user.admin}
            if request.method == "POST":
                form = await request.form(max_part_size=MAX_UPLOAD)
                supplied = str(form.get("csrf", ""))
                if not hmac.compare_digest(supplied, login.csrf):
                    raise HTTPException(403, "Form expired; reload and try again")
            login.touched = now
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    def project_access(session: Session, request: Request, project_id: str, manager: bool = False) -> Project:
        project = session.get(Project, project_id)
        user = request.state.user
        member = session.scalar(select(Member).where(Member.project_id == project_id, Member.user_id == user.id))
        if not project or not (user.admin or project.owner_id == user.id or member):
            raise HTTPException(404, "Project not found")
        if (project.data_retention_expires_at is not None
                and time.time() >= project.data_retention_expires_at):
            raise HTTPException(410, "Project retention deadline has passed; deletion is pending worker cleanup")
        can_manage = user.admin or project.owner_id == user.id or (member and member.role == "manager")
        if manager and not can_manage:
            raise HTTPException(403, "Project manager permission required")
        request.state.manager = bool(can_manage)
        return project

    def scoped(session: Session, model, entity_id: str, project_id: str):
        entity = session.get(model, entity_id)
        if not entity or entity.project_id != project_id:
            raise HTTPException(404, "Item not found in this project")
        return entity

    @app.get("/health")
    def health():
        with factory() as session:
            if session.get(Migration, 1) is None:
                raise HTTPException(503, "Run pta init")
        return {"status": "ok"}

    @app.get("/login")
    async def login_page(request: Request):
        token = make_login_csrf(secret)
        response = page(request, "login.html", login_csrf=token)
        response.set_cookie("pta_login_csrf", token, httponly=True, secure=secure, samesite="strict", max_age=900)
        return response

    @app.post("/login")
    async def login(request: Request):
        form = await request.form()
        csrf = str(form.get("login_csrf", ""))
        if not hmac.compare_digest(csrf, request.cookies.get("pta_login_csrf", "")) or not verify_login_csrf(csrf, secret):
            raise HTTPException(403, "Reload the login page")
        with factory.begin() as session:
            user = session.scalar(select(User).where(User.username == str(form.get("username", "")).strip().lower()).with_for_update())
            valid = verify_password(user.password if user else None, str(form.get("password", ""))[:1025])
            now = time.time()
            if not user or not user.active or not valid or user.locked_until > now:
                if user:
                    user.failures += 1
                    if user.failures >= 5:
                        user.locked_until = now + 300
                response = page(request, "login.html", login_csrf=csrf, error="Sign-in failed. Check credentials or wait five minutes after repeated failures.")
                response.status_code = 401
                return response
            user.failures, user.locked_until = 0, 0
            token = random_token()
            session.add(Login(user_id=user.id, token_hash=token_digest(token, secret), csrf=random_token(), expires=now + 12 * 3600))
            audit(session, "login", actor=user.id)
        response = redirect("/")
        response.set_cookie("pta_session", token, httponly=True, secure=secure, samesite="lax", max_age=12 * 3600)
        response.delete_cookie("pta_login_csrf")
        return response

    @app.post("/logout")
    async def logout(request: Request, session: Session = Depends(context)):
        session.execute(delete(Login).where(Login.token_hash == token_digest(request.cookies["pta_session"], secret)))
        response = redirect("/login")
        response.delete_cookie("pta_session")
        return response

    @app.get("/")
    async def home(request: Request, session: Session = Depends(context)):
        user = request.state.user
        query = select(Project).order_by(Project.created.desc())
        if not user.admin:
            query = query.where((Project.owner_id == user.id) | Project.id.in_(select(Member.project_id).where(Member.user_id == user.id)))
        return page(request, "home.html", projects=list(session.scalars(query)), presets=available_presets())

    @app.post("/projects")
    async def new_project(request: Request, session: Session = Depends(context)):
        form = await request.form()
        name = str(form.get("name", "")).strip()
        if not name or len(name) > 200:
            raise ValueError("Project name must contain 1–200 characters")
        project = Project(name=name, owner_id=request.state.user.id,
                          draft=starter_config(str(form.get("preset", "blank"))))
        session.add(project)
        session.flush()
        audit(session, "project_created", project.id, request.state.user.id)
        return redirect(f"/p/{project.id}")

    @app.get("/p/{project_id}")
    async def project_page(project_id: str, request: Request, tab: str = "data", session: Session = Depends(context)):
        project = project_access(session, request, project_id)
        if tab not in {"data", "study", "prompts", "experiments", "annotate", "runs", "evaluation", "exports", "members", "privacy"}:
            raise HTTPException(404, "Page not found")
        manager = request.state.manager
        if not manager and tab != "annotate":
            return redirect(f"/p/{project_id}?tab=annotate")
        datasets = list(session.scalars(select(Dataset).where(Dataset.project_id == project_id)))
        versions = list(session.scalars(select(DatasetVersion).join(Dataset).where(Dataset.project_id == project_id).order_by(DatasetVersion.created.desc())))
        studies = list(session.scalars(select(Study).where(Study.project_id == project_id).order_by(Study.number.desc())))
        selections = list(session.scalars(select(Selection).where(Selection.project_id == project_id).order_by(Selection.created.desc())))
        assignments = list(session.scalars(select(Assignment).where(Assignment.project_id == project_id, Assignment.user_id == request.state.user.id).order_by(Assignment.created).limit(500)))
        jobs = list(session.scalars(select(Job).where(Job.project_id == project_id).order_by(Job.created.desc()).limit(100))) if manager else []
        prompt_test_jobs = [job for job in jobs if job.kind == "annotation" and job.config.get("run_type") == "development_prompt_test"]
        development_selection_ids = {selection.id for selection in selections if selection.purpose == "development"}
        development_jobs = [job for job in jobs if job.kind == "annotation"
                            and job.config.get("selection_id") in development_selection_ids]
        experiments = list(session.scalars(select(Experiment).where(
            Experiment.project_id == project_id
        ).order_by(Experiment.created.desc()))) if manager else []
        experiment_runs = {}
        experiment_run_choices = {}
        if experiments:
            pairs = session.execute(select(ExperimentRun, Job).join(Job, Job.id == ExperimentRun.job_id)
                                    .where(ExperimentRun.experiment_id.in_([experiment.id for experiment in experiments]))
                                    .order_by(ExperimentRun.experiment_id, ExperimentRun.position))
            for membership, run in pairs:
                experiment_runs.setdefault(membership.experiment_id, []).append((membership, run))
            for experiment in experiments:
                included = {membership.job_id for membership, _ in experiment_runs.get(experiment.id, [])}
                experiment_run_choices[experiment.id] = [job for job in development_jobs
                    if job.id not in included
                    and job.config.get("selection_id") == experiment.selection_id
                    and job.config.get("record_ids") == experiment.record_ids]
        members = list(session.execute(select(Member, User).join(User, Member.user_id == User.id).where(Member.project_id == project_id)))
        owner = session.get(User, project.owner_id)
        people = [owner] + [u for _, u in members if u.id != project.owner_id]
        evaluations = list(session.scalars(select(Evaluation).where(Evaluation.project_id == project_id).order_by(Evaluation.created.desc()))) if manager else []
        retrieval_sources = list(session.scalars(select(RetrievalSource).where(
            RetrievalSource.project_id == project_id
        ).order_by(RetrievalSource.name))) if manager else []
        retrieval_source_versions: dict[str, list[RetrievalSourceVersion]] = {}
        if retrieval_sources:
            source_versions = session.scalars(select(RetrievalSourceVersion).where(
                RetrievalSourceVersion.source_id.in_([source.id for source in retrieval_sources])
            ).order_by(RetrievalSourceVersion.source_id, RetrievalSourceVersion.number.desc()))
            for source_version in source_versions:
                retrieval_source_versions.setdefault(source_version.source_id, []).append(source_version)
        retrieval_queries = list(session.scalars(select(RetrievalQuery).where(
            RetrievalQuery.project_id == project_id
        ).order_by(RetrievalQuery.created.desc()).limit(25))) if manager else []
        return page(request, "project.html", project=project, tab=tab, manager=manager, datasets=datasets,
                    versions=versions, studies=studies, selections=selections, assignments=assignments, jobs=jobs,
                    members=members, people=people, evaluations=evaluations, prompt_test_jobs=prompt_test_jobs,
                    development_jobs=development_jobs, experiments=experiments, experiment_runs=experiment_runs,
                    experiment_run_choices=experiment_run_choices, retrieval_sources=retrieval_sources,
                    retrieval_source_versions=retrieval_source_versions,
                    retrieval_queries=retrieval_queries,
                    provider_policy=normalize_provider_policy(project.provider_policy),
                    provider_policy_sha256=digest(normalize_provider_policy(project.provider_policy)),
                    artifact_retention_days=project.artifact_retention_days,
                    data_retention_days=project.data_retention_days,
                    data_retention_expires_at=project.data_retention_expires_at)

    @app.post("/p/{project_id}/privacy")
    async def save_privacy_policy(project_id: str, request: Request,
                                  session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        applying_stored_redactions = form.get("action") == "apply_stored_redactions"
        policy = normalize_provider_policy({
            "allow_external_provider": (
                normalize_provider_policy(project.provider_policy)["allow_external_provider"]
                if applying_stored_redactions and "allow_external_provider" not in form
                else form.get("allow_external_provider") == "on"
            ),
            "redaction_terms": (
                normalize_provider_policy(project.provider_policy)["redaction_terms"]
                if applying_stored_redactions and "redaction_terms" not in form
                else str(form.get("redaction_terms", "")).splitlines()
            ),
        })
        project.provider_policy = policy
        audit(session, "project_provider_policy_saved", project_id, request.state.user.id,
              allow_external_provider=policy["allow_external_provider"],
              redaction_term_count=len(policy["redaction_terms"]),
              provider_policy_sha256=digest(policy))
        if applying_stored_redactions:
            if str(form.get("confirm_project_name", "")) != project.name:
                raise ValueError("Enter the exact project name to confirm stored-data redaction")
            counts = redact_project_stored_data(session, project, policy["redaction_terms"])
            audit(session, "project_stored_data_redacted", project_id, request.state.user.id,
                  counts={key: value for key, value in counts.items() if key != "redacted_at"},
                  redacted_at=counts["redacted_at"], policy_sha256=digest(policy))
        return redirect(f"/p/{project_id}?tab=privacy")

    @app.post("/p/{project_id}/retention")
    async def save_artifact_retention(project_id: str, request: Request,
                                      session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        raw_days = str(form.get("artifact_retention_days", ""))
        if raw_days and raw_days not in {"7", "30", "90", "365"}:
            raise ValueError("Choose never, 7, 30, 90, or 365 days")
        project.artifact_retention_days = int(raw_days) if raw_days else None
        audit(session, "project_artifact_retention_saved", project_id, request.state.user.id,
              retention_days=project.artifact_retention_days)
        return redirect(f"/p/{project_id}?tab=privacy")

    @app.post("/p/{project_id}/data-retention")
    async def save_data_retention(project_id: str, request: Request,
                                  session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        raw_days = str(form.get("data_retention_days", ""))
        if raw_days and raw_days not in {"30", "90", "180", "365", "730"}:
            raise ValueError("Choose indefinite, 30, 90, 180, 365, or 730 days")
        project.data_retention_days = int(raw_days) if raw_days else None
        project.data_retention_expires_at = (
            time.time() + project.data_retention_days * 86400
            if project.data_retention_days is not None else None
        )
        audit(session, "project_data_retention_saved", project_id, request.state.user.id,
              retention_days=project.data_retention_days,
              expires_at=project.data_retention_expires_at)
        return redirect(f"/p/{project_id}?tab=privacy")

    @app.post("/p/{project_id}/delete")
    async def delete_project(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        if str(form.get("confirm_delete", "")) != "yes" or str(form.get("project_name", "")) != project.name:
            raise ValueError("Confirm deletion by checking the box and entering the exact project name")
        erase_project_data(session, project, request.state.user.id)
        return redirect("/")

    @app.post("/p/{project_id}/experiments")
    async def new_experiment(project_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form()
        baseline = scoped(session, Job, str(form["baseline_job_id"]), project_id)
        experiment = create_experiment(session, project_id, str(form.get("name", "")),
                                       str(form.get("description", "")), baseline)
        audit(session, "experiment_created", project_id, request.state.user.id,
              experiment_id=experiment.id, baseline_job_id=baseline.id)
        return redirect(f"/p/{project_id}?tab=experiments")

    @app.post("/p/{project_id}/experiments/retrieval-comparison")
    async def new_retrieval_comparison(project_id: str, request: Request,
                                       session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form()
        study = scoped(session, Study, str(form["study_id"]), project_id)
        target_selection = scoped(session, Selection, str(form["target_selection_id"]), project_id)
        experiment, jobs = prepare_retrieval_comparison(
            session, project_id, request.state.user.id, str(form.get("name", "")),
            study, target_selection, str(form.get("source_version_id", "")),
            str(form.get("query", "")), int(str(form.get("example_count", ""))),
            provider_from(form),
        )
        audit(session, "phase6_retrieval_comparison_prepared", project_id,
              request.state.user.id, experiment_id=experiment.id,
              job_ids=[job.id for job in jobs],
              retrieval_query_id=jobs[2].config["retrieval_provenance"]["query_id"])
        return redirect(f"/p/{project_id}/experiments/{experiment.id}")

    @app.post("/p/{project_id}/experiments/{experiment_id}/runs")
    async def include_experiment_run(project_id: str, experiment_id: str, request: Request,
                                     session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        experiment = scoped(session, Experiment, experiment_id, project_id)
        form = await request.form()
        job = scoped(session, Job, str(form["job_id"]), project_id)
        membership = add_experiment_run(session, project_id, experiment, job)
        audit(session, "experiment_run_added", project_id, request.state.user.id,
              experiment_id=experiment.id, job_id=job.id, position=membership.position)
        return redirect(f"/p/{project_id}?tab=experiments")

    @app.get("/p/{project_id}/experiments/{experiment_id}")
    async def experiment_page(project_id: str, experiment_id: str, request: Request,
                              session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        experiment = scoped(session, Experiment, experiment_id, project_id)
        runs = list(session.execute(select(ExperimentRun, Job).join(Job, Job.id == ExperimentRun.job_id)
                                    .where(ExperimentRun.experiment_id == experiment.id)
                                    .order_by(ExperimentRun.position)))
        comparisons = [evaluation for evaluation in session.scalars(
            select(Evaluation).where(Evaluation.project_id == project_id).order_by(Evaluation.created.desc())
        ) if evaluation.manifest.get("experiment_id") == experiment.id]
        members = list(session.execute(select(Member, User).join(User, User.id == Member.user_id)
                                       .where(Member.project_id == project_id)))
        owner = session.get(User, project.owner_id)
        reference_users = [owner] + [user for _, user in members if user.id != project.owner_id]
        return page(request, "experiment.html", project=project, experiment=experiment, runs=runs,
                    comparisons=comparisons, reference_users=reference_users)

    @app.post("/p/{project_id}/experiments/{experiment_id}/compare")
    async def compare_experiment(project_id: str, experiment_id: str, request: Request,
                                 session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        experiment = scoped(session, Experiment, experiment_id, project_id)
        form = await request.form()
        reference_user_id = str(form.get("reference_user_id", "")) or None
        comparison = create_experiment_comparison(session, project_id, experiment, reference_user_id)
        audit(session, "experiment_compared", project_id, request.state.user.id,
              experiment_id=experiment.id, evaluation_id=comparison.id)
        return redirect(f"/p/{project_id}/experiments/{experiment.id}")

    @app.post("/p/{project_id}/members")
    async def add_member(project_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form()
        user = session.scalar(select(User).where(User.username == str(form.get("username", "")).lower()))
        role = str(form.get("role"))
        if not user or role not in {"manager", "annotator"}:
            raise ValueError("Supply an existing username and a valid role")
        member = session.scalar(select(Member).where(Member.project_id == project_id, Member.user_id == user.id))
        if member:
            member.role = role
        else:
            session.add(Member(project_id=project_id, user_id=user.id, role=role))
        audit(session, "member_updated", project_id, request.state.user.id, member=user.id, role=role)
        return redirect(f"/p/{project_id}?tab=members")

    @app.post("/p/{project_id}/import/preview")
    async def preview_import(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form(max_part_size=MAX_UPLOAD)
        rows, sources = [], []
        for upload in form.getlist("files"):
            if not hasattr(upload, "read"):
                raise ValueError("Choose a file")
            content = await upload.read(MAX_UPLOAD + 1)
            name = Path(upload.filename or "input.txt").name
            rows.extend(parse_upload(name, content))
            sources.append({"name": name, "sha256": hashlib.sha256(content).hexdigest()})
        if not rows or len(json.dumps(rows)) > MAX_COMBINED_UPLOAD:
            raise ValueError(f"Import must contain records and fit within {MAX_COMBINED_UPLOAD // (1024 * 1024)} MiB; split larger datasets into files")
        draft = Job(project_id=project_id, kind="import", config={"rows": rows, "sources": sources, "owner": request.state.user.id})
        session.add(draft)
        session.flush()
        columns = sorted({key for row in rows for key in row})
        return page(request, "import.html", project=project, job=draft, rows=rows[:5], columns=columns,
                    datasets=list(session.scalars(select(Dataset).where(Dataset.project_id == project_id))))

    @app.post("/p/{project_id}/import/{job_id}")
    async def commit_import(project_id: str, job_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        job = scoped(session, Job, job_id, project_id)
        session.refresh(job, with_for_update=True)
        if job.kind != "import" or job.status != "preview":
            raise ValueError("Import preview is no longer available")
        form = await request.form()
        text_key, id_key = str(form.get("text_key")), str(form.get("id_key", ""))
        records, errors = map_records(job.config["rows"], text_key, id_key, list(form.getlist("metadata_keys")))
        if errors:
            return JSONResponse({"errors": errors}, status_code=400, headers={"Content-Disposition": 'attachment; filename="import-errors.json"'})
        version = import_records(session, project_id, str(form.get("name", "Imported dataset"))[:200], records,
                  {"files": job.config["sources"], "text_key": text_key, "id_key": id_key, "metadata_keys": list(form.getlist("metadata_keys"))}, str(form.get("dataset_id", "")) or None)
        job.status, job.config = "completed", {"sources": job.config["sources"], "version_id": version.id}
        audit(session, "dataset_imported", project_id, request.state.user.id, version_id=version.id)
        return redirect(f"/p/{project_id}?tab=data")

    @app.get("/p/{project_id}/records")
    async def records_page(project_id: str, version_id: str, request: Request, offset: int = 0, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        version = session.scalar(select(DatasetVersion).join(Dataset).where(DatasetVersion.id == version_id, Dataset.project_id == project_id))
        if not version:
            raise HTTPException(404, "Dataset version not found")
        records = list(session.scalars(select(Record).where(Record.version_id == version_id).order_by(Record.position).offset(max(0, offset)).limit(50)))
        context_windows = {}
        for record in records:
            if record.parent_record_id:
                context_windows[record.id] = structural_context_window(session, record.id)
        return page(request, "records.html", project=project, records=records, version=version,
                    offset=max(0, offset), context_windows=context_windows)

    @app.post("/p/{project_id}/datasets/segment")
    async def segment_dataset(project_id: str, request: Request,
                              session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        unit = str(form.get("unit", ""))
        version_id = str(form.get("source_version_id", ""))
        version = create_segmented_dataset_version(
            session, project.id, version_id, unit=unit,
        )
        audit(session, "dataset_segmented", project_id, request.state.user.id,
              source_version_id=version_id, segmented_version_id=version.id, unit=unit,
              record_count=version.manifest["count"],
              segmentation_sha256=version.manifest["segmentation_sha256"])
        return redirect(f"/p/{project_id}?tab=data")

    @app.post("/p/{project_id}/selections")
    async def make_selection(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        select_records(session, project, str(form["version_id"]), str(form["purpose"]), int(str(form["count"])), int(str(form["seed"])), str(form["name"])[:200])
        return redirect(f"/p/{project_id}?tab=data")

    @app.post("/p/{project_id}/study")
    async def edit_study(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        config = parse_config(str(form["config"]))
        save_draft(session, project, config, int(str(form["revision"])))
        audit(session, "study_draft_saved", project_id, request.state.user.id)
        return redirect(f"/p/{project_id}?tab=study")

    @app.post("/p/{project_id}/study/template")
    async def apply_study_template(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        if str(form.get("confirm", "")) != "yes":
            raise ValueError("Confirm that you want to replace the current editable draft")
        config = starter_config(str(form.get("template", "")))
        save_draft(session, project, config, int(str(form["revision"])))
        audit(session, "study_template_applied", project_id, request.state.user.id,
              template=str(form.get("template", "")))
        return redirect(f"/p/{project_id}?tab=study")

    @app.post("/p/{project_id}/prompts")
    async def edit_prompts(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        config = deepcopy(project.draft)
        if form.get("prompt_sections"):
            try:
                config["prompt_sections"] = json.loads(str(form["prompt_sections"]))
            except json.JSONDecodeError as exc:
                raise ValueError("Prompt sections must be valid JSON") from exc
        else:
            # Older clients can still save the original single-template fields.
            config.pop("prompt_sections", None)
            for key in ("system_prompt", "user_prompt"):
                config[key] = str(form[key])
        config["metadata_keys"] = [x.strip() for x in str(form.get("metadata_keys", "")).split(",") if x.strip()]
        config["example_ids"] = str(form.get("example_ids", "")).split()
        save_draft(session, project, config, int(str(form["revision"])))
        return redirect(f"/p/{project_id}?tab=prompts")

    @app.post("/p/{project_id}/publish")
    async def publish_study(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        publish(session, project, request.state.user.id)
        return redirect(f"/p/{project_id}?tab=study")

    @app.get("/p/{project_id}/study/{study_id}.json")
    async def download_study(project_id: str, study_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        study = scoped(session, Study, study_id, project_id)
        return JSONResponse(study.config, headers={"Content-Disposition": 'attachment; filename="study.json"'})

    @app.get("/p/{project_id}/study/compare")
    async def compare_studies(project_id: str, request: Request, left: str, right: str,
                              session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        if left == right:
            raise ValueError("Choose two different codebook versions to compare")

        def configuration(version_id: str) -> tuple[str, dict[str, Any]]:
            if version_id == "draft":
                return f"Draft (revision {project.revision})", project.draft
            study = scoped(session, Study, version_id, project_id)
            return f"v{study.number} - {study.config['name']} ({study.sha256})", study.config

        left_label, left_config = configuration(left)
        right_label, right_config = configuration(right)
        left_text = json.dumps(left_config, indent=2, ensure_ascii=False, sort_keys=True).splitlines()
        right_text = json.dumps(right_config, indent=2, ensure_ascii=False, sort_keys=True).splitlines()
        diff = "\n".join(unified_diff(left_text, right_text, fromfile=left_label, tofile=right_label, lineterm=""))
        return page(request, "study_compare.html", project=project, left=left_label, right=right_label,
                    identical=left_config == right_config, changes=diff or "No differences.")

    @app.get("/p/{project_id}/project-config.json")
    async def download_project_config(project_id: str, request: Request, session: Session = Depends(context)):
        """Export reusable task setup without text, labels, or API keys."""
        project_access(session, request, project_id, True)
        project = session.get(Project, project_id)
        assert project
        studies = list(session.scalars(select(Study).where(Study.project_id == project_id).order_by(Study.number)))
        payload = {"format_version": 1, "project_name": project.name, "draft": project.draft,
                   "published_tasks": [{"number": study.number, "sha256": study.sha256,
                                        "config": study.config} for study in studies]}
        return JSONResponse(payload, headers={"Content-Disposition": 'attachment; filename="project-config.json"'})

    @app.post("/p/{project_id}/prompt-preview")
    async def prompt_preview(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        record_id = str(form["record_id"])
        mark_examples(session, project_id, [record_id], "prompt_preview_target")
        target = project_record(session, project_id, record_id)
        config = deepcopy(project.draft)
        examples = mark_examples(session, project_id, config["example_ids"], "prompt_preview_example")
        config["examples"] = [example for example in examples
                               if example["record_id"] != target.id and example["text_sha256"] != target.text_hash]
        return page(request, "detail.html", project=project, title="Rendered prompt preview", detail=render(config, target.text, target.metadata_json, target.id, target.text_hash))

    def provider_from(form) -> dict[str, Any]:
        config = {"provider": str(form["provider"]), "model": str(form["model"]), "generation": json.loads(str(form.get("generation", "{}")))}
        if form.get("input_price") and form.get("output_price"):
            config["pricing"] = {"input_per_million": float(form["input_price"]), "output_per_million": float(form["output_price"])}
        return settings(config)

    @app.post("/p/{project_id}/retrieval-sources")
    async def create_retrieval_source_version_page(project_id: str, request: Request,
                                                    session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        study = scoped(session, Study, str(form["study_id"]), project_id)
        selection = scoped(session, Selection, str(form["selection_id"]), project_id)
        source_id = str(form.get("source_id", "")) or None
        if source_id:
            scoped(session, RetrievalSource, source_id, project_id)
        create_development_example_source_version(
            session, project_id, study, selection, str(form["annotator_id"]),
            source_name=str(form.get("name", "")), source_id=source_id,
            actor_id=request.state.user.id,
        )
        return redirect(f"/p/{project.id}?tab=prompts#retrieval-sources")

    @app.post("/p/{project_id}/retrieval-queries")
    async def run_retrieval_query_page(project_id: str, request: Request,
                                       session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form()
        source_version_id = str(form["source_version_id"])
        pinned_ids = str(form.get("pinned_record_ids", "")).split()
        event = retrieve_and_record(
            session, project_id, source_version_id, str(form.get("query", "")),
            target_selection_id=str(form["target_selection_id"]),
            actor_id=request.state.user.id,
            target_record_id=str(form.get("target_record_id", "")).strip() or None,
            limit=int(str(form.get("limit", "5"))),
            balance_field=str(form.get("balance_field", "")).strip() or None,
            pinned_record_ids=pinned_ids,
        )
        return redirect(f"/p/{project_id}/retrieval-queries/{event.id}")

    @app.get("/p/{project_id}/retrieval-queries/{query_id}")
    async def retrieval_query_detail(project_id: str, query_id: str,
                                     request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        event = scoped(session, RetrievalQuery, query_id, project_id)
        source_version = session.scalar(
            select(RetrievalSourceVersion)
            .join(RetrievalSource, RetrievalSource.id == RetrievalSourceVersion.source_id)
            .where(RetrievalSourceVersion.id == event.source_version_id,
                   RetrievalSource.project_id == project_id)
        )
        if (not source_version or source_version.sha256 != event.source_version_sha256
                or source_version.sha256 != digest(source_version.manifest)
                or not verify_retrieval_query(event)):
            raise ValueError("Retrieval query provenance failed its integrity check")
        return page(request, "retrieval_query.html", project=project, event=event,
                    source_version=source_version)

    @app.post("/p/{project_id}/prompt-test")
    async def prompt_test(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        study = scoped(session, Study, str(form["study_id"]), project_id)
        selection = scoped(session, Selection, str(form["selection_id"]), project_id)
        job = plan_prompt_test(session, project, study, selection, provider_from(form), int(str(form.get("limit", "5"))))
        audit(session, "development_prompt_test_prepared", project_id, request.state.user.id,
              job_id=job.id, selection_id=selection.id, study_id=study.id)
        return redirect(f"/p/{project_id}/jobs/{job.id}")

    @app.get("/p/{project_id}/prompt-test/compare")
    async def compare_prompt_tests(project_id: str, request: Request, left: str, right: str,
                                   session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        if left == right:
            raise ValueError("Choose two different prompt tests")
        first, second = scoped(session, Job, left, project_id), scoped(session, Job, right, project_id)
        if any(job.kind != "annotation" or job.config.get("run_type") != "development_prompt_test"
               for job in (first, second)):
            raise ValueError("Both jobs must be development prompt tests")
        first_config, second_config = first.config, second.config
        if (first_config.get("selection_id") != second_config.get("selection_id")
                or first_config.get("record_ids") != second_config.get("record_ids")):
            raise ValueError("Prompt tests must use the same frozen development selection and identical record order")
        if first_config.get("study_sha256") != second_config.get("study_sha256"):
            raise ValueError("Prompt tests must use the same published codebook version")
        items_by_job = {}
        for job in (first, second):
            items_by_job[job.id] = {item.record_id: item for item in session.scalars(
                select(Item).where(Item.job_id == job.id)
            )}
        rows = []
        for record_id in first_config["record_ids"]:
            record = project_record(session, project_id, record_id)
            pair = [items_by_job[job.id].get(record_id) for job in (first, second)]
            outcome_keys = {"values", "errors", "error", "error_type", "abstention_reason", "refusal_reason"}
            outcomes = [({key: item.result.get(key) for key in outcome_keys if key in item.result}
                         if item else None) for item in pair]
            rows.append({"record": record, "left": pair[0], "right": pair[1],
                         "same_outcome": bool(pair[0] and pair[1] and pair[0].status == pair[1].status
                                               and outcomes[0] == outcomes[1])})
        return page(request, "prompt_compare.html", project=project, left=first, right=second, rows=rows)

    @app.post("/p/{project_id}/draft-ai")
    async def draft_ai(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        job = prepare_drafting(session, project, provider_from(await request.form()))
        return redirect(f"/p/{project_id}/jobs/{job.id}")

    @app.post("/p/{project_id}/assign")
    async def assign_records(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        study = scoped(session, Study, str(form["study_id"]), project_id)
        selection = scoped(session, Selection, str(form["selection_id"]), project_id)
        user_id = str(form["user_id"])
        member = session.scalar(select(Member).where(Member.project_id == project_id, Member.user_id == user_id))
        if user_id != project.owner_id and not member:
            raise ValueError("Assign to a project member")
        assign(session, project_id, study, selection.record_ids, user_id)
        return redirect(f"/p/{project_id}?tab=annotate")

    @app.get("/p/{project_id}/assignments/{assignment_id}")
    async def workspace(project_id: str, assignment_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id)
        assignment = scoped(session, Assignment, assignment_id, project_id)
        if assignment.user_id != request.state.user.id:
            raise HTTPException(403, "This assignment belongs to another annotator")
        study, record = session.get(Study, assignment.study_id), session.get(Record, assignment.record_id)
        history = list(session.scalars(select(Annotation).where(Annotation.assignment_id == assignment.id).order_by(Annotation.revision.desc())))
        prediction = session.get(Item, assignment.prediction_id) if assignment.prediction_id else None
        values = history[0].values if history else prediction.result.get("values", {}) if prediction else {}
        return page(request, "workspace.html", project=project, assignment=assignment, study=study, record=record, values=values, history=history, prediction=prediction)

    @app.post("/p/{project_id}/assignments/{assignment_id}")
    async def save_workspace(project_id: str, assignment_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id)
        assignment = scoped(session, Assignment, assignment_id, project_id)
        if assignment.user_id != request.state.user.id:
            raise HTTPException(403, "This assignment belongs to another annotator")
        form = await request.form()
        study = session.get(Study, assignment.study_id)
        assert study
        version = save_annotation(session, assignment, form_values(form, study.config), int(str(form["revision"])), form.get("action") == "submit", request.state.user.id)
        if request.headers.get("x-autosave") == "1":
            return JSONResponse({"revision": version.revision, "status": version.status})
        return redirect(f"/p/{project_id}/assignments/{assignment_id}")

    @app.post("/p/{project_id}/runs")
    async def new_run(project_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form()
        study = scoped(session, Study, str(form["study_id"]), project_id)
        selection = scoped(session, Selection, str(form["selection_id"]), project_id)
        job = plan_run(session, project_id, study, selection, provider_from(form), int(str(form.get("limit", "5"))))
        return redirect(f"/p/{project_id}/jobs/{job.id}")

    @app.get("/p/{project_id}/jobs/{job_id}")
    async def job_page(project_id: str, job_id: str, request: Request, record_id: str | None = None,
                       page_number: int = 1, page_size: int = 50,
                       session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        job = scoped(session, Job, job_id, project_id)
        if page_number < 1 or page_size not in {25, 50, 100}:
            raise HTTPException(400, "Choose a valid item page and page size (25, 50, or 100)")
        item_query = select(Item).where(Item.job_id == job.id)
        total_items = session.scalar(select(func.count(Item.id)).where(Item.job_id == job.id)) or 0
        total_pages = max(1, (total_items + page_size - 1) // page_size)
        page_number = min(page_number, total_pages)
        items = list(session.scalars(
            item_query.order_by(Item.created, Item.id)
            .offset((page_number - 1) * page_size).limit(page_size)
        ))
        counts = dict(session.execute(
            select(Item.status, func.count(Item.id)).where(Item.job_id == job.id).group_by(Item.status)
        ).all())
        selection = session.get(Selection, job.config.get("selection_id")) if job.kind == "annotation" else None
        can_prepare_alternative = bool(selection and selection.purpose in {"development", "annotation"})
        return page(request, "job.html", project=project, job=job,
                    items=items, counts=counts,
                    total_items=total_items, completed_count=total_items - counts.get("pending", 0) - counts.get("inflight", 0),
                    page_number=page_number, page_size=page_size, total_pages=total_pages,
                    can_prepare_alternative=can_prepare_alternative,
                    record_id=record_id,
                    prompt_inspection=prompt_test_inspection(session, job, record_id))

    @app.post("/p/{project_id}/jobs/{job_id}/action")
    async def job_action(project_id: str, job_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        job = scoped(session, Job, job_id, project_id)
        session.refresh(job, with_for_update=True)
        form = await request.form()
        action = str(form["action"])
        if job.kind not in {"annotation", "drafting", "connection", "export"}:
            raise ValueError("Invalid job type")
        if action == "start" and job.kind in {"annotation", "drafting", "connection"}:
            current_policy = normalize_provider_policy(project.provider_policy)
            frozen_policy = normalize_provider_policy(job.config.get("provider_policy", {}))
            if not current_policy["allow_external_provider"]:
                raise ValueError("External provider submission is disabled by project privacy policy")
            if (digest(current_policy) != digest(frozen_policy)
                    or job.config.get("provider_policy_sha256", digest(frozen_policy)) != digest(frozen_policy)):
                raise ValueError("Project provider policy changed; prepare this request again")
        if action == "start" and job.status == "preview":
            job.status = "queued"
        elif action == "pause" and job.status in {"queued", "running"}:
            job.status = "paused"
        elif action == "resume" and job.status == "paused":
            job.status = "queued"
        elif action == "retry" and job.status in {"needs_attention", "paused"}:
            if form.get("acknowledge") != "yes":
                raise ValueError("Confirm you inspected ambiguous provider activity; retrying may incur another charge")
            for item in session.scalars(select(Item).where(Item.job_id == job.id, Item.status.in_(["ambiguous", "api_failure", "failed"]))):
                item.status, item.available = "pending", 0
            job.status = "queued"
        elif action == "apply_draft" and job.kind == "drafting" and job.status == "completed":
            save_draft(session, project, job.result["draft"], int(job.config["draft_revision"]))
            return redirect(f"/p/{project_id}?tab=study")
        else:
            raise ValueError("Action is not valid for this job state")
        audit(session, "job_" + action, project_id, request.state.user.id, job_id=job.id)
        return redirect(f"/p/{project_id}/jobs/{job_id}")

    @app.post("/p/{project_id}/jobs/{job_id}/alternative-model")
    async def alternative_model_run(project_id: str, job_id: str, request: Request,
                                    session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        source_job = scoped(session, Job, job_id, project_id)
        if source_job.kind != "annotation":
            raise ValueError("Alternative-model runs can only be prepared from annotation jobs")
        form = await request.form()
        if bool(form.get("input_price")) != bool(form.get("output_price")):
            raise ValueError("Enter both alternative-model token prices or leave both blank")
        alternative = plan_alternative_model_run(
            session, source_job, provider_from(form), request.state.user.id,
        )
        return redirect(f"/p/{project_id}/jobs/{alternative.id}")

    @app.get("/p/{project_id}/items/{item_id}")
    async def item_page(project_id: str, item_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        item = session.get(Item, item_id)
        if not item:
            raise HTTPException(404, "Item not found")
        job = scoped(session, Job, item.job_id, project_id)
        attempts = [{"id": a.id, "number": a.number, "status": a.status, "request": a.request, "response": a.response} for a in session.scalars(select(Attempt).where(Attempt.item_id == item.id).order_by(Attempt.number))]
        outcome_labels = {
            "success": "Valid structured response",
            "invalid": "Invalid structured response",
            "refused": "Provider refusal",
            "abstained": "Model abstention",
            "api_failure": "Provider request failure",
            "ambiguous": "Ambiguous provider outcome",
            "failed": "Processing failure",
            "pending": "Pending",
            "inflight": "In progress",
        }
        return page(request, "item.html", project=project, job=job, item=item, attempts=attempts,
                    outcome_label=outcome_labels.get(item.status, item.status.title()))

    @app.post("/p/{project_id}/items/{item_id}/review")
    async def review(project_id: str, item_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        item = session.get(Item, item_id)
        if not item:
            raise HTTPException(404, "Prediction not found")
        job = scoped(session, Job, item.job_id, project_id)
        if job.kind != "annotation" or item.status != "success":
            raise ValueError("Only valid predictions can be reviewed")
        assignment = session.scalar(select(Assignment).where(Assignment.prediction_id == item.id, Assignment.user_id == request.state.user.id))
        if not assignment:
            assignment = Assignment(project_id=project_id, study_id=job.config["study_id"], record_id=item.record_id, user_id=request.state.user.id, prediction_id=item.id)
            session.add(assignment)
            session.flush()
        return redirect(f"/p/{project_id}/assignments/{assignment.id}")

    @app.post("/p/{project_id}/evaluate")
    async def evaluation(project_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form()
        study = scoped(session, Study, str(form["study_id"]), project_id)
        selection = scoped(session, Selection, str(form["selection_id"]), project_id)
        job = scoped(session, Job, str(form["job_id"]), project_id) if form.get("job_id") else None
        comparison_user_id = str(form.get("comparison_user_id", "")) or None
        if bool(job) == bool(comparison_user_id):
            raise ValueError("Select either an AI run or a second annotator")
        result = create_evaluation(session, project_id, study, selection, str(form["reference_user_id"]), job, comparison_user_id)
        session.flush()
        audit(session, "evaluation_created", project_id, request.state.user.id, evaluation_id=result.id)
        return redirect(f"/p/{project_id}?tab=evaluation")

    @app.post("/p/{project_id}/team-agreement")
    async def create_team_agreement_page(project_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form()
        study = scoped(session, Study, str(form["study_id"]), project_id)
        selection = scoped(session, Selection, str(form["selection_id"]), project_id)
        report = create_team_agreement(session, project_id, study, selection)
        session.flush()
        audit(session, "team_agreement_created", project_id, request.state.user.id,
              evaluation_id=report.id, selection_id=selection.id, study_id=study.id)
        return redirect(f"/p/{project_id}/team-agreement/{report.id}")

    @app.get("/p/{project_id}/team-agreement/{evaluation_id}")
    async def team_agreement_page(project_id: str, evaluation_id: str,
                                  request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        report = team_agreement_report(session, project_id, evaluation_id)
        return page(request, "team_agreement.html", project=project, **report)

    @app.get("/p/{project_id}/evaluations/{evaluation_id}/metrics")
    async def evaluation_metrics(project_id: str, evaluation_id: str, request: Request,
                                 field: str | None = None, reference: str | None = None,
                                 predicted: str | None = None, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        inspection = evaluation_metric_slice(session, project_id, evaluation_id, field, reference, predicted)
        return page(request, "evaluation_metrics.html", project=project, **inspection)

    @app.get("/p/{project_id}/evaluations/{evaluation_id}/records/{record_id}")
    async def evaluation_record(project_id: str, evaluation_id: str, record_id: str,
                                request: Request, job_id: str | None = None,
                                session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        inspection = evaluation_record_inspection(
            session, project_id, evaluation_id, record_id, run_job_id=job_id,
        )
        return page(request, "evaluation_record.html", project=project, **inspection)

    @app.get("/p/{project_id}/evaluations/{evaluation_id}/methods-report")
    async def evaluation_methods_report(project_id: str, evaluation_id: str,
                                       request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        report = build_methods_report(session, project_id, evaluation_id)
        return Response(
            content=report,
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="methods-report-{evaluation_id[:8]}.md"'},
        )

    @app.get("/p/{project_id}/adjudication")
    async def adjudication_page(project_id: str, request: Request, evaluation_id: str | None = None,
                                field: str | None = None, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        queue = adjudication_queue(session, project_id, evaluation_id, field)
        for row in queue["rows"]:
            row["adjudicator_candidates"] = adjudicator_candidates(
                session, project_id, {row["reference_user_id"], row["comparison_user_id"]}
            )
        return page(request, "adjudication.html", project=project, **queue)

    @app.post("/p/{project_id}/adjudication/assign")
    async def assign_adjudicator(project_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form()
        evaluation_id = str(form.get("evaluation_id", ""))
        assign_adjudication(session, project_id, evaluation_id, str(form.get("record_id", "")),
                            str(form.get("adjudicator_id", "")), request.state.user.id)
        session.flush()
        return redirect(f"/p/{project_id}/adjudication?evaluation_id={evaluation_id}")

    @app.get("/p/{project_id}/adjudications/{adjudication_id}")
    async def adjudication_workspace(project_id: str, adjudication_id: str, request: Request,
                                     session: Session = Depends(context)):
        project = project_access(session, request, project_id)
        adjudication = scoped(session, Adjudication, adjudication_id, project_id)
        can_edit = adjudication.assigned_user_id == request.state.user.id
        if not can_edit and not request.state.manager:
            raise HTTPException(403, "This adjudication is assigned to another team member")
        evaluation = scoped(session, Evaluation, adjudication.evaluation_id, project_id)
        study = session.get(Study, evaluation.manifest.get("study_id"))
        record = project_record(session, project_id, adjudication.record_id)
        reference = session.get(Annotation, adjudication.reference_annotation_id)
        comparison = session.get(Annotation, adjudication.comparison_annotation_id)
        if not study or not reference or not comparison:
            raise HTTPException(404, "Frozen source labels or codebook are unavailable")
        history = list(session.scalars(select(AdjudicationRevision).where(
            AdjudicationRevision.adjudication_id == adjudication.id
        ).order_by(AdjudicationRevision.revision.desc())))
        current = history[0] if history else None
        return page(request, "adjudication_workspace.html", project=project,
                    adjudication=adjudication, evaluation=evaluation, study=study, record=record,
                    reference=reference, comparison=comparison, history=history, current=current,
                    can_edit=can_edit and adjudication.status != "submitted")

    @app.post("/p/{project_id}/adjudications/{adjudication_id}")
    async def save_adjudication_workspace(project_id: str, adjudication_id: str, request: Request,
                                          session: Session = Depends(context)):
        project_access(session, request, project_id)
        adjudication = scoped(session, Adjudication, adjudication_id, project_id)
        form = await request.form()
        evaluation = scoped(session, Evaluation, adjudication.evaluation_id, project_id)
        study = session.get(Study, evaluation.manifest.get("study_id"))
        if not study or study.project_id != project_id:
            raise HTTPException(404, "Adjudication codebook is unavailable")
        save_adjudication(
            session, project_id, adjudication, request.state.user.id,
            form_values(form, study.config),
            str(form.get("rationale", "")), int(str(form.get("revision", "0"))),
            str(form.get("action", "")) == "submit",
        )
        session.flush()
        return redirect(f"/p/{project_id}/adjudications/{adjudication.id}")

    @app.post("/p/{project_id}/references")
    async def references(project_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form(max_part_size=MAX_UPLOAD)
        study = scoped(session, Study, str(form["study_id"]), project_id)
        version_id = str(form["version_id"])
        upload = form["file"]
        rows = parse_upload("references.jsonl", await upload.read(MAX_UPLOAD + 1))
        seen = set()
        for row in rows:
            external_id = str(row.get("external_id", ""))
            if external_id in seen:
                raise ValueError("Duplicate reference ID")
            seen.add(external_id)
            record = session.scalar(select(Record).where(Record.version_id == version_id, Record.external_id == external_id))
            if not record:
                raise ValueError(f"Unknown reference record: {external_id}")
            project_record(session, project_id, record.id)
            assign(session, project_id, study, [record.id], request.state.user.id)
            session.flush()
            assignment = session.scalar(select(Assignment).where(Assignment.study_id == study.id, Assignment.record_id == record.id,
                                       Assignment.user_id == request.state.user.id, Assignment.prediction_id == ""))
            assert assignment
            if assignment.revision:
                raise ValueError("Reference import cannot overwrite existing annotations")
            save_annotation(session, assignment, row.get("values"), 0, True, request.state.user.id)
        audit(session, "references_imported", project_id, request.state.user.id, count=len(rows), source_sha256=digest(rows))
        return redirect(f"/p/{project_id}?tab=evaluation")

    @app.post("/p/{project_id}/exports")
    async def export(project_id: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        form = await request.form()
        study = scoped(session, Study, str(form["study_id"]), project_id)
        prediction_job = scoped(session, Job, str(form["job_id"]), project_id) if form.get("job_id") else None
        privacy_options = None
        if form.get("privacy_options_submitted") == "yes":
            privacy_options = {
                key: form.get(key) == "on"
                for key in (
                    "include_source_text", "include_metadata", "include_identifiers",
                    "include_free_text_values", "include_prompt_content",
                    "include_provider_provenance",
                )
            }
        job = plan_export(
            session, project_id, study, str(form["source"]),
            str(form.get("user_id", "")) or None, prediction_job,
            privacy_options=privacy_options,
        )
        audit(session, "export_requested", project_id, request.state.user.id, job_id=job.id)
        return redirect(f"/p/{project_id}/jobs/{job.id}")

    @app.get("/p/{project_id}/exports/{job_id}/{filename}")
    async def download(project_id: str, job_id: str, filename: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        job = scoped(session, Job, job_id, project_id)
        if job.kind != "export" or job.status != "completed" or filename not in {"annotations.csv", "annotations.jsonl", "methods-report.md", "research-package.zip"}:
            raise HTTPException(404, "Export not available")
        if export_artifacts_expired(project, job):
            raise HTTPException(404, "Export has expired under the project retention policy")
        try:
            path = export_artifact_folder(job.id) / filename
        except ValueError as exc:
            raise HTTPException(404, "Export artifact path is invalid") from exc
        if not path.is_file():
            raise HTTPException(404, "Artifact missing from storage")
        return FileResponse(path, filename=filename)

    @app.post("/p/{project_id}/exports/{job_id}/delete-artifacts")
    async def delete_export_artifacts(project_id: str, job_id: str, request: Request,
                                      session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        job = scoped(session, Job, job_id, project_id)
        if job.kind != "export" or job.status != "completed":
            raise HTTPException(404, "Completed export not found")
        form = await request.form()
        if str(form.get("confirm_delete", "")) != "yes":
            raise ValueError("Confirm deletion of this export's generated files")

        try:
            remove_export_artifact_folder(job.id)
        except ValueError as exc:
            raise HTTPException(404, "Export artifact path is invalid") from exc
        job.result = {**job.result, "artifacts_deleted_at": time.time()}
        audit(session, "export_artifacts_deleted", project_id, request.state.user.id,
              job_id=job.id)
        return redirect(f"/p/{project_id}/jobs/{job.id}")

    @app.get("/settings")
    async def connection_page(request: Request, session: Session = Depends(context)):
        if not request.state.user.admin:
            raise HTTPException(403, "Administrator permission required")
        return page(request, "settings.html", connections=connection_status(), projects=list(session.scalars(select(Project))), users=list(session.scalars(select(User))))

    @app.post("/settings/test")
    async def connection_test(request: Request, session: Session = Depends(context)):
        if not request.state.user.admin:
            raise HTTPException(403, "Administrator permission required")
        form = await request.form()
        project_id = str(form["project_id"])
        project = project_access(session, request, project_id, True)
        policy = normalize_provider_policy(project.provider_policy)
        if not policy["allow_external_provider"]:
            raise ValueError("External provider submission is disabled by project privacy policy")
        job = Job(project_id=project_id, kind="connection", config={"provider": provider_from(form), "request": {
            "system": "Return the requested JSON object.", "user": "Return ok=true.",
            "schema": {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}},
            "provider_policy": policy, "provider_policy_sha256": digest(policy)})
        session.add(job)
        session.flush()
        session.add(Item(job_id=job.id, record_id=None))
        return redirect(f"/p/{project_id}/jobs/{job.id}")

    @app.post("/settings/users")
    async def create_user(request: Request, session: Session = Depends(context)):
        if not request.state.user.admin:
            raise HTTPException(403, "Administrator permission required")
        form = await request.form()
        username = str(form["username"]).strip().lower()
        if not username or len(username) > 100 or session.scalar(select(User).where(User.username == username)):
            raise ValueError("Choose a unique username of at most 100 characters")
        session.add(User(username=username, password=hash_password(str(form["password"]), 12), admin=False))
        audit(session, "user_created", actor=request.state.user.id, username=username)
        return redirect("/settings")

    return app
