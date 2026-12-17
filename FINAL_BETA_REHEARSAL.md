# Final beta rehearsal and acceptance plan

## Purpose

This plan checks the application from installation through data import, task/codebook configuration, prompt inspection, human annotation, optional AI processing, evaluation, retrieval, and export. It distinguishes software acceptance from research validation and from deployment/release approval.

The rehearsal uses a private 1,000-record Australian Hansard sample for realistic import and interface handling. It does **not** treat the sample as a 1,000-record human-labelled benchmark. The verified source contains 150 submitted policy-domain human references and 94 submitted hostility human references, while most hostility outcomes in the canonical corpus are AI-derived. Existing policy model comparisons have already used their holdout for model/configuration selection. None is a fresh confirmatory benchmark.

## Safety and scope

- Use a local, private workspace and a newly created rehearsal project. Keep the sample CSV, database volume, logs, and generated exports private.
- The source owner requested use of prior Hansard material for local testing. The source repository’s policy still says redistribution rights are unresolved. This plan makes no publication or licensing determination.
- The 1,000-record helper does not copy prior labels or AI outputs into the sample file. It records only aggregate counts and hashes in its manifest. The CSV is written beneath ignored `data/`.
- The ordinary automated suite uses synthetic records, isolated databases, Chromium, and mocked provider responses. It must not use `.env`, the launcher’s live database, or a real provider key.
- Any real provider call with Hansard text is a separate opt-in step. It sends text and prompt/context to an external provider and can incur charges. This plan does not authorize that submission. Use synthetic content if a live provider contract check is separately approved.
- Do not use held-out records for codebook, prompt, model, or retrieval tuning. Any evaluation set used during iteration is exploratory; a fresh locked set is needed for a confirmatory claim.
- Before editing the database manually or changing migrations, inspect `OPERATIONS.md` and use only disposable test databases. Do not point tests at the launcher workspace database.

## Sample provenance and readiness

Source: the local prior-project file `data/research/hostility-full-20261103-v1/final-canonical-v3/canonical-policy-hostility.csv`.

The local sample was prepared with `scripts/prepare_private_hansard_rehearsal.py` using seed `pta-private-hansard-rehearsal-v1`. The helper selected 1,000 unique-text, hostility-eligible records from 117,893 eligible rows and skipped 55 duplicate texts. The result is `data/private-rehearsal/hansard-1000.csv` (4,499,137 bytes); its adjacent manifest records the file checksum and hashes of the ordered IDs and texts. The output contains no historical labels, AI outputs, or speaker names. It is already inside Git-ignored `data/`.

The prepared file is an unlabelled software-rehearsal corpus. Human-reference availability is separate: 150 policy records and 94 hostility records in historical source packages. Those references are not asserted to overlap the random sample, and the old reports warn against confirmatory interpretation. Do not join them by guesswork or manufacture gold labels.

## Acceptance stages

Record status as **PASS**, **FAIL**, **BLOCKED**, or **NOT RUN**. A stage can pass only on its stated evidence. A blocked external/provider or rights-dependent check is not a software failure, but it remains open for beta release.

### A. Repository and offline software regression

**Goal:** verify the checkout and end-to-end software behavior without exposing credentials or sending text externally.

1. Confirm the intended repository root and inspect `git status --short`. Preserve existing user edits.
2. Use the project virtual environment and run:

   ```powershell
   .\.venv\Scripts\python.exe -m pytest -q
   .\.venv\Scripts\python.exe -m ruff check src tests scripts
   .\.venv\Scripts\python.exe -m compileall -q src tests scripts
   docker compose --env-file .env.example -f compose.yaml config
   ```

3. Confirm tests did not require a live provider. If the optional PostgreSQL test skips, record that separately; CI or an explicitly disposable database ending in `_test` is needed for PostgreSQL evidence.
4. Review failures; do not mark the application broadly accepted just because the SQLite suite passes.

**Acceptance:** full local suite and static checks pass; provider calls remain mocked; result and environment are recorded below.

### B. Sample integrity

**Goal:** prepare and integrity-check the local sample without changing the source package.

1. If regenerating, choose a new output name because the helper refuses to overwrite prior evidence. Keep it under `data/`.
2. Verify 1,000 rows, stable external IDs, unique text hashes, required columns, and file size under the configured upload limit.
3. Recompute the CSV SHA-256 and compare it with the local manifest. Verify the file has no prior prediction, label, speaker-name, API-key, or provider-response columns.
4. Confirm `git check-ignore data/private-rehearsal/hansard-1000.csv` reports the artifact ignored. Never add the sample to Git.

**Acceptance:** all checks above pass; only aggregate hashes/counts are copied into this document.

### C. Real-text application workflow (offline)

**Goal:** test real-text ingestion and research configuration while keeping external provider access disabled.

1. Start the local app with the launcher and sign in to the existing administrator.
2. Create a project named for the private rehearsal. Import `hansard-1000.csv`; map `text` and `external_id`; retain only date, chamber, and word count.
3. Confirm the imported dataset version has 1,000 records, no duplicate external IDs, and no blank text. Open a small spread of records and check encoding and metadata.
4. Create separate policy-domain and partisan-hostility study drafts. Define units, categories, inclusions/exclusions, borderline rules, evidence requirements, and uncertainty handling from the reviewed prior research documents. Do not publish until reviewed.
5. Create modular prompts for both tasks. Preview a development record and verify the exact task, schema, text, metadata, and prompt. Ensure no prompt previews expose held-out records.
6. Create seeded development and held-out selections for workflow checks. Confirm disjoint IDs/text hashes and record their sizes and seeds. For final research evaluation, freeze a new untouched set; the existing 150/120 policy comparison is not fresh.
7. Use synthetic app fixtures and the automated browser suite for human assignment, autosave/revision conflicts, provider-worker behavior, evaluation, adjudication, export, retention, and deletion edge cases. Do not make up human labels for the Hansard sample.
8. Keep the provider policy disabled for the real-text project during this stage. Confirm previews and settings do not submit external requests.

**Acceptance:** import, configuration, prompt preview, and selection checks pass in Chromium against the private sample and an isolated database. The task definitions in this workflow check are representative UI fixtures; they are not the final research codebooks. Automated general workflow tests remain synthetic and clearly labelled as such.

Reproduce the isolated browser check in PowerShell:

```powershell
$env:PTA_PRIVATE_REHEARSAL_CSV = (Resolve-Path ".\data\private-rehearsal\hansard-1000.csv").Path
.\.venv\Scripts\python.exe -m pytest tests/test_private_hansard_browser.py -q
Remove-Item Env:\PTA_PRIVATE_REHEARSAL_CSV
```

### D. AI annotation and failure handling

**Offline acceptance:** `tests/test_workflow.py`, `tests/test_provider_contracts.py`, and `tests/test_worker_recovery.py` verify mocked valid output, malformed output, refusal, timeout, rate limiting, server failure, pause/resume, retry acknowledgement, ambiguous outcomes, and recovery. The Chromium workflow verifies preview and inspection.

**Optional live smoke test:** only after the owner separately approves data submission and spend, configure a provider and use a synthetic text fixture first. If live Hansard use is approved separately, limit the first run to at most five development records, review prompt and provider terms, set a strict budget, and retain the exact provider/model/settings and usage. Never start a 1,000-record real run as an acceptance shortcut.

**Acceptance:** mocked failure paths pass. Live provider status is marked NOT RUN unless separately authorized and completed. No model output is treated as a human reference.

### E. Human references and evaluation validity

1. Check that reference JSONL uses the exact imported external IDs and the exact published task schema.
2. Verify references are human-created, independent of evaluated predictions, complete for the chosen slice, and pinned to the correct text and codebook versions.
3. Freeze evaluation before inspecting held-out record details. Report missing/invalid outputs separately from valid prediction/reference pairs.
4. Review confusion matrices, error slices, evidence-span behavior, and the methods report. Record the sample origin, selection seed, reference provenance, task/schema hashes, model settings, and limitations.
5. Keep policy and hostility reference sets separate. The old policy evaluation (30 development + 120 evaluation) is a formative comparison whose evaluation set is already used. The prior hostility canonical corpus has 94 human annotations and 117,794 other valid prior AI annotations; AI labels are not gold.

**Acceptance:** software evaluation flow passes with synthetic labels. A real-text accuracy claim remains BLOCKED until an untouched, adequately human-labelled sample and the relevant rights/ethics review exist. This 1,000-text rehearsal alone cannot pass that research-validity gate.

### F. Retrieval and leakage controls

1. Use only a complete submitted development-label source version.
2. Test lexical ranking, pins, balancing, query inspection, and exact context provenance using synthetic records.
3. Verify source and target selections are distinct, development-only, and have no record, text-hash, duplicate-text, or same-document overlap.
4. Compare no-example, fixed-example, and retrieved-example conditions on the same ordered development targets and frozen codebook/model settings.
5. Do not claim semantic retrieval quality from synthetic ordering. Semantic/hybrid app paths require caller-supplied embeddings; no live embedding generation is tested here.

**Acceptance:** `tests/test_retrieval.py`, `tests/test_retrieval_sources.py`, `tests/test_experiments.py`, and the browser workflow pass. Substantive retrieval-quality validation is a separate research task.

### G. Export, privacy, and restore checks

1. Build a local sample export using a deliberate label source and review all six privacy controls.
2. Open the ZIP, verify every checksum, confirm the manifest/report hashes, and inspect the methods report for user-authored names or sensitive procedure text.
3. Confirm text/metadata/IDs/evidence/prompts/provider provenance are included or excluded as requested. Privacy settings affect the archive, not the database.
4. Keep the resulting Hansard archive private. Do not publish it or send it to another service.
5. Exercise export-file deletion and retention with synthetic data. Whole-project deletion is destructive; test only in an isolated fixture project.
6. Backup/restore, abrupt container restart recovery, HTTPS deployment, and public release archive checks remain separate operational gates. The documented restore procedure is not evidence that restore has succeeded.

**Acceptance:** synthetic ZIP and privacy tests pass; real rehearsal export is inspected locally; restore and deployment checks are separately recorded as NOT RUN until performed.

## Stop conditions

Stop the relevant stage and record a defect if any of the following occur:

- source rows, labels, or provider outputs appear in a tracked file or log;
- a task prompt, selection, retrieval source, or evaluation references the wrong dataset/study version;
- development and held-out IDs or text hashes overlap;
- a provider request starts before explicit review and approval;
- a reference is not independent or cannot be linked to exact text/version provenance;
- an export omits or misstates provenance/checksums or includes content excluded by the selected privacy options; or
- a destructive operation is pointed at the user’s ordinary workspace instead of an isolated rehearsal project.

## Evidence log

Add one dated row per stage; do not mark unrun or blocked steps complete.

| Date | Stage | Status | Command/workflow | Result and evidence | Limits/next action |
|---|---|---|---|---|---|
| 2026-12-17 | Sample integrity | PASS | `scripts/prepare_private_hansard_rehearsal.py` on the local canonical CSV; manifest at `data/private-rehearsal/hansard-1000.csv.manifest.json` | 1,000 records selected from 117,893 eligible rows; 55 duplicate texts skipped; CSV 4,499,137 bytes; private file and hash manifest generated under ignored `data/` | Unlabelled workflow sample only; no historical references copied; no provider run |
| 2026-12-17 | Helper regression | PASS | `.venv\Scripts\python.exe -m pytest tests/test_private_rehearsal_sample.py -q` | 3 passed: deterministic output, minimal columns, ignored-path and overwrite protections, insufficient sample failure | Synthetic source fixture only |
| 2026-12-17 | Sample integrity verification | PASS | Local CSV/manifest integrity script; `git check-ignore` | Verified 1,000 rows, 1,000 unique external IDs, nonempty text, only the five documented columns, under 20 MiB, matching SHA-256, and Git-ignore status | No records or text were printed into the evidence log |
| 2026-12-17 | Full offline suite and static checks | PASS | `.venv\Scripts\python.exe -m pytest -q` (110 passed, 2 skipped); `.venv\Scripts\python.exe -m ruff check src tests scripts`; `.venv\Scripts\python.exe -m compileall -q src tests scripts`; `docker compose --env-file .env.example -f compose.yaml config`; `git diff --check`; relative-link check | All passed; 2 upstream Starlette/httpx deprecation warnings. Docker emitted a CLI configuration access warning. | Optional PostgreSQL workflow skipped (no disposable `PTA_TEST_POSTGRES_URL`); opt-in Hansard test skipped in the ordinary suite and passed separately as recorded below |
| 2026-12-17 | PostgreSQL workflow and migration | PASS | Disposable PostgreSQL 16 run of `tests/test_workflow.py`; dedicated v9-to-v10 migration check | Full synthetic annotation/evaluation/export workflow passed against `pta_test`; legacy project retained its indefinite retention setting after migration. | Isolated disposable database; no production data or provider |
| 2026-12-17 | Real-text app workflow | PASS | `PTA_PRIVATE_REHEARSAL_CSV=<ignored local sample>` `.venv\Scripts\python.exe -m pytest tests/test_private_hansard_browser.py -q` | Chromium imported 1,000 records into isolated SQLite; saved/published separate representative policy and hostility task drafts; rendered a development prompt preview; confirmed 30-record development and 30-record held-out selections have disjoint IDs/text hashes and held-out preview is rejected. One test passed. | Workflow check only; draft definitions are not validated research codebooks. No user workspace database or provider was used. |
| 2026-12-17 | Existing running app health | PASS | `GET http://127.0.0.1:8000/health`; read-only `docker compose ps` | HTTP 200; DB and web healthy; worker running | No app DB changes made |
| 2026-12-17 | PostgreSQL and artifact-volume restore | PASS | Disposable PostgreSQL 16 container: create synthetic row; `pg_dump -Fc`; restore into separate `pta_restore_test`; compare row. Copy synthetic marker between separate Docker volumes and compare. | Database row and artifact marker matched after restore. Disposable container and both volumes were removed. | Tests backup/restore mechanics only; it did not restore the user's real workspace, test real project login/export integrity, or verify backup encryption/off-host storage |
| 2026-12-17 | Live provider, public release, and real-workspace acceptance | NOT RUN | Requires owner decision or interactive check | No provider request and no public release were made. | Provider data transfer/cost/retention and source rights need owner/institutional review; user should manually check login, project/export visibility, launcher/browser behavior, and real export checksums |

## Beta readiness decision

The application’s automated workflow and local Hansard import rehearsal are different evidence. The offline suite, PostgreSQL workflow, container health, and a synthetic PostgreSQL/artifact restore drill now have evidence. The owner still needs to perform an interactive check against their own workspace and decide whether any real text may be sent to an AI provider. Public distribution remains blocked by the private/unlicensed decision, source and dependency rights, clean-checkout installation, and exact release-archive review in `RELEASE_REVIEW.md`. Research-performance claims need a separate untouched human-labelled evaluation; they are not established by this rehearsal.
