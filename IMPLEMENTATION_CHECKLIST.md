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

## Phase 0 — Baseline and release safety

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

## Phase 1 — Deployment and test foundation

### Entry criteria

- [ ] Phase 0 exit gate is complete.

### Work items

- [ ] Run live PostgreSQL and Docker smoke tests.
- [ ] Add browser tests for login, import, study editing, prompt preview, annotation, AI processing, evaluation, and export.
- [ ] Add provider fixtures for valid output, malformed output, refusal, timeout, rate limit, server error, and schema mismatch.
- [ ] Add authorization, project isolation, CSRF, session, upload-limit, and export-path tests.
- [ ] Verify worker leasing, retries, pause/resume, and ambiguous outcomes.
- [ ] Verify every exported checksum and provenance reference.

### Exit gate

- [ ] Live PostgreSQL workflow passes.
- [ ] Browser workflow passes against a controlled provider boundary.
- [ ] Failure behavior is deterministic and visible.
- [ ] CI runs the foundation checks.

## Phase 2 — Codebook Studio

### Entry criteria

- [ ] Phase 1 exit gate is complete.
- [ ] A representative political-text codebook is available for acceptance testing.

### Work items

- [ ] Improve definitions, inclusion rules, exclusion rules, examples, and decision rules.
- [ ] Add measurement-level metadata and validation feedback.
- [ ] Add hierarchical or conditional fields only where schema and export support them.
- [ ] Add version comparison for drafts and published studies.
- [ ] Show the exact published codebook used by each run. Phase 4 links experiments to these runs.
- [ ] Ensure AI drafting remains editable and never publishes automatically.

### Exit gate

- [ ] A researcher can create, revise, validate, publish, and compare a codebook without source-code changes.
- [ ] Published codebooks remain immutable and addressable by hash.
- [ ] Tests cover invalid definitions, missing choices, version conflicts, and export round trips.

## Phase 3 — Prompt Studio

### Entry criteria

- [ ] Phase 2 exit gate is complete.

### Work items

- [ ] Implement modular prompt sections while preserving the exact rendered request.
- [ ] Add development-sample prompt testing.
- [ ] Display selected text, metadata, examples, codebook, context, provider, model, and settings.
- [ ] Record prompt version and rendered-request hash for each test and run.
- [ ] Add inspection for valid, invalid, refused, and abstained responses.
- [ ] Reject held-out records and text duplicates in development previews, drafting and tests, including direct server requests. Verify rejection before any provider call.

### Exit gate

- [ ] A researcher can compare at least two prompt configurations on the same development sample.
- [ ] Exact request and structured response remain inspectable after the run.
- [ ] Held-out data remains protected by automated checks.

## Phase 4 — Experiment Lab and evaluation

### Entry criteria

- [ ] Phase 3 exit gate is complete.

### Work items

- [ ] Introduce an experiment object grouping comparable runs.
- [ ] Compare model, provider, codebook, prompt, context, and generation settings.
- [ ] Add repeated-run and cross-model comparisons.
- [ ] Expand reliability metrics for categorical, ordinal, Boolean, multilabel, evidence, and abstention outcomes.
- [ ] Report counts, missingness, invalid outputs, coverage, cost, latency, and confidence intervals where supported.
- [ ] Preserve the distinction between development experiments and final validation.

### Exit gate

- [ ] Replay two prompt variants on the same development records with a controlled provider. Verify request hashes, changed predictions and failure counts. Live outputs may vary.
- [ ] Reject incompatible label definitions or require fresh reference labels. Record the first held-out evaluation and flag later reuse. After tuning on those results, require a fresh holdout for independent validation.
- [ ] Results compare on an identical sample and reference-label revision.
- [ ] Reports make invalid and missing outcomes visible.

## Phase 5 — Collaboration and error analysis

### Entry criteria

- [ ] Phase 4 exit gate is complete.

### Work items

- [ ] Add disagreement filters and a dedicated adjudication queue.
- [ ] Add adjudicator assignment and immutable adjudication revisions.
- [ ] Preserve every original annotator label.
- [ ] Add confusion-matrix and metric-slice inspection.
- [ ] Link disagreements to text, evidence and revisions. Include model output and prompt for AI comparisons. Phase 6 adds retrieved context.
- [ ] Export a basic methods report from frozen study, sample, run and evaluation records. Verify it against the source records.
- [ ] Add team-level agreement reports.

### Exit gate

- [ ] Two annotators and an adjudicator can complete a disagreement workflow.
- [ ] Original labels remain recoverable after adjudication.
- [ ] Researchers can move from aggregate error to the underlying record and configuration.

## Phase 6 — Retrieval and contextual text annotation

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

## Phase 7 — Production, reporting, and robustness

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

