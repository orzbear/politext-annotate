# Development status and handoff

This document is the starting point for the next developer or coding agent. Read it before extending the application.

## Current final beta rehearsal

The end-user workflow is documented in [USER_GUIDE.md](USER_GUIDE.md), and the staged private 1,000-record Hansard rehearsal is in [FINAL_BETA_REHEARSAL.md](FINAL_BETA_REHEARSAL.md). A deterministic helper prepared an unlabelled sample under ignored `data/`. An opt-in Chromium workflow imported all 1,000 records into isolated SQLite, configured representative policy/hostility studies, previewed a prompt, and confirmed held-out blocking; no live-provider request or active-workspace database change occurred. The current full suite passes (110 passed, 2 skipped: optional PostgreSQL and opt-in real-text browser acceptance; both were run separately with passing results). Disposable PostgreSQL workflow/migration, container health, and synthetic DB/artifact restore checks also pass. This workflow sample cannot support accuracy claims.

## What this repository is

`political-text-annotator` is intended to be a standalone, corpus-neutral application for social-science text research. It is deliberately separate from the parent Hansard application.

The target workflow is:

`import prepared text â†’ define codebook/schema â†’ select development and held-out records â†’ human annotation â†’ configure prompts and provider â†’ run AI annotation â†’ review/evaluate â†’ export a reproducible package`

The application uses FastAPI, Jinja/HTMX-style server-rendered pages, PostgreSQL, SQLAlchemy, and a separate worker process. SQLite is supported for small local tests only.

## Current product direction

The project is focused on interactive, reproducible development and validation of LLM-based text measurements. See [PRODUCT_PLAN.md](PRODUCT_PLAN.md) for the product and research design. Use [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md) before starting work and record evidence at each phase gate. Phases 1–6 are complete for their defined private-development and synthetic-acceptance scope. Phase 7 implementation and its formative real-text pilot evidence are complete: run monitoring, explicit alternative-model previews, provider opt-out, outbound and stored-data redaction, export/project retention and deletion, export privacy choices, methods reporting, and deployment documentation are implemented. Phase 7's audited Australian Hansard pilot used existing human references and model runs; it is documented without copying corpus text. Its evaluation sample has since been compared across configurations, so a fresh locked holdout and double-coded reference set are still needed for confirmatory claims. Phase 4 adds experiment comparisons tied to frozen development samples and exact independent reference revisions, plus held-out reuse and fresh-sample safeguards. Phase 5 adds frozen disagreement review, third-party adjudication with immutable revisions, original-label preservation, confusion-matrix and record-level inspection of source text/evidence/annotation history and AI prompt/request details, methods reports, and team-level pairwise agreement reports pinned to exact submitted annotation revisions. Phase 6 adds immutable labelled-development-example sources, lexical/semantic/hybrid ranking, researcher pins and category balancing, persisted retrieval provenance, segmentation/context windows, and a matched no-example/fixed-example/retrieved-example preview workflow with paired evaluation and passage inspection. Retrieval checks exclude target IDs/text, duplicate text, held-out records, and sibling segments from the same source document, including pins. Cost deltas require available usage and pricing data. PostgreSQL v10 migration and the full PostgreSQL workflow have been verified locally against disposable PostgreSQL 16. Real retrieval-quality validation remains a gap.

## Implemented in the current MVP

- Docker Compose services for PostgreSQL, web, and worker processes.
- Explicit database initialization through `pta init`.
- Password login, sessions, CSRF checks, administrator accounts, project membership, and project roles.
- CSV, JSONL, and TXT import with UTF-8 checks, duplicate-ID diagnostics, metadata mapping, text hashes, and immutable dataset versions.
- Generic text records. No Hansard speaker-turn table or parliamentary field is required.
- Declarative study drafts with single choice, multiple choice, Boolean, ordinal, short text, long text, and evidence fields.
- Codebook guidance validation for definitions, inclusion and exclusion rules, examples, and study-level ambiguity decisions, in both the visual editor and server-side JSON/YAML path.
- Measurement-level metadata inferred and validated from each field type, with backward-compatible defaults for older draft configurations.
- Conditional visibility and requirements based on an earlier Boolean, single-choice, or ordinal field; inactive values are cleared and the conditions survive configuration export.
- Draft-to-published and published-to-published codebook comparison. Published study configurations remain immutable and addressable by full SHA-256 hash.
- AI runs freeze their study ID, full configuration, and SHA-256 hash; the job page links to the exact published version used. Project managers can disable annotation/drafting/connection requests to external providers or configure case-insensitive literal redactions for rendered messages. Migration v8 preserves the existing allow behavior for upgraded projects; queued jobs are blocked if policy changes before submission. Policy terms are omitted from audit details and export provenance.
- AI codebook proposals are reviewed and applied to the editable draft only; publication remains a separate manual action.
- Modular system/user prompt sections with explicit separators; legacy templates remain byte-for-byte identical when compiled. Prompt previews show compiled messages rendered for a development record. Researchers can prepare a saved-prompt test on up to 50 records from a development selection, inspect each target's text, metadata, examples, codebook, context, provider, model, generation settings, and exact request individually, then explicitly start it. The preview, drafting, and test preparation routes reject held-out record IDs/text hashes and duplicate texts before any provider submission. Researchers can compare two frozen prompt configurations only on the same selection, ordered record sample, and published codebook; comparisons show item-level outcomes and provenance and link to detailed request inspection. Each annotation job freezes a content-derived prompt version and per-record request hashes, which the worker verifies before submission and includes in item results. Per-record inspection distinguishes valid, invalid, refused, and explicit all-fields-null abstention outcomes. Separate document/retrieved context is not configured yet.
- Experiment groups freeze a development selection ID and ordered record IDs, then allow managers to add annotation runs using that same sample. Grouped runs may vary codebook, prompt, provider, model, context, or generation configuration. Detail reports classify repeated and model/configuration variants, pin compatible independent reference revisions, withhold shared metrics for incompatible codebooks, and show per-record outcomes, request hashes, missing/invalid output, reported usage estimates, latency, and supported score intervals. Frozen comparisons also summarize all run pairs by status agreement, jointly valid coverage, and per-field exact label stability when codebook hashes match; differing definitions suppress label agreement, which is descriptive rather than validity. Held-out evaluation flags first use and reuse; after tuning, it rejects the old sample and new selections exclude evaluated text hashes. Additive migrations v2 and v3 add experiment grouping and attempt completion timestamps. Experiment-group metadata is not yet included in research ZIP exports.
- Managers can inspect categorical confusion matrices and click development/annotation matrix cells to view matching record IDs, paired values, and pinned annotation/prediction identifiers. Inspection uses the exact versions pinned in each frozen evaluation. The record view shows source text, evidence values and offsets, pinned annotation revisions and their history; AI comparisons also show model/provider output, frozen prompt configuration, and the stored rendered request/attempt. For Phase 6 controlled retrieval comparisons, it additionally resolves the selected run and inspects versioned retrieved passages. Held-out reports show aggregate matrices only; record-level slices and details are blocked to protect the validation sample.
- Managers can open a read-only disagreement queue from a frozen two-annotator evaluation and filter disagreements by codebook field. It uses the exact annotation version IDs in the evaluation manifest, so later annotator edits do not change what the queue compares.
- Managers assign queued disagreements to a third eligible project member. The assigned adjudicator sees the source text and exact frozen labels, saves append-only draft revisions, and submits a final decision with a required rationale. Submitted decisions cannot be edited; the original independent annotation revisions are never overwritten. Schema migration v4 adds the adjudication assignment and revision tables.
- Managers can freeze team-level agreement across three or more annotators from a selected sample. The aggregate report uses each pair's overlapping submitted human labels, pins every compared annotation revision, reports pair coverage and field-appropriate pairwise means, and does not expose record IDs, source text, or individual labels. Free-text fields require manual review; pairwise means are not a multi-rater reliability coefficient.
- Managers can create immutable versioned labelled-development-example sources. Each version references one published study, development selection, dataset version and chosen annotator's exact submitted revision IDs/hashes/values, with ordered record and text hashes and a manifest SHA-256. Held-out, duplicate-text and incompletely labelled samples are blocked. `political_annotator.retrieval.retrieve_examples` provides deterministic BM25 lexical ranking and cosine semantic/hybrid ranking over verified source versions, supports ordered researcher pins, and can balance remaining results over one scalar categorical label. Retrieval requires a separate same-version development target selection; source and target records and text hashes must be disjoint, both selections are checked for held-out and within-selection duplicate text, sibling records sharing a parent document are excluded, and target IDs/hashes are automatically excluded even from pinned results. The manager-only query workflow persists target/query parameters, pinned source-version and target-selection hashes, selected annotation/text revisions, ranking, exact rendered example context, and content hashes in migration v6. A controlled three-condition experiment freezes retrieved passages into the prediction config/result and allows error-view inspection. Query text and context contain corpus text and labels, remain database-only, and are manager-inspectable; retrieval passage text is excluded from research ZIP reports and packages. The methods report includes the authored retrieval query and source version provenance. The export package omits raw prompt examples, retrieved passage text, and rendered preview content from its run snapshot. Semantic/hybrid vectors are caller supplied; no embedding provider is called. A held-out final-validation workflow, retrieval/context retention controls remain open.
- Managers can derive paragraph or sentence child records into a new immutable dataset version. Migration v7 adds nullable parent ID, segment index, source-text offsets, and segmentation hash fields; existing records are retained unchanged. The segmentation manifest pins ordered child IDs, parent IDs and text hashes, offsets, child hashes, and deterministic strategy version. The records view shows parent/offset provenance and bounded adjacent-unit windows drawn from that parent. Sentence splitting is heuristic; review segments before selection and annotation. Sibling-segment leakage is blocked by source/target checks and also rejects pinned siblings.
- Development and held-out selections with seed-based deterministic ordering.
- Leakage protection based on both record IDs and text hashes.
- Human assignments, drafts, revisions, submitted annotations, autosave, and concurrent revision checks.
- OpenAI and Gemini structured-output request adapters.
- Previewable AI runs with model/provider/generation settings frozen into the job.
- Durable worker items and attempts, pause/resume, retries, and ambiguous network outcome states.
- Job monitors show resolved-item and status counts, refresh queued/running jobs every ten seconds, and paginate item history. Managers can prepare a separate same-provider alternative-model preview with the source run's exact targets, codebook, prompt, examples and generation settings; request hashes and optional price-based estimates are recalculated, provenance links to the source run, and the preview requires an explicit start. Held-out jobs cannot spawn alternative runs.
- Managers can explicitly delete the generated files for a completed export. The action is confirmed, constrained to that job's artifact directory, verified after deletion, and audited; the export job/provenance remain. This action does not delete database records, annotations, retrieval context, provider attempts, or other job artifacts.
- Managers can configure export-file retention to 7, 30, 90, or 365 days, or keep files until manually deleted. Migration v9 leaves existing projects at indefinite retention. Expired downloads are denied immediately; a running worker removes expired export directories at most five minutes after its last check and preserves job/provenance records. This does not cover database-held research/provider data or non-export job artifacts.
- Managers can configure whole-project data retention to 30/90/180/365/730 days or indefinitely. Migration v10 defaults existing projects to indefinite retention; saving/re-saving starts/resets the project deadline. At expiry, app access is blocked and the worker pauses queued jobs, waits for in-flight work, then uses the verified project-erasure service for all database rows and job artifact directories. User accounts and separate backups remain. This is whole-project retention; selective per-entity retention is not implemented.
- Managers can explicitly apply configured literal terms to stored metadata, prompt configurations, job/request/response data, and retrieval events after exact project-name confirmation. Active work blocks redaction; generated files are deleted and unstarted previews invalidated. Retrieval-event hashes are recomputed, but other historical content hashes and frozen reports may no longer describe rewritten content. Independent database/artifact backups are not scrubbed. Export jobs now freeze six privacy choices for generated files; settings do not alter stored source rows.
- Managers can permanently erase a whole project after entering its exact name and checking a confirmation box. The service blocks queued/running and in-flight jobs, removes the complete project-linked database graph and all job artifact directories, and leaves user accounts plus a minimal global audit marker containing actor/project IDs and deletion counts, but no corpus content. Database/artifact backups are separate copies and are not erased; automated expiration of database-held research/provider data is still unimplemented.
- AI prediction review using the human annotation interface.
- Categorical, ordinal, Boolean, multilabel, and evidence evaluation metrics.
- CSV, JSONL, and ZIP research exports with provenance and SHA-256 manifests. The ZIP also includes a methods report that summarizes corpus/unit, sampling, codebook, prompt/model, retrieval, aggregate validation, and final-label source from frozen provenance.
- Automated tests cover provider contracts, authorization boundaries, worker retries and recovery, export integrity, and the full research workflow. A Chromium test exercises login, import, study editing, prompt preview, annotation, mocked AI processing, two-prompt comparison and experiment grouping, evaluation, and ZIP download.
- A synthetic municipal rapid-bus stance codebook and acceptance examples are available at `tests/fixtures/phase2_transport_stance.json`. This fixture supports Codebook Studio acceptance only; it is not independently validated for substantive research.

## Known gaps before public or production use

These are real follow-up tasks, not optional polish.

### Repository and release

- Git is already initialised locally. Public distribution remains a separate release decision.
- A Windows Tkinter launcher now guides local Compose setup, administrator creation, optional provider-key settings, sample-project loading, start/open/stop actions, and reuse of existing volumes. Existing-account mode hides password fields; a separate option creates another administrator. The window reports whether an OpenAI or Gemini key is configured. Setup and existing-workspace start automatically open the browser after health succeeds. It requires Python 3.12 in addition to Docker Desktop and is not yet packaged as a standalone executable. Docker engine recovery, port selection, account-recovery flows, and automated GUI acceptance need further validation.
- The owner has chosen to keep the repository private and unlicensed for now. No license file or SPDX license metadata is present; do not redistribute or publish it. See [RELEASE_POLICY.md](RELEASE_POLICY.md) and [RELEASE_REVIEW.md](RELEASE_REVIEW.md).
- A pre-1.0 versioning policy and initial unreleased [CHANGELOG.md](CHANGELOG.md) are documented; `pyproject.toml` remains at `0.1.0`, with no release tags.
- `requirements.lock` is stale against the active environment (21 version mismatches and one missing pinned build dependency); refresh it and review exact-version licenses/notices before release.
- A limited filtered-snapshot install and archive inspection passed, but a fully isolated dependency install and archive review from a clean release commit remain outstanding. Hosting visibility could not be checked locally; verify the remote remains private.

### Deployment

- Docker image build, PostgreSQL 16 startup and health, explicit schema initialization, end-to-end research workflow, v9-to-v10 migration, and a synthetic PostgreSQL/artifact-volume restore drill have been verified.
- [OPERATIONS.md](OPERATIONS.md) documents Compose setup, HTTPS proxy/access boundaries, secure cookie configuration, and PostgreSQL/artifact backup and restore procedures. Real-workspace restore, container restart recovery, production HTTPS, encrypted off-host backups, and recovery timing remain unverified.
- Decide whether the worker needs a process supervisor, container health checks, and resource limits for large datasets.
- Test startup, restart, migration, and backup recovery against a clean PostgreSQL database.

### Testing and reliability

- Expand PostgreSQL integration coverage from the current full workflow to every persistence service, and test concurrent claims against PostgreSQL's `SKIP LOCKED` behavior.
- Extend authorization and worker tests to cover broader role-management cases, concurrent requests, and repeated execution under PostgreSQL.
- Provider contract tests use mocked OpenAI and Gemini transports for valid and malformed output, refusals, rate limits, timeouts, server errors, and schema rejection. Real provider compatibility and billing remain opt-in acceptance work.
- Export integrity tests verify the package member list, every manifest checksum, snapshot digest, study hash, and prediction provenance.
- Strict mypy is not currently passing. The CI gate currently uses pytest, Ruff, and compilation; either complete the type annotations or explicitly document a relaxed typing policy.

### Product behavior

- YAML parsing errors still use the general error page; a field-specific YAML editor and clearer import feedback remain future interface work.
- Job status polling and run-item pagination are implemented. Streaming progress and pagination/filtering for large datasets, assignments, and audit events remain future interface work.
- Add project-level import of an existing study configuration and safe export/import of a complete project configuration.
- Add explicit review queues, adjudication, disagreement resolution, and agreement workflows if research teams need them beyond pairwise evaluation.
- Add reference-label import for richer formats and better validation against the selected study schema.
- Add cost tracking from actual provider usage, with provider-specific pricing timestamps and currency handling.
- Add provider capability discovery or compatibility warnings before allowing unsupported generation settings.
- Add per-entity retention where researchers need different lifetimes. Whole-project retention/erasure exists; database/artifact backups are unaffected.
- Deployment and recovery boundaries are documented in [OPERATIONS.md](OPERATIONS.md), including HTTPS proxy settings, explicit migrations, paired PostgreSQL/artifact backups, restore commands, and unverified operational acceptance tasks. A synthetic isolated restore drill passed; real-workspace restore and production operations remain unverified.

### AI-assisted codebook drafting

- The drafting flow is opt-in, uses selected development examples, and produces a proposal that can only update the project draft after human review; it does not publish automatically. A side-by-side proposal diff remains future interface work.
- Ensure all drafting examples are selected from development data and never from held-out data.
- Add provenance showing exactly which examples and prompt version produced each draft.
- Never auto-publish an AI-generated codebook or prompt.

### Security, privacy, and research governance

- Conduct an application security review before hosting sensitive political texts.
- Confirm provider data-retention and training terms for each institution and study.
- Extend provider privacy controls to schema descriptions/choice labels if needed.
- Review export defaults for personal information, annotator identity, free-text notes, and quoted source material.
- Add institutional guidance for source licences, human-subjects review, consent, and political data privacy where applicable.
- The retrospective Australian Hansard pilot is formative only. Its evaluation sample was compared across configurations and is not an untouched final holdout; independent double-coding and a fresh rights-cleared confirmatory sample are still required before substantive claims. See [PHASE7_PILOT_REPORT.md](PHASE7_PILOT_REPORT.md).

## Validation currently performed

From the local development environment:

```powershell
$env:PYTHONPATH = "src"
python -m pytest -q tests
python -m ruff check src tests
python -m compileall -q src
docker compose --env-file .env.example -f compose.yaml config
```

The Phase 1 suite passes with SQLite and an isolated PostgreSQL 16 test database; the browser workflow uses Chromium, synthetic records, and a mocked provider. Ruff and compilation pass. A Docker image build and local PostgreSQL service smoke test also passed. The PostgreSQL workflow test is opt-in through `PTA_TEST_POSTGRES_URL` and refuses database names that do not end in `_test`; CI supplies its own disposable `pta_test` service. Real-provider behavior, deployment recovery, and production controls remain unverified. See [ACCEPTANCE_TESTING.md](ACCEPTANCE_TESTING.md) and [NEXT_STEPS.md](NEXT_STEPS.md).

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
3. Add integration/browser tests for import â†’ study â†’ assignment â†’ annotation â†’ AI pilot â†’ evaluation â†’ export.
4. Harden worker/provider recovery and run small real-provider smoke tests.
5. Improve the study editor and project configuration import/export.
6. Complete deployment, privacy, backup, and security documentation before inviting external researchers.
