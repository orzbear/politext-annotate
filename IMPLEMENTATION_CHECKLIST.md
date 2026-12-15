# Implementation and Validation Checklist

## Purpose

This file controls implementation of [PRODUCT_PLAN.md](PRODUCT_PLAN.md). It prevents the project from advancing on an attractive demo while reliability, research validity, security, privacy, or provenance remains unverified.

The checklist is cumulative. Completed items remain checked with a date, evidence link, and short result. If a gate fails, record the failure and do not mark the gate complete.

## Operating rules

1. Read [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md), [PRODUCT_PLAN.md](PRODUCT_PLAN.md), and [README.md](README.md) before changing the project.
2. Define the user workflow and acceptance evidence before implementing a feature.
3. Keep each change limited to one coherent phase or vertical slice.
4. Add or update automated tests in the same phase as the behavior they cover.
5. Run relevant checks locally before claiming completion.
6. Never use held-out data for prompt, codebook, example, retrieval, or model tuning.
7. Never auto-publish AI-generated codebooks, prompts, labels, or adjudications.
8. Record schema, migration, export, privacy, and compatibility impacts before changing persisted data.
9. Update documentation and this checklist before moving to the next phase.
10. A phase is complete only after its exit gate is satisfied and recorded below.

## Evidence record template

```text
Date:
Owner:
Change or test:
Command or workflow:
Result:
Evidence:
Known limitations:
```

Do not record API keys, private source text, personal information, or sensitive provider responses.

## Phase 0 â€” Baseline and release safety

### Entry criteria

- [x] Product plan is reviewed.
- [x] Current working tree and existing user changes are identified.
- [x] Current tests and known gaps are recorded.

### Work items

- [x] Confirm supported Python, PostgreSQL, Docker, and browser-test versions.
- [x] Confirm installation from a clean source snapshot.
- [x] Record outstanding release decisions and their owners.
- [x] Inventory persisted entities, exports, provider boundaries, and sensitive data.
- [x] Create a baseline test and lint report.

### Exit gate

- [x] Clean-source installation and baseline test report exist.
- [x] Remaining risks and decisions are documented with scope boundaries. Schema changes and external data sharing require further review.
- [x] Evidence is recorded in the phase log below.

### Open decisions and risks

- **License and public distribution:** Project maintainer / user to choose a license before public distribution. This does not block private feature development. No license file is present.
- **Credential exposure:** Compose output resolved a Gemini credential from the calling environment. The user confirmed that the key is active and chose to keep it for private development. Avoid commands that print resolved environment values. Reassess if output access broadens or becomes public.
- **Migration review:** `db.py:migrate()` creates schema version 1 and rejects other versions. It does not alter an existing version-1 schema. Numbered migration and existing-database upgrade tests are required before any schema change or external deployment. Work that leaves the schema unchanged may proceed.
- **Export/privacy review:** Research ZIPs contain corpus text, metadata, labels, configuration, evaluations, and provenance. The package omits annotator names, but source text and metadata can still identify people or have redistribution restrictions. Review permissions and privacy before sharing exports externally. Local export development may proceed.

## Phase 1 â€” Deployment and test foundation

### Entry criteria

- [x] Phase 0 exit gate is complete for private development, with the documented scope limits above.

### Work items

- [x] Run live PostgreSQL and Docker smoke tests. An isolated Compose project built the web and worker images, started PostgreSQL/web/worker, applied `pta init`, confirmed PostgreSQL readiness and schema version 1, and received HTTP 200 from `/health`. The first startup attempt correctly showed that schema initialization must precede the web health check.
- [x] Add browser tests for login, import, study editing, prompt preview, annotation, AI processing, evaluation, and export. `tests/test_browser.py` completes the workflow in Chromium with synthetic SQLite data and a mocked provider; study editing, publishing, selection creation, and assignment are exercised through browser forms.
- [x] Add provider fixtures for valid output, malformed output, refusal, timeout, rate limit, server error, and schema mismatch. `tests/test_provider_contracts.py` exercises both provider adapters and mocked transport failures without network access.
- [x] Add authorization, project isolation, CSRF, session, upload-limit, and export-path tests. Coverage is in `tests/test_security_boundaries.py` and `tests/test_app.py`.
- [x] Verify worker leasing, retries, pause/resume, and ambiguous outcomes. `tests/test_worker_recovery.py` covers single claiming, persisted attempts, transient backoff/retry, pause/resume, explicit retry acknowledgement for ambiguous calls, and expired-lease recovery.
- [x] Verify every exported checksum and provenance reference. The end-to-end export test opens the ZIP, recomputes each listed checksum, checks the snapshot digest and study hash, and links exported rows to prediction IDs and evaluation provenance.

### Exit gate

- [x] Live PostgreSQL workflow passes. The end-to-end synthetic workflow passed against isolated PostgreSQL 16 database `pta_test` in addition to SQLite.
- [x] Browser workflow passes against a controlled provider boundary. Chromium uses synthetic records and a mocked worker response; provider HTTP contracts are covered with mocked transports.
- [x] Failure behavior is deterministic and visible. Provider status classification, invalid structured output, backoff, ambiguous recovery, explicit retry acknowledgement, and item-level error inspection are tested.
- [x] CI runs the foundation checks. `.github/workflows/ci.yml` provisions PostgreSQL 16, installs Chromium, runs the complete suite, Ruff, compilation, Compose validation, and image build; the matching tests and checks pass locally.

## Phase 2 â€” Codebook Studio

### Entry criteria

- [x] Phase 1 exit gate is complete.
- [x] A representative political-text codebook is available for acceptance testing. `tests/fixtures/phase2_transport_stance.json` provides an operationalized synthetic municipal-policy stance codebook with synthetic examples for every category; it is explicitly limited to software acceptance and is not research-validated.

### Work items

- [x] Improve definitions, inclusion rules, exclusion rules, examples, and decision rules. Categorical choices require all four guidance fields, and every study requires nonempty ambiguity/competing-evidence rules; editor and server validate them. Neutral starters provide editable scaffolding.
- [x] Add measurement-level metadata and validation feedback. Measurement levels are derived from field types, displayed in the editor, checked client- and server-side, and defaulted when older draft configurations are loaded.
- [x] Add hierarchical or conditional fields only where schema and export support them. Conditional visibility/requirements use earlier Boolean, single-choice, or ordinal values; inactive fields normalize to null. Tests confirm schema validation and export round trips.
- [x] Add version comparison for drafts and published studies. Managers can compare either current saved draft or any two published versions in the Codebook & schema tab.
- [x] Show the exact published codebook used by each run. Annotation job pages link to the frozen study version and show its full SHA-256; job snapshots already preserve the full study config.
- [x] Ensure AI drafting remains editable and never publishes automatically. The generated configuration is validated and shown as a proposal; explicit apply updates the draft using revision conflict protection. Publishing remains a separate action.

### Exit gate

- [x] A researcher can create, revise, validate, publish, and compare a codebook without source-code changes. The Chromium workflow exercises creation, validation feedback, publishing, revision, comparison, and publishing a second version.
- [x] Published codebooks remain immutable and addressable by hash. Workflow tests revise and republish a draft, then confirm the first study config/hash are unchanged and the new version hash matches its config.
- [x] Tests cover invalid definitions, missing choices, version conflicts, and export round trips. Automated coverage includes JSON/YAML validation, stale draft revisions, published comparisons, conditional metadata in the ZIP, checksum verification, run-level codebook hashes, and manual AI draft application.

## Phase 3 â€” Prompt Studio

### Entry criteria

- [x] Phase 2 exit gate is complete for its defined private-development scope, with synthetic data, mocked provider boundaries, and deployment/research-validity limits documented.

### Work items

- [x] Implement modular prompt sections while preserving the exact rendered request. Ordered system/user sections and explicit separators compile to the legacy prompt strings; legacy configs remain a single unchanged section until saved through the new editor.
- [x] Add development-sample prompt testing. Managers can prepare a test from a saved prompt draft, published codebook, and development selection; review the frozen request and explicitly start a provider run. Tests are limited to 50 records, reject held-out selections server-side, and remove target-matching examples by record ID/text hash.
- [x] Display selected text, metadata, examples, codebook, context, provider, model, and settings. Managers can select any frozen test target and inspect its source text, full and sent metadata, target-safe examples, codebook, question/instructions and context state, provider/model/settings, and exact rendered request. Separate document/retrieved context is explicitly shown as unconfigured.
- [x] Record prompt version and rendered-request hash for each test and run. Each annotation job freezes a content-derived prompt version/fingerprint and a rendered-request SHA-256 for every selected record. The worker recomputes and checks the request hash before provider submission; attempt/item results retain the prompt version and request hash.
- [x] Add inspection for valid, invalid, refused, and abstained responses. Worker outcomes distinguish success, invalid structured output, provider refusal, and an explicit all-fields-null abstention. The item page displays the outcome, structured values/errors, provider response, request, and prompt/request hashes.
- [x] Reject held-out records and text duplicates in development previews, drafting and tests, including direct server requests. `require_development_records` checks project scope, development-selection membership, held-out IDs and text hashes, and duplicate hashes under the project lock. Preview targets and examples, published examples, AI drafting examples, and prompt-test targets/examples all pass through this guard. Development/held-out selection creation also deduplicates hashes and excludes hashes already used for development. Workflow tests send held-out IDs and duplicate-held-out texts directly to preview, drafting, and prompt-test routes and confirm rejection before a job is prepared.

### Exit gate

- [x] A researcher can compare at least two prompt configurations on the same development sample. The comparison page requires the same frozen selection, identical ordered record IDs, and published codebook hash; it displays prompt versions, frozen prompts, per-record outcome differences, and links to each run's detailed request inspection.
- [x] Exact request and structured response remain inspectable after the run. Job pages expose the per-record rendered request and hashes; item pages expose status, structured values/errors, provider response, prompt version, and request hash. Browser workflow opens both the response inspector and a two-prompt comparison with changed mock outputs.
- [x] Held-out data remains protected by automated checks. Direct-route integration tests reject held-out IDs and distinct IDs sharing held-out text hashes before creating drafting/test work; development sample selection removes duplicate texts. No provider is called during prepare routes, so rejection precedes any provider submission.

## Phase 4 â€” Experiment Lab and evaluation

### Entry criteria

- [x] Phase 3 exit gate is complete; all three Phase 3 exit criteria are checked and its evidence is recorded above.

### Work items

- [x] Introduce an experiment object grouping comparable runs. A manager can create an experiment from a development run; the experiment freezes the selection ID and ordered record IDs and starts with that baseline run. Further annotation runs can be added only when they use the exact same development selection and record order. Different study hashes remain allowed so later comparisons can examine codebook variants. Migration v2 adds `experiments` and `experiment_runs` without rewriting existing rows, changing job snapshots, or changing exports.
- [x] Compare model, provider, codebook, prompt, context, and generation settings. Frozen comparison reports show changed configuration dimensions and per-record outcomes/request hashes. A shared reference metric is rejected when codebook hashes differ; labels are pinned by exact annotation revision IDs when definitions match.
- [x] Add repeated-run and cross-model comparisons. Runs with unchanged settings are identified as repeats; provider/model changes are classified as cross-model/provider comparisons.
- [x] Expand reliability metrics for categorical, ordinal, Boolean, multilabel, evidence, and abstention outcomes. Supported proportions include Wilson 95% intervals; structured evidence uses exact-span agreement; free-text correctness remains manual review.
- [x] Report counts, missingness, invalid outputs, coverage, cost, latency, and confidence intervals where supported. Cost is an estimate from provider-reported usage and researcher-supplied prices; it is not an invoice.
- [x] Preserve the distinction between development experiments and final validation. Experiments only accept development samples; held-out evaluation is separate, records first/reuse state, and requires a fresh selection after project/codebook/development-example tuning.

### Exit gate

- [x] Replay two prompt variants on the same development records with a controlled provider. Verify request hashes, changed predictions and failure counts. Live outputs may vary.
- [x] Reject incompatible label definitions or require fresh reference labels. Record the first held-out evaluation and flag later reuse. After tuning on those results, require a fresh holdout for independent validation.
- [x] Results compare on an identical sample and reference-label revision.
- [x] Reports make invalid and missing outcomes visible.
- [x] Phase 4 exit gate is complete. Evidence is recorded below; Phase 5 is underway and completed items are logged below.

## Phase 5 â€” Collaboration and error analysis

### Entry criteria

- [x] Phase 4 exit gate is complete; its criteria and evidence are checked and recorded above.

### Work items

- [x] Add disagreement filters and a dedicated adjudication queue. Managers can select a frozen human-human evaluation and filter record disagreements by codebook field. The queue shows the pinned label values and annotation revision IDs without changing source annotations; AI-human evaluations are excluded.
- [x] Add adjudicator assignment and immutable adjudication revisions. Managers can assign a disagreement from a frozen human-human report to a third active project member. The assignee can save append-only drafts and submit a final decision with rationale; source annotation IDs are pinned and a submitted decision cannot be edited.
- [ ] Preserve every original annotator label.
- [ ] Add confusion-matrix and metric-slice inspection.
- [ ] Link disagreements to text, evidence and revisions. Include model output and prompt for AI comparisons. Phase 6 adds retrieved context.
- [ ] Export a basic methods report from frozen study, sample, run and evaluation records. Verify it against the source records.
- [ ] Add team-level agreement reports.

### Exit gate

- [ ] Two annotators and an adjudicator can complete a disagreement workflow.
- [ ] Original labels remain recoverable after adjudication.
- [ ] Researchers can move from aggregate error to the underlying record and configuration.

## Phase 6 â€” Retrieval and contextual text annotation

### Entry criteria

- [ ] Phase 5 exit gate is complete.
- [ ] A no-retrieval baseline and labelled development sample exist.

### Work items

- [ ] Add versioned retrieval sources, starting with development examples.
- [ ] Add semantic, lexical, and hybrid retrieval where justified.
- [ ] Add category-balanced and researcher-pinned examples.
- [ ] Record queries, selected items, ranking information, source versions, and rendered context.
- [ ] Enforce record-ID, text-hash, duplicate, and selection leakage checks.
- [ ] Add structural context windows and text segmentation with parent-child provenance.
- [ ] Compare no examples, fixed examples and retrieved examples on identical development targets. Hold the model and instructions constant and match example counts between the last two conditions.
- [ ] Keep the example pool separate from scored targets. Test exclusion of the target, duplicate text, sibling segments from the same document and held-out records, including pinned examples.

### Exit gate

- [ ] Every retrieved item in a prediction is inspectable and versioned.
- [ ] Retrieval cannot silently include held-out or duplicate examples.
- [ ] Report paired changes in accuracy, coverage and cost, including negative or inconclusive results. Inspect retrieved passages from the error view.

## Phase 7 â€” Production, reporting, and robustness

### Entry criteria

- [ ] Phase 6 exit gate is complete.

### Work items

- [ ] Add production-run progress, pagination, recovery, and explicit alternative-model handling.
- [ ] Generate a methods report covering corpus, unit, sampling, codebook, prompts, retrieval, models, validation, and final labels.
- [ ] Add robustness comparisons across approved configurations.
- [ ] Add retention, deletion, redaction, provider-exclusion, and export-privacy controls.
- [ ] Complete deployment, backup, restore, security, and operational documentation.
- [ ] Run a complete pilot on real political text with independent human labels.

### Exit gate

- [ ] A third party can reconstruct the final annotation procedure from the export and methods report.
- [ ] The pilot reports measurement performance and sensitivity to reasonable configuration changes.
- [ ] Production risks and limitations are documented before external release.

## Final release checklist

- [ ] Resolve licensing, release versioning and changelog policy before public distribution.

- [ ] Product scope matches [PRODUCT_PLAN.md](PRODUCT_PLAN.md).
- [ ] README describes the actual supported workflow.
- [ ] DEVELOPMENT_STATUS.md reflects current implementation and remaining gaps.
- [ ] All completed phase evidence is recorded here.
- [ ] Automated tests, linting, compilation, browser checks, and deployment checks pass.
- [ ] No secrets, private source text, or unreviewed provider data are included in the repository or exports.
- [ ] Release notes describe limitations and migration requirements.
- [ ] A maintainer has reviewed research-validity and privacy risks.

## Phase evidence log

| Date | Phase | Owner | Result | Evidence | Limitations |
|---|---|---|---|---|---|
| 2026-12-13 | Planning | Codex | Plan and gates created | PRODUCT_PLAN.md, IMPLEMENTATION_CHECKLIST.md | Phase 0 not yet started |
| 2026-12-13 | Phase 0 baseline | Codex | Python 3.12.8; pytest 12 passed; Ruff and compileall passed; Compose configuration rendered. Python requirement is >=3.12,<3.13, PostgreSQL image is 16-bookworm, Docker CLI is 28.3.3, Compose is 2.39.2-desktop.1, Playwright dependency is 1.65.3. | Local PowerShell commands: `\.venv\Scripts\python.exe --version`, `\.venv\Scripts\python.exe -m pytest -q` (12 passed, 2 dependency deprecation warnings), `\.venv\Scripts\python.exe -m ruff check src tests`, `\.venv\Scripts\python.exe -m compileall -q src tests`, `docker compose --env-file .env.example -f compose.yaml config`; inventory in `src/political_annotator/db.py`, `providers.py`, `exports.py`, `.github/workflows/ci.yml` | Clean-checkout installation not verified because this checkout contains user changes and the untracked planning/acceptance files are absent from Git. Docker daemon/live PostgreSQL not tested. Compose resolved a configured provider credential into output. Do not reuse or share that credential; rotate it if it is valid. |
| 2026-12-13 | Phase 0 clean-source install | Codex | Temporary source snapshot installed editable as political-text-annotator 0.1.0. Import resolved to the snapshot. Tests 12 passed, Ruff passed, compileall passed, Compose `config --quiet` passed with provider variables cleared. | `.phase0-clean-check` temporary snapshot; `python -m pip install --no-deps -e .`, `python -c "import political_annotator; print(political_annotator.__file__)"`, `python -m pytest -q`, `python -m ruff check src tests`, `python -m compileall -q src tests`, `docker compose --env-file .env.example -f compose.yaml config --quiet` | Snapshot included current tracked and untracked source/docs except `.env`, local database, Git metadata, and virtual environment. It was not a Git clone because the current changes are uncommitted. Docker daemon and live PostgreSQL remain untested. Two dependency deprecation warnings remain. |
| 2026-12-13 | Phase 0 risk review and decision | Codex and user | User confirmed retaining the active Gemini key for private development. Migration and export risks are documented with scope limits. Phase 0 exit gate satisfied for private development. | User decision in conversation; `src/political_annotator/db.py:migrate()`, `src/political_annotator/exports.py`, and open-decisions section | Avoid commands that print resolved environment values. Numbered migrations and upgrade tests are required before schema changes. Privacy and redistribution review are required before external sharing. License remains required before public distribution. Live PostgreSQL and Docker acceptance remain Phase 1 work. |
| 2026-12-13 | Phase 1 deployment smoke test attempt | Codex | Blocked before container startup. Docker CLI exists, but `docker info --format '{{.ServerVersion}}'` could not connect because `//./pipe/docker_engine` is unavailable. No container or database was started. | `docker info --format '{{.ServerVersion}}'` from repository root; Docker Compose config syntax was previously checked in Phase 0 | Start Docker Engine and rerun the live PostgreSQL and Docker smoke workflow. Compose rendering alone is not acceptance evidence. Item remains open. |
| 2026-12-13 | Phase 1 live Docker and PostgreSQL smoke test | Codex | Passed with isolated project `pta-phase1-smoke`. Built web and worker images; PostgreSQL 16 reported accepting connections; `pta init` created schema version 1; web health endpoint returned HTTP 200; web and database health checks were healthy; worker remained running. | `docker compose -p pta-phase1-smoke --env-file .env.example build`; `docker compose ... --profile setup run --rm init`; `docker compose ... up -d --wait --wait-timeout 60 db web worker`; `docker compose ... exec -T db pg_isready -U pta -d pta`; `docker compose ... exec -T db psql -U pta -d pta -tAc 'SELECT version FROM schema_migrations'`; local `Invoke-WebRequest http://127.0.0.1:8000/health` | Provider variables were cleared for Docker commands. Smoke test used `.env.example` placeholders and synthetic schema only. Initial `up --wait` before explicit `pta init` showed the documented initialization order is required. No real provider calls, account creation, annotation or data export were performed. |
| 2026-12-13 | Phase 1 browser test development | Codex | Playwright test draft created for login, project creation, synthetic CSV import, study/prompt pages and preview, human annotation, mocked AI processing, evaluation and export. Focused run currently fails when selecting the record selection on the evaluation page. Ruff identified unused test names, which were removed. | `tests/test_browser.py`; `.venv/Scripts/python.exe -m pytest -q tests/test_browser.py`; `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests` | Browser test has not passed end to end. Requires diagnosis of evaluation page selection state, rerun focused browser test, then full suite and final lint/compile checks. Checklist item remains open. |
| 2026-12-14 | Phase 1 browser workflow | Codex | Chromium browser workflow passed through login, CSV import, browser-based study edit and publish, selection creation, assignment, prompt preview, annotation, mocked AI processing, evaluation, and ZIP download. Diagnosed prior failure as fixture mismatches: expected two records where the selection had one, then omitted required AI run in evaluation. Test now creates study, selections, and assignments through the UI and selects runs by value. | `.venv/Scripts/python.exe -m pytest -q tests/test_browser.py -x` (1 passed); `.venv/Scripts/python.exe -m pytest -q` (13 passed); `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check`; `tests/test_browser.py` | SQLite and mocked AI provider only; no live provider calls or PostgreSQL run in this browser check. Full suite reports two upstream deprecation warnings. Other Phase 1 items remain open. |
| 2026-12-14 | Phase 1 provider contracts | Codex | Provider contract fixtures cover valid OpenAI and Gemini structured responses, malformed/refusal output, transport timeouts, schema rejection, 429 rate limits, 5xx ambiguity, and unreadable JSON; provider error messages do not expose response bodies. | `tests/test_provider_contracts.py`; `.venv/Scripts/python.exe -m pytest -q tests/test_provider_contracts.py` (11 passed); `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check` | Mocked transports only; no live provider behavior, billing, or model-specific schema acceptance verified. |
| 2026-12-14 | Phase 1 authorization and boundary tests | Codex | Added coverage for expired and unauthorized sessions, forged login CSRF, missing mutation CSRF, project isolation, annotator manager restrictions, oversized uploads, and export filename/path traversal rejection. | `tests/test_security_boundaries.py`, `tests/test_app.py`; `.venv/Scripts/python.exe -m pytest -q tests/test_security_boundaries.py tests/test_app.py` (5 passed); `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check` | SQLite and synthetic users/projects; no dedicated penetration test or production proxy assessment. |
| 2026-12-14 | Phase 1 worker recovery | Codex | Tests verify a work item is claimed once, requests and results are attached to attempts, malformed output is visible at item detail, 429-style failures retry after backoff, paused jobs are not claimed, resumed work proceeds, ambiguous outcomes require explicit acknowledgement before retry, and expired leases recover as ambiguous rather than being replayed. | `tests/test_worker_recovery.py`; `.venv/Scripts/python.exe -m pytest -q tests/test_worker_recovery.py` (6 passed); `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check` | SQLite validates state transitions but not concurrent PostgreSQL worker locking or `SKIP LOCKED` behavior. |
| 2026-12-14 | Phase 1 export integrity | Codex | End-to-end test opens the downloaded research package, checks its complete member list, recomputes every manifest checksum, verifies the snapshot digest and study hash, and links each exported row to the frozen prediction and evaluation provenance. | `tests/test_workflow.py`; `.venv/Scripts/python.exe -m pytest -q tests/test_workflow.py` (1 passed); `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check` | Export validation uses synthetic SQLite data and mocked AI output. |
| 2026-12-14 | Phase 1 PostgreSQL and CI exit gate | Codex | Complete workflow passed against SQLite and isolated PostgreSQL 16 `pta_test`; Chromium browser test, provider fixtures, failure inspection, lint, and compilation pass. CI is configured to run the browser and PostgreSQL checks in a disposable service database. | Full `.venv/Scripts/python.exe -m pytest -q` with `PTA_TEST_POSTGRES_URL` set to the isolated local database (35 passed, 2 dependency warnings); `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `docker compose ... up -d --wait db` (PostgreSQL healthy); `.github/workflows/ci.yml` YAML parse; prior live Docker image/startup smoke evidence | GitHub-hosted CI was configured but not dispatched from this local workspace. No real provider requests; no PostgreSQL multi-worker concurrency, migration upgrade, or recovery test. Phase 1 exit gate is satisfied for the defined foundation scope; these remain later reliability/deployment work. |
| 2026-12-14 | Phase 2 codebook acceptance prerequisite | Codex | Added a synthetic municipal rapid-bus expansion stance codebook and one acceptance case for each of its five categories. The fixture defines the coding unit, measurement level, definitions, inclusion/exclusion rules, and tie-breaking decisions; its metadata clearly states it is not independently validated. | `tests/fixtures/phase2_transport_stance.json`; `tests/test_codebook_acceptance_fixture.py`; focused test (1 passed); full `.venv/Scripts/python.exe -m pytest -q` (35 passed, 1 PostgreSQL variant skipped because no test URL was configured); Ruff, compileall, JSON parse, touched-document link check, `git diff --check` | Synthetic text and researcher-authored operationalization support software acceptance only. Independent substantive review is required before research use. |
| 2026-12-14 | Phase 2 codebook guidance rules | Codex | Categorical choice definitions, inclusion/exclusion rules, examples, and study-level ambiguity rules are mandatory and visible in the rendered model codebook. Focused validator/rendering/YAML/starter tests and the Chromium validation check passed (8 passed). Full suite passed (42 passed, 1 skipped); Ruff, compilation, and `git diff --check` passed. The skipped test is the optional PostgreSQL workflow because `PTA_TEST_POSTGRES_URL` was not configured. | `.venv/Scripts/python.exe -m pytest -q tests/test_codebook_rules.py tests/test_browser.py -x`; `.venv/Scripts/python.exe -m pytest -q`; `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check`; `src/political_annotator/study.py`, `src/political_annotator/static/app.js`, `tests/test_codebook_rules.py`, and `tests/test_browser.py` | Synthetic/local data and mocked provider only. Starter text is a scaffold, not substantive validation. No database schema or migration changed. Later Phase 2 items and the phase exit gate remain open. |
| 2026-12-14 | Phase 2 Codebook Studio exit gate | Codex | Measurement metadata, supported conditional fields, draft/published version comparison, exact run-level codebook provenance, and review-only AI drafting were completed. Browser and integration tests demonstrate create/revise/validate/publish/compare, stale-revision conflict handling, immutable hashed versions, export round trips, and no AI auto-publication. Focused codebook/workflow set passed (13 passed, 1 optional PostgreSQL variant skipped); Chromium retest passed (1 passed). Full suite passed (47 passed, 1 skipped); Ruff, compileall, Compose config, CI YAML parse, and `git diff --check` passed. Phase 2 gate is satisfied for private development and Phase 3 is eligible. | `.venv/Scripts/python.exe -m pytest -q tests/test_codebook_rules.py tests/test_codebook_studio.py tests/test_workflow.py tests/test_browser.py -x`; `.venv/Scripts/python.exe -m pytest -q`; `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `docker compose --env-file .env.example -f compose.yaml config --quiet`; YAML parse for `.github/workflows/ci.yml`; `git diff --check`; `tests/test_codebook_rules.py`, `tests/test_codebook_studio.py`, `tests/test_workflow.py`, `tests/test_browser.py`, `study.py`, `app.js`, `app.py`, `services.py`, `exports.py`, and Codebook Studio templates | Tests used synthetic SQLite data, Chromium, and mocked providers. PostgreSQL variant was skipped because `PTA_TEST_POSTGRES_URL` was not configured; Docker emitted a local config-file access warning while Compose config validation completed. No relational schema migration. Existing incomplete drafts may need measurement metadata defaults and completed codebook guidance on their next save. The synthetic acceptance fixture remains unvalidated for substantive research. |
| 2026-12-14 | Phase 3 modular prompt sections | Codex | Added editable ordered system/user prompt sections with exact separators and a compiled-message preview. The server validates section structure and compiles into existing `system_prompt`/`user_prompt` fields; legacy configurations without sections retain their original messages. Unit tests confirm sectioned defaults/presets and legacy configs produce identical rendered requests; Chromium saves sections and previews the compiled prompt. Full suite: 50 passed, 1 skipped; Ruff, compileall, and `git diff --check` passed. The skipped test is the optional PostgreSQL workflow; no `PTA_TEST_POSTGRES_URL` is configured. | `.venv/Scripts/python.exe -m pytest -q tests/test_prompt_sections.py tests/test_browser.py tests/test_workflow.py -x`; `.venv/Scripts/python.exe -m pytest -q`; `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check`; `src/political_annotator/study.py`, `presets.py`, `app.py`, `static/app.js`, `templates/project.html`, `tests/test_prompt_sections.py`, `tests/test_browser.py` | SQLite, synthetic records, and mocked providers only. No database schema migration. Saving a modular representation changes the project/study JSON revision and thus future published configuration hashes; the compiled provider messages remain unchanged when section text and separators match the prior templates. Prompt versioning and per-run rendered-request hashes remain unchecked later Phase 3 items. |
| 2026-12-14 | Phase 3 development-sample prompt testing | Codex | Added a saved-prompt test flow using a published codebook and development selection. The researcher reviews a frozen run preview before explicit provider start; the worker uses the frozen prompt draft. Server rejects held-out selections, caps tests at 50 records, and removes examples matching each target by ID or text hash. Focused workflow/prompt tests: 4 passed, 1 skipped; Chromium: 1 passed; full suite: 50 passed, 1 skipped; Ruff and compileall passed. The skip is the optional PostgreSQL workflow because `PTA_TEST_POSTGRES_URL` was not configured. | `.venv/Scripts/python.exe -m pytest -q tests/test_workflow.py tests/test_prompt_sections.py -x`; `.venv/Scripts/python.exe -m pytest -q tests/test_browser.py -x`; `.venv/Scripts/python.exe -m pytest -q`; `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check`; `tests/test_workflow.py`, `tests/test_browser.py`, `src/political_annotator/services.py`, `app.py`, `worker.py`, `study.py`, and `templates/project.html` | Synthetic SQLite data, Chromium, and mocked provider only; no live provider requests or API charges. No database schema migration. Run records freeze the prompt draft and study configuration, increasing the amount of corpus-derived prompt content held in the existing job store. Prompt version/request hash, full request/output inspection enhancements, and broader leakage checks remain open in later Phase 3 items. |
| 2026-12-14 | Phase 3 prompt-test input inspection | Codex | Added a target selector to the frozen test job page. Managers can inspect each sample target individually with full/sent metadata, target-safe examples, frozen codebook, prompt context, provider/model/generation settings, and the exact rendered request. The view is built from the immutable record and frozen job config rather than storing a second copy of each source text; record choices are scoped to the job's project and sample. Focused workflow and Chromium tests: 2 passed, 1 optional PostgreSQL variant skipped; full suite: 50 passed, 1 skipped; Ruff and compileall passed. | `.venv/Scripts/python.exe -m pytest -q tests/test_workflow.py tests/test_browser.py -x`; `.venv/Scripts/python.exe -m pytest -q`; `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check`; local Markdown link check; `tests/test_workflow.py`, `tests/test_browser.py`, `src/political_annotator/app.py`, `templates/job.html`, and `templates/prompt_inspection.html` | Synthetic SQLite records and mocked provider. PostgreSQL was skipped because no disposable `PTA_TEST_POSTGRES_URL` was configured. No schema migration or additional source-text persistence. Separate document/retrieved context is not implemented; the view states this. Later prompt version/request hash and response-inspection work remains unchecked. |
| 2026-12-14 | Phase 3 prompt version and request hashes | Codex | Every annotation run now freezes a content-derived prompt version and full prompt fingerprint plus a rendered-request SHA-256 for each selected record. Hashes cover provider/model/generation settings and the rendered messages/schema. The worker recomputes and checks the hash before provider submission, and item/attempt results retain prompt/request identifiers for successes and failures. Prompt-test view shows the selected record's identifiers. Focused prompt/workflow/browser/worker checks: 13 passed, 1 PostgreSQL variant skipped; full suite: 52 passed, 1 skipped; Ruff and compileall passed. | `.venv/Scripts/python.exe -m pytest -q tests/test_prompt_sections.py tests/test_workflow.py tests/test_browser.py tests/test_worker_recovery.py -x`; `.venv/Scripts/python.exe -m pytest -q`; `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check`; `tests/test_prompt_sections.py`, `tests/test_workflow.py`, `tests/test_browser.py`, `tests/test_worker_recovery.py`, `src/political_annotator/services.py`, `worker.py`, `app.py`, and `templates/prompt_inspection.html` | Synthetic SQLite data, Chromium, and mocked provider. PostgreSQL was skipped because `PTA_TEST_POSTGRES_URL` was not configured. No schema migration. Hashes identify application-level provider request inputs (rendered messages, schema, provider/model/generation settings), not provider-specific wire serialization or external API versions. Later response inspection and broader held-out/duplicate guards remain unchecked. |
| 2026-12-14 | Phase 3 response outcome inspection | Codex | OpenAI refusal content and Gemini safety/block reasons now classify as refused. Complete structured outputs with every codebook field explicitly null classify as abstained, while malformed/invalid output remains distinct. Item detail pages show outcome, structured result, request and provider responses, including prompt/request hashes. Focused provider/workflow/browser/worker tests: 24 passed, 1 optional PostgreSQL variant skipped; full suite: 56 passed, 1 skipped; Ruff and compileall passed. | `.venv/Scripts/python.exe -m pytest -q tests/test_provider_contracts.py tests/test_worker_recovery.py tests/test_workflow.py tests/test_browser.py -x`; `.venv/Scripts/python.exe -m pytest -q`; `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check`; `tests/test_provider_contracts.py`, `tests/test_worker_recovery.py`, `tests/test_browser.py`, `src/political_annotator/providers.py`, `worker.py`, `app.py`, and `templates/item.html` | Synthetic provider fixtures, SQLite, Chromium, and mocked provider only. PostgreSQL was skipped because no disposable test URL was configured. Abstention is defined as an otherwise complete structured response with every schema field explicitly null; more nuanced partial abstention remains unsupported. No schema migration; refusal text and raw response follow the existing stored provider-response policy. |
| 2026-12-14 | Phase 3 leakage safeguards and comparison gate | Codex | Prompt previews, drafting examples, and prompt-test targets/examples now require project-scoped development records, reject held-out IDs and matching text hashes, and reject duplicate text in a submitted sample. Regression cases directly submit held-out-text duplicates and two distinct same-hash development records in one example list and prompt-test batch. Development and held-out selections deduplicate text hashes. Researchers can compare two prompt tests only when selection, exact record order, and published codebook hash match; the view shows prompt versions, frozen prompts, per-record structured outcomes and request hashes, with links to each run's full record inspection. Browser coverage compares two distinct prompts on the same sample with changed mock predictions. Phase 3 exit gate is satisfied for private development. | `.venv/Scripts/python.exe -m pytest -q tests/test_workflow.py -x` (1 passed, 1 skipped); `.venv/Scripts/python.exe -m pytest -q tests/test_workflow.py tests/test_browser.py -x` (2 passed, 1 skipped before the final duplicate-batch addition); final `.venv/Scripts/python.exe -m pytest -q` (56 passed, 1 optional PostgreSQL variant skipped); `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; `git diff --check`; `tests/test_workflow.py`, `tests/test_browser.py`, `src/political_annotator/services.py`, `app.py`, `templates/project.html`, and `templates/prompt_compare.html` | Synthetic records, SQLite, Chromium, and mocked provider only; PostgreSQL skipped because `PTA_TEST_POSTGRES_URL` is not configured. Rejection is verified before a prepared job exists; provider behavior is mocked and no live request is made. No schema migration or export format change. Retrieved/document context remains unconfigured; request hashes represent application-level input identity, not provider wire serialization. |
| 2026-12-14 | Phase 4 experiment objects | Codex | Added an experiment entity and ordered run membership. Managers create an experiment from an annotation run on development data; the experiment freezes the selection ID and exact ordered record IDs. Additional runs must match that selection/sample, while study hashes may differ to support future codebook comparisons. Non-annotation, non-development, and mismatched-sample runs are rejected. Migration v2 adds the two tables and preserves existing project data; rerunning the migration is idempotent. Browser workflow creates an experiment and groups two prompt variants; service tests cover sample mismatch and legacy schema upgrade. | `.venv/Scripts/python.exe -m pytest -q tests/test_experiments.py tests/test_browser.py -x` (3 passed); `.venv/Scripts/python.exe -m pytest -q` (58 passed, 1 optional PostgreSQL workflow skipped); `.venv/Scripts/python.exe -m ruff check src tests`; `.venv/Scripts/python.exe -m compileall -q src tests`; local Markdown link scan (27 links resolved); `git diff --check`; `tests/test_experiments.py`, `tests/test_browser.py`, `src/political_annotator/db.py`, `services.py`, `app.py`, `templates/project.html` | SQLite migration-upgrade and service tests plus Chromium with synthetic records; no provider calls. PostgreSQL migration execution is not locally confirmed because the optional PostgreSQL workflow was skipped. Migration v2 is additive but old application versions reject schema versions newer than v1; deployment rollback needs a matching backup/restore plan. Experiment names/descriptions are project metadata and should not contain source text or personal data. Experiment grouping is not yet included in research ZIP exports; report/export integration remains future work. No existing job or annotation snapshot is modified. |
| 2026-12-14 | Phase 4 comparison, reliability, and exit gate | Codex | Completed experiment comparison UI/reporting across provider, model, study/codebook hash, prompt, context, and generation settings; repeated runs and model variants are classified. Reports compare the exact frozen development sample, pin independent reference annotation revision IDs, withhold shared accuracy metrics for incompatible codebooks, and expose per-record request/prediction changes, outcome counts, invalid/missing rates, reported usage/cost estimates, attempt latency, and supported confidence intervals. Held-out evaluation flags first use/reuse and requires a fresh holdout after project, codebook, development-run, or development-example changes; previously evaluated text hashes are excluded from new holdout selections. Regression tests cover incompatible codebooks, frozen labels, invalid/missing outcomes, and holdout reuse. Phase 4 gate passes for local private development. | `.venv/Scripts/python.exe -m pytest -q tests/test_experiments.py tests/test_metrics.py tests/test_core.py` (10 passed); `.venv/Scripts/python.exe -m pytest -q tests/test_browser.py -x` (1 passed, Chromium with synthetic data and mocked provider); .venv/Scripts/python.exe -m pytest -q (61 passed, 1 optional PostgreSQL test skipped); .venv/Scripts/python.exe -m ruff check src tests (passed); .venv/Scripts/python.exe -m compileall -q src tests (passed); git diff --check (passed after removing trailing blank lines); focused experiments/metrics/core tests (10 passed); Chromium browser workflow (1 passed). Evidence: `tests/test_experiments.py`, `tests/test_metrics.py`, `tests/test_browser.py`, `src/political_annotator/metrics.py`, `services.py`, `db.py`, `worker.py`, `templates/experiment.html`, `app.py`. | PostgreSQL execution of migration v3 was not available in this run; SQLite upgrade path and migration idempotence are tested. No live provider requests or costs. Cost estimates depend on user-supplied pricing and reported token usage; latency is local attempt elapsed time. Experiment-group metadata is not added to research ZIP exports. Phase 5 has not started. |
| 2026-12-15 | Phase 5 disagreement queue | Codex | Added a manager-only read-only queue based on frozen two-annotator evaluation reports. Managers can choose an eligible report and filter disagreements by codebook field; queue entries show record IDs, paired values, and exact annotation version IDs. Queue data is read from report-pinned revisions, so later annotation edits do not rewrite earlier comparison evidence. AI-human reports and invalid evaluation IDs are excluded. No adjudication assignments or decisions are stored by this item. | `.venv/Scripts/python.exe -m pytest -q tests/test_adjudication_queue.py tests/test_security_boundaries.py tests/test_browser.py -x` (6 passed); `.venv/Scripts/python.exe -m ruff check src tests` (passed); .venv/Scripts/python.exe -m pytest -q (62 passed, 1 optional PostgreSQL workflow skipped); .venv/Scripts/python.exe -m ruff check src tests (passed); .venv/Scripts/python.exe -m compileall -q src tests (passed); local Markdown link scan (5 touched documents, all resolved); git diff --check (passed). Evidence: `src/political_annotator/services.py`, `app.py`, `templates/adjudication.html`, `templates/project.html`, `tests/test_adjudication_queue.py`, `tests/test_security_boundaries.py`, and `tests/test_browser.py`. | SQLite synthetic data and Chromium with a mocked provider. Queue does not yet show source text/evidence or link into adjudicator workspace; later Phase 5 items cover adjudicator assignment, immutable decisions, and error-to-record inspection. No schema migration or export change. |
| 2026-12-15 | Phase 5 adjudicator assignment and immutable revisions | Codex | Added migration v4 with adjudication assignment and revision tables. Managers can assign frozen disagreements only to an active third project member; only the assigned user can write decisions. Drafts and final submissions append immutable values/rationale/status/hash revisions, stale writes are rejected, a rationale is required to submit, and submitted decisions are locked. The adjudication row pins both exact source annotation IDs and original annotations remain unchanged. Browser flow verifies assignment, access denial to a non-assignee, draft and final submission; migration upgrades v1 through v4 idempotently. | Focused suite `.venv/Scripts/python.exe -m pytest -q tests/test_adjudication_workflow.py tests/test_adjudication_queue.py tests/test_experiments.py tests/test_security_boundaries.py tests/test_browser.py -x` (10 passed); full `.venv/Scripts/python.exe -m pytest -q` (63 passed, 1 optional PostgreSQL test skipped); `.venv/Scripts/python.exe -m ruff check src tests` (passed); `.venv/Scripts/python.exe -m compileall -q src tests` (passed); local Markdown link scan (5 touched documents, all resolved); `git diff --check` (passed). Evidence: `src/political_annotator/db.py`, `services.py`, `app.py`, `templates/adjudication.html`, `templates/adjudication_workspace.html`, `tests/test_adjudication_workflow.py`, `tests/test_experiments.py`, `tests/test_browser.py`, and `tests/test_security_boundaries.py`. | Migration upgrade and browser workflow were exercised with SQLite, synthetic records, and mocked provider; PostgreSQL migration v4 was not run because no disposable PostgreSQL test URL is configured. No live provider calls. Original labels are separately stored and adjudication is not yet included in research ZIP exports. The Phase 5 exit gate remains open. |\n
