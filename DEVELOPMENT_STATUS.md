# Development status and handoff

This document is the starting point for the next developer or coding agent. Read it before extending the application.

## What this repository is

`political-text-annotator` is intended to be a standalone, corpus-neutral application for social-science text research. It is deliberately separate from the parent Hansard application.

The target workflow is:

`import prepared text → define codebook/schema → select development and held-out records → human annotation → configure prompts and provider → run AI annotation → review/evaluate → export a reproducible package`

The application uses FastAPI, Jinja/HTMX-style server-rendered pages, PostgreSQL, SQLAlchemy, and a separate worker process. SQLite is supported for small local tests only.

## Current product direction

The project is focused on interactive, reproducible development and validation of LLM-based text measurements. See [PRODUCT_PLAN.md](PRODUCT_PLAN.md) for the product and research design. Use [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md) before starting work and record evidence at each phase gate. The immediate next phase is the baseline and release-safety review, followed by deployment and test foundation work.

## Implemented in the current MVP

- Docker Compose services for PostgreSQL, web, and worker processes.
- Explicit database initialization through `pta init`.
- Password login, sessions, CSRF checks, administrator accounts, project membership, and project roles.
- CSV, JSONL, and TXT import with UTF-8 checks, duplicate-ID diagnostics, metadata mapping, text hashes, and immutable dataset versions.
- Generic text records. No Hansard speaker-turn table or parliamentary field is required.
- Declarative study drafts with single choice, multiple choice, Boolean, ordinal, short text, long text, and evidence fields.
- Versioned study publication with configuration hashes.
- Prompt editing and exact rendered-request previews.
- Development and held-out selections with seed-based deterministic ordering.
- Leakage protection based on both record IDs and text hashes.
- Human assignments, drafts, revisions, submitted annotations, autosave, and concurrent revision checks.
- OpenAI and Gemini structured-output request adapters.
- Previewable AI runs with model/provider/generation settings frozen into the job.
- Durable worker items and attempts, pause/resume, retries, and ambiguous network outcome states.
- AI prediction review using the human annotation interface.
- Categorical, ordinal, Boolean, multilabel, and evidence evaluation metrics.
- CSV, JSONL, and ZIP research exports with provenance and SHA-256 manifests.
- Twelve automated tests, including a browser-route integration workflow from login and CSV upload through task editing, prompting, annotation, AI worker processing, evaluation, and ZIP export.

## Known gaps before public or production use

These are real follow-up tasks, not optional polish.

### Repository and release

- Git is already initialised locally. Public distribution remains a separate release decision.
- Select and add an open-source license. The parent repository intentionally did not make this legal decision.
- Review all dependency versions and generate a clean lock from the final environment.
- Add release/versioning policy and a changelog.

### Deployment

- Docker Compose syntax was checked, but the Docker daemon was unavailable during development, so the image and PostgreSQL startup were not tested here.
- Add a production deployment guide for a VPS or managed container host.
- Add HTTPS/reverse-proxy configuration, secure cookie settings, firewall rules, secret rotation, persistent-volume permissions, and PostgreSQL backup/restore procedures.
- Decide whether the worker needs a process supervisor, container health checks, and resource limits for large datasets.
- Test startup, restart, migration, and backup recovery against a clean PostgreSQL database.

### Testing and reliability

- Add live PostgreSQL integration tests for every persistence service and Playwright browser tests for the complete workflow.
- Add tests for project isolation, role permissions, CSRF rejection, session expiry, import size limits, and export path safety.
- Add tests for worker leasing, concurrent claims, retries, pause/resume, ambiguous provider outcomes, and repeated execution.
- Add provider contract tests with mocked OpenAI and Gemini responses, including refusals, malformed structured output, rate limits, timeouts, and provider schema incompatibilities.
- Add deterministic export tests that unzip packages and verify every checksum; the current end-to-end test verifies ZIP creation/download but not every manifest checksum.
- Strict mypy is not currently passing. The CI gate currently uses pytest, Ruff, and compilation; either complete the type annotations or explicitly document a relaxed typing policy.

### Product behavior

- The schema editor is functional but basic. Improve field editing, choice reordering, conditional-rule editing, YAML import feedback, and validation messages.
- Add browser-side polling or streaming progress for jobs instead of requiring manual refresh.
- Add pagination and filtering for large datasets, assignments, predictions, and audit events.
- Add project-level import of an existing study configuration and safe export/import of a complete project configuration.
- Add explicit review queues, adjudication, disagreement resolution, and agreement workflows if research teams need them beyond pairwise evaluation.
- Add reference-label import for richer formats and better validation against the selected study schema.
- Add cost tracking from actual provider usage, with provider-specific pricing timestamps and currency handling.
- Add provider capability discovery or compatibility warnings before allowing unsupported generation settings.
- Add a documented retention/deletion policy for raw text, prompts, provider responses, annotations, and exported artifacts.

### AI-assisted codebook drafting

- The current drafting flow creates a queued request and an editable proposal. It needs more tests and a clearer review/diff interface before researchers should rely on it.
- Ensure all drafting examples are selected from development data and never from held-out data.
- Add provenance showing exactly which examples and prompt version produced each draft.
- Never auto-publish an AI-generated codebook or prompt.

### Security, privacy, and research governance

- Conduct an application security review before hosting sensitive political texts.
- Confirm provider data-retention and training terms for each institution and study.
- Add configurable redaction or provider exclusion for sensitive metadata.
- Review export defaults for personal information, annotator identity, free-text notes, and quoted source material.
- Add institutional guidance for source licences, human-subjects review, consent, and political data privacy where applicable.

## Validation currently performed

From the local development environment:

```powershell
$env:PYTHONPATH = "src"
python -m pytest -q tests
python -m ruff check src tests
python -m compileall -q src
docker compose --env-file .env.example -f compose.yaml config
```

The 12-test suite, Ruff, and compilation pass. `docker compose config` renders successfully. The end-to-end test uses SQLite and a mocked provider. A live Docker build, PostgreSQL run, real-provider smoke test, and browser test still need to be performed before production use. See [ACCEPTANCE_TESTING.md](ACCEPTANCE_TESTING.md) and [NEXT_STEPS.md](NEXT_STEPS.md).

## Reference to the parent Hansard repository

When the generic implementation is uncertain, inspect the parent repository:

`C:\Users\Orzbear\Desktop\parliament speech annotator`

That repository contains useful, tested patterns. Reuse the ideas and tests, but do not copy Hansard-specific assumptions into this project.

Useful reference areas include:

| Need | Parent reference | What it can teach |
|---|---|---|
| Passwords, sessions, CSRF | `src/hansard_annotator/web/security.py`, `web/auth/` | Password hashing, opaque sessions, login protection, and account behavior. |
| Append-only annotations | `src/hansard_annotator/web/annotations/service.py` | Draft/submission/revision handling and optimistic concurrency. |
| Declarative forms | `web/annotations/validation.py`, `web/annotations/renderer.py` | Server validation and schema-driven form rendering. |
| Project permissions | `src/hansard_annotator/web/projects/permissions.py` | Role checks and project-scoped authorization. |
| AI provider safety | `src/hansard_annotator/llm_eval/providers.py` | Structured provider responses, safe errors, token usage, and API transports. |
| AI checkpoints | `src/hansard_annotator/web/campaigns/` | Durable campaign progress, recovery, and worker orchestration. |
| Evaluation | `src/hansard_annotator/llm_eval/metrics.py`, `adjudication.py` | Research metrics, disagreement analysis, and report structure. |
| Export provenance | `src/hansard_annotator/web/exports/service.py`, `research_exports/` | Deterministic exports, manifests, hashes, and privacy boundaries. |
| Browser tests | `tests/browser/test_phase3_browser.py` | End-to-end authentication and annotation workflow testing. |
| Database migrations | `migrations/versions/` | PostgreSQL migration style and migration test patterns. |

The parent application also contains Hansard-only concepts such as `speaker_turns`, parliamentary chambers, policy-domain field names, hostility schemas, Australian taxonomies, XML preprocessing, and source adapters. Those should become optional adapters or examples, never requirements in this repository.

## Suggested next development sequence

1. Establish the local baseline and verify installation from a clean checkout.
2. Run the complete Docker/PostgreSQL smoke test and fix all deployment issues.
3. Add integration/browser tests for import → study → assignment → annotation → AI pilot → evaluation → export.
4. Harden worker/provider recovery and run small real-provider smoke tests.
5. Improve the study editor and project configuration import/export.
6. Complete deployment, privacy, backup, and security documentation before inviting external researchers.

