"""Browser application. Project-scoped service operations share a transaction."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from collections import Counter
from copy import deepcopy
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware

from political_annotator.db import (
    Annotation,
    Assignment,
    Attempt,
    Dataset,
    DatasetVersion,
    Evaluation,
    Item,
    Job,
    Login,
    Member,
    Migration,
    Project,
    Record,
    Selection,
    Study,
    User,
    artifact_root,
    audit,
    database,
    digest,
)
from political_annotator.exports import plan_export
from political_annotator.ingest import (
    MAX_COMBINED_UPLOAD,
    MAX_UPLOAD,
    import_records,
    map_records,
    parse_upload,
)
from political_annotator.presets import available_presets, starter_config
from political_annotator.providers import connection_status, settings
from political_annotator.security import (
    hash_password,
    make_login_csrf,
    random_token,
    token_digest,
    verify_login_csrf,
    verify_password,
)
from political_annotator.services import (
    assign,
    create_evaluation,
    plan_run,
    prepare_drafting,
    project_record,
    publish,
    save_annotation,
    save_draft,
    select_records,
)
from political_annotator.study import form_values, parse_config, render

ROOT = Path(__file__).parent


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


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
        if tab not in {"data", "study", "prompts", "annotate", "runs", "evaluation", "exports", "members"}:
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
        members = list(session.execute(select(Member, User).join(User, Member.user_id == User.id).where(Member.project_id == project_id)))
        owner = session.get(User, project.owner_id)
        people = [owner] + [u for _, u in members if u.id != project.owner_id]
        evaluations = list(session.scalars(select(Evaluation).where(Evaluation.project_id == project_id).order_by(Evaluation.created.desc()))) if manager else []
        return page(request, "project.html", project=project, tab=tab, manager=manager, datasets=datasets,
                    versions=versions, studies=studies, selections=selections, assignments=assignments, jobs=jobs,
                    members=members, people=people, evaluations=evaluations)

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
        return page(request, "records.html", project=project, records=records, version=version, offset=max(0, offset))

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

    @app.post("/p/{project_id}/prompts")
    async def edit_prompts(project_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        form = await request.form()
        config = deepcopy(project.draft)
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
        record = project_record(session, project_id, str(form["record_id"]))
        config = deepcopy(project.draft)
        config["examples"] = [{"record_id": r.id, "text": r.text, "text_sha256": r.text_hash} for r in [project_record(session, project_id, rid) for rid in config["example_ids"]]]
        return page(request, "detail.html", project=project, title="Rendered prompt preview", detail=render(config, record.text, record.metadata_json))

    def provider_from(form) -> dict[str, Any]:
        config = {"provider": str(form["provider"]), "model": str(form["model"]), "generation": json.loads(str(form.get("generation", "{}")))}
        if form.get("input_price") and form.get("output_price"):
            config["pricing"] = {"input_per_million": float(form["input_price"]), "output_per_million": float(form["output_price"])}
        return settings(config)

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
    async def job_page(project_id: str, job_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        job = scoped(session, Job, job_id, project_id)
        items = list(session.scalars(select(Item).where(Item.job_id == job.id).order_by(Item.created)))
        return page(request, "job.html", project=project, job=job, items=items[:200], counts=dict(Counter(i.status for i in items)))

    @app.post("/p/{project_id}/jobs/{job_id}/action")
    async def job_action(project_id: str, job_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        job = scoped(session, Job, job_id, project_id)
        session.refresh(job, with_for_update=True)
        form = await request.form()
        action = str(form["action"])
        if job.kind not in {"annotation", "drafting", "connection", "export"}:
            raise ValueError("Invalid job type")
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

    @app.get("/p/{project_id}/items/{item_id}")
    async def item_page(project_id: str, item_id: str, request: Request, session: Session = Depends(context)):
        project = project_access(session, request, project_id, True)
        item = session.get(Item, item_id)
        if not item:
            raise HTTPException(404, "Item not found")
        scoped(session, Job, item.job_id, project_id)
        attempts = [{"id": a.id, "number": a.number, "status": a.status, "request": a.request, "response": a.response} for a in session.scalars(select(Attempt).where(Attempt.item_id == item.id).order_by(Attempt.number))]
        return page(request, "detail.html", project=project, title="Request attempts", detail={"item_id": item.id, "status": item.status, "attempts": attempts})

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
        job = plan_export(session, project_id, study, str(form["source"]), str(form.get("user_id", "")) or None, prediction_job)
        audit(session, "export_requested", project_id, request.state.user.id, job_id=job.id)
        return redirect(f"/p/{project_id}/jobs/{job.id}")

    @app.get("/p/{project_id}/exports/{job_id}/{filename}")
    async def download(project_id: str, job_id: str, filename: str, request: Request, session: Session = Depends(context)):
        project_access(session, request, project_id, True)
        job = scoped(session, Job, job_id, project_id)
        if job.kind != "export" or job.status != "completed" or filename not in {"annotations.csv", "annotations.jsonl", "research-package.zip"}:
            raise HTTPException(404, "Export not available")
        path = artifact_root() / job.id / filename
        if not path.is_file():
            raise HTTPException(404, "Artifact missing from storage")
        return FileResponse(path, filename=filename)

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
        project_access(session, request, project_id, True)
        job = Job(project_id=project_id, kind="connection", config={"provider": provider_from(form), "request": {
            "system": "Return the requested JSON object.", "user": "Return ok=true.",
            "schema": {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}}})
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
