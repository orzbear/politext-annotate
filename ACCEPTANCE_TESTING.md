# Acceptance testing and local verification

This document records what is currently tested as a real researcher workflow and what is not yet a production guarantee.

## Run the complete local suite

From PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest -q
python -m ruff check src tests
python -m compileall -q src tests
docker compose --env-file .env.example -f compose.yaml config
```

The end-to-end test uses FastAPI's HTTP test client and a mocked provider. Its SQLite variant is always run and it also runs against PostgreSQL when `PTA_TEST_POSTGRES_URL` is provided. It does not send text to OpenAI or Gemini and does not incur API charges.

The same complete workflow also runs against an explicitly supplied disposable PostgreSQL database. Its database name must end in `_test`; for example, in PowerShell:

```powershell
$env:PTA_TEST_POSTGRES_URL = "postgresql+psycopg://pta:<password>@127.0.0.1:55439/pta_test"
python -m pytest -q tests/test_workflow.py
```

The CI workflow provides its own ephemeral PostgreSQL 16 `pta_test` service. Never point `PTA_TEST_POSTGRES_URL` at a development or production database.

## Verified workflow

`tests/test_workflow.py` performs the following against SQLite and, when configured, PostgreSQL:

1. Logs in through the browser route.
2. Creates a neutral annotation project.
3. Opens the task and prompt pages.
4. Uploads and previews a CSV with text, identifiers, and metadata.
5. Rejects a duplicate-ID CSV with downloadable diagnostics.
6. Commits the valid CSV and verifies records.
7. Creates development, held-out, and annotation selections.
8. Edits the codebook and prompt, then renders a prompt/schema preview.
9. Publishes an immutable task version.
10. Assigns and submits human annotations.
11. Rejects an invalid label and a stale annotation revision.
12. Creates and explicitly starts an AI run.
13. Processes AI items through the worker boundary.
14. Validates AI output, evaluates it against human labels, and exports a ZIP package.
15. Downloads the ZIP and verifies it is a valid archive.

The same test recomputes every archive checksum, verifies the snapshot digest and study hash, and checks record and prediction provenance. `tests/test_browser.py` runs the workflow in Chromium with synthetic text and a mocked worker provider.

## Edge cases covered

The edge-case tests cover invalid UTF-8, malformed JSONL, duplicate IDs, invalid metadata, invalid prompt templates and section keys, incomplete codebook definitions/inclusion/exclusion/examples, missing choices and decision rules, incompatible measurement levels, unsupported conditional rules, invalid evidence spans, provider capability mismatches, retry/ambiguity flags, and CSV formula-injection protection. Prompt-section tests assert that legacy and modular configurations produce identical rendered requests; the Chromium workflow saves modules and previews the compiled prompt. It also confirms incomplete codebook guidance and incompatible measurement levels are blocked before a draft is saved.

The development prompt-test workflow uses a saved prompt draft, a published codebook, and a frozen development selection. It limits each test to 50 records, presents a frozen request preview before an explicit provider start, and rejects held-out record IDs/text hashes and duplicate texts on preview, drafting, and test preparation routes. Preview and drafting examples must be project-scoped members of a development selection. Examples matching a target record ID or text hash are excluded from that target request. The job page lets managers inspect each target individually and separately displays its source text, full metadata and metadata sent, examples, codebook, question/instructions and context state, provider, model, generation settings, and rendered request. Researchers can compare two prompt-test configurations only when their frozen selection, ordered record IDs, and published codebook hash match. Comparison shows per-record outcomes and provenance and links back to each run's full inspection. Every annotation job stores a content-derived prompt version/fingerprint and per-record rendered-request hash. Before submission, the worker recomputes the request hash and rejects a mismatch; item results and attempt responses retain both identifiers. Item detail pages distinguish valid, invalid, refused, and explicit all-fields-null abstention outcomes and expose request/response details. `tests/test_workflow.py` checks direct-route rejection, same-sample comparison, hashes against the preview and worker attempt; `tests/test_worker_recovery.py` verifies mismatch blocking and output classification; provider fixtures cover OpenAI/Gemini refusal shapes; `tests/test_browser.py` switches targets, inspects a completed response, then compares two prompt configurations with changed mocked predictions. These checks use synthetic SQLite records and do not establish live-provider or PostgreSQL behavior; separate document/retrieval context is not implemented.

Experiment acceptance covers creation from a development run, freezing its selection ID and exact record order, adding another run with that same sample, and rejecting mismatched samples. `tests/test_experiments.py` upgrades a synthetic schema-v1 database through v4 and confirms existing project rows survive; the browser workflow creates an experiment and groups two prompt variants. Experiment metadata is currently database-only and is not written into research ZIP packages. The schema upgrade is exercised with SQLite; PostgreSQL migration execution requires the optional disposable test database.

Disagreement and adjudication acceptance uses a frozen human-human evaluation, filters by codebook field, displays paired values and annotation revision IDs from that evaluation, and confirms later edits do not alter the queued comparison. Managers can open the queue; annotator members cannot. Managers can assign a third eligible project member; only that adjudicator can edit the decision, and submitted decisions are read-only. Draft and final adjudication revisions have distinct immutable rows and hashes; tests also verify stale edits are rejected and both independent labels remain unchanged. AI-human evaluations are not included. SQLite and Chromium use synthetic records; PostgreSQL migration v4 remains unverified unless the optional disposable database is configured.

Phase 2 workflow tests also verify draft revision conflicts, immutable published hashes, draft/published and published/published comparisons, conditional configuration round trips through the export package, run-level codebook links and hashes, and manual-only application of AI-generated proposals.

## Phase 2 codebook acceptance fixture

`tests/fixtures/phase2_transport_stance.json` provides a synthetic municipal rapid-bus expansion stance codebook and one short example for every category. It defines the annotation unit, nominal single-label measurement, category definitions, inclusion/exclusion rules, decision rules, and expected labels. The fixture is authored for software acceptance only; it has not been independently validated and must not be used to make substantive research claims. `tests/test_codebook_acceptance_fixture.py` validates the schema and all fixture labels.

## Not yet verified by this suite

- Migration upgrade and rollback recovery across application versions.
- Container restart and persistent-volume recovery after abrupt termination.
- Real OpenAI/Gemini HTTP responses, provider rate limits, refusals, and billing metadata.
- Browser rendering in Playwright across browsers other than Chromium.
- Large-corpus performance and concurrent workers.
- Backup/restore, HTTPS deployment, and production secret rotation.

