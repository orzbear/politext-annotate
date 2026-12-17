# Political Text Annotator

Political Text Annotator is a self-hosted, corpus-neutral workspace for social-science text research. Researchers bring speeches, letters, posts, interviews, news, or other prepared text; define a versioned annotation task; code a development sample; connect OpenAI or Gemini; evaluate AI output against independent labels; and export a reproducible package.

Read [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) before extending or deploying this repository. It records the current implementation, known gaps, validation evidence, and useful reference code in the parent Hansard repository.

See [ACCEPTANCE_TESTING.md](ACCEPTANCE_TESTING.md) for the real-user workflow test and [NEXT_STEPS.md](NEXT_STEPS.md) for prioritized gaps and solution options.

Use [USER_GUIDE.md](USER_GUIDE.md) for the researcher workflow from launch through export. [FINAL_BETA_REHEARSAL.md](FINAL_BETA_REHEARSAL.md) contains the staged 1,000-record private Hansard rehearsal, acceptance criteria, and current evidence status. The Hansard preparation helper writes only to ignored `data/`; its output is private and is not an accuracy benchmark.

See [OPERATIONS.md](OPERATIONS.md) for deployment boundaries, backup/restore commands, and incident handling. A synthetic isolated PostgreSQL/artifact-volume restore drill passed; it does not verify a real workspace restore or encrypted off-host backups.

The product direction is documented in [PRODUCT_PLAN.md](PRODUCT_PLAN.md). Every implementation phase has entry criteria, exit gates, and evidence requirements in [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md).

For Codex sessions, copy the short prompt in [CODEX_PROMPT.md](CODEX_PROMPT.md) to start the next checklist item or request a scoped review.

On Windows, open `launcher.pyw` to start the guided local setup window. Choose **Set up and open** for a new workspace or select **I already have an administrator account** and choose **Start and open** for an existing one. The launcher generates the required local secrets, creates an administrator, starts the Compose services, waits for the health check, then opens the browser automatically. Existing-account mode hides password fields. Choose **Create another administrator account** to add an admin without replacing existing users. The launcher also shows whether an OpenAI or Gemini key is configured and explains that AI annotation needs one. Docker Desktop and Python 3.12 must already be installed. The launcher source is not yet packaged as a standalone executable.

The application is independent of the Australian Hansard repository. Hansard, campaign messages, interview transcripts, news, manifestos, and other prepared text datasets use the same `text` plus optional metadata contract.

## Run locally with Docker

1. Copy `.env.example` to `.env` and set a random `PTA_SECRET` (at least 32 characters) and `POSTGRES_PASSWORD`.
2. Apply the database schema and create the first administrator:

```powershell
docker compose --profile setup run --rm init
docker compose run --rm web pta create-user owner --admin
```

3. Start the web application and worker:

```powershell
docker compose up -d web worker
```

Open <http://127.0.0.1:8000>. The worker is separate so AI requests and large exports never block browser requests.

API keys are optional until an AI job is started. Put `OPENAI_API_KEY` and/or `GEMINI_API_KEY` in the ignored `.env` file, then recreate the `web` and `worker` services. Keys are never stored in the database or export packages.

Project managers can disable external provider submissions and configure case-insensitive literal terms to redact from rendered system/user messages before submission. Run previews freeze the policy hash, and the worker blocks a queued request if its project policy has since changed. Managers can explicitly apply those terms to stored metadata, prompt configurations, job/request/response data, and retrieval events after confirming the project name. This irreversible action is blocked while jobs are queued/running or a provider request is in flight; it removes generated job/export files and invalidates unstarted previews. Historical content hashes and frozen reports may no longer describe rewritten content. Database and artifact backups are separate copies and are not changed. Export jobs freeze six privacy choices for generated files; all categories are included by default and settings do not alter stored project data.

Managers can explicitly delete generated files for a completed export from its job page, or set a project retention period of 7, 30, 90, or 365 days in **Privacy & providers**. Expiration starts when generation completes; expired downloads are blocked, and the worker removes the files during its periodic cleanup while retaining the database job record and audit event. Existing projects default to indefinite retention. These controls affect export files only; source records, annotations, retrieval history, provider attempts, and other job data are not deleted.

Managers can separately configure whole-project data retention for 30, 90, 180, 365, or 730 days, or keep it indefinitely (the default). The countdown starts when the policy is saved and resets if saved again. At expiry, project access is blocked and the worker erases the complete project's records, annotations, retrieval data, jobs, attempts, audit history, and generated files, while retaining user accounts and a minimal global deletion marker. An in-flight provider call is allowed to finish before erasure. Separate database and artifact backups are not erased by this setting.

Project managers can permanently erase a whole project and its linked research data from **Privacy & providers** by entering the exact project name and confirming. This removes the project's database records, annotations/revisions, retrieval data, jobs/provider attempts, project audit history, and generated job files; it retains user accounts and a minimal global deletion marker. Deletion is blocked while work is queued, running, or in flight. It cannot erase separate database or artifact backups, so apply your backup retention policy separately.

## Research workflow

Create a project and import UTF-8 CSV, JSONL, or TXT. An import preview maps the text and optional identifier columns, retains selected metadata, rejects malformed rows before writing, and creates immutable dataset versions. A changed import is a new version; earlier annotations continue to point to their original text hash.

Managers can derive a new immutable dataset version segmented into paragraph or sentence child records. Each child retains its parent record ID, exact source-text offsets, content hash, and versioned segmentation configuration; the source records remain unchanged. The records view exposes lineage and adjacent structural context windows from the same parent. Sentence boundaries use a deterministic punctuation heuristic, so inspect the generated units before creating selections or annotating them.

New projects offer neutral starters for a custom codebook, a binary decision, or evidence-grounded coding. These starters are scaffolding only: researchers must replace the placeholder definitions and publish a task version before using the workflow for substantive analysis. Downloading a project configuration provides a portable setup template without copying corpus text, labels, or API keys. The default upload limit is 20 MiB per file and 40 MiB per combined preview; set `PTA_MAX_UPLOAD_MB` in `.env` to raise both limits deliberately.

Use **Codebook & schema** to edit fields and choice definitions. Categorical choices require a definition, inclusion rules, exclusion rules, and examples or borderline cases; each study also records decision rules for ambiguity and competing evidence. The editor and server validate this guidance and display the measurement level implied by each field type. Conditional visibility and requirements may depend on an earlier Boolean, single-choice, or ordinal field; inactive values are cleared. Supported fields are single choice, multiple choice, boolean, ordinal, short text, long text, and evidence spans. Save drafts, inspect JSON/YAML, publish immutable versions, and compare a draft with published codebooks or compare two published versions.

Every AI run freezes its selected study configuration and SHA-256 hash. It also records a content-derived prompt version and a rendered-request SHA-256 for each target; the worker checks the request hash before provider submission, and item results retain the identifiers. The run page links to the exact published codebook and hash used, even after the project draft changes. Per-record inspection distinguishes valid output, invalid structured output, provider refusal, and explicit abstention; the record page shows the structured result and provider attempt. AI-assisted codebook drafting produces a reviewable proposal; applying it changes the editable draft only. Publishing always requires a separate researcher action. Use **Prompts** to compose ordered system and user message sections with explicit separators, choose metadata, and preview the exact request for a development record. Preview, drafting, and test routes enforce development membership and reject held-out records or duplicate text hashes before preparing provider work. To test a saved prompt, select a published codebook and a development selection, review the frozen request preview, then explicitly start the provider run. Tests are limited to 50 records; an example matching the target by record ID or text hash is removed from that target's request. The test page lets researchers inspect each selected target individually, showing its text, full and sent metadata, examples, codebook, prompt context, provider, model, generation settings, and rendered request. Prompt tests can be compared when they use the same frozen development selection, ordered records, and codebook; the comparison highlights structured outcome differences and links to each exact run. Existing single-template prompts are retained and rendered with their original message text.

Use **Experiments** to group annotation runs from a development selection. The first run fixes the selection and exact ordered record sample; additional runs must match it. Run comparison reports show configuration dimensions, per-record outcomes and request hashes, and supported reliability, missingness, invalid-output, usage-cost-estimate, and latency summaries. They also compare every run pair on status agreement and jointly valid coverage, with per-field exact label stability when the codebook hash matches; label stability is descriptive and is withheld across differing codebooks. Compatible runs can use the same pinned independent reference-label revisions; shared label metrics are withheld across different codebooks. Held-out evaluations record first use and reuse, and require a fresh holdout after tuning. Experiment names and descriptions are metadata: do not put source text or personal information there. Experiment-group metadata is currently stored in the database and is not included in research ZIP exports.

Managers can freeze labelled development-example sources from a published codebook, development selection, and one chosen annotator's complete submitted labels. Source versions pin the exact dataset records, text hashes, annotation revisions and label values, and are immutable; held-out and duplicate-text records are rejected. The retrieval service supports deterministic BM25 lexical ranking and cosine semantic or hybrid ranking over verified source versions. Researchers can pin ordered examples from that source and optionally balance the remaining results across one categorical label field. Invalid or excluded pins are rejected. A retrieval request must name a separate development target selection from the same dataset version; source and target selections are checked for record-ID, text-hash, duplicate-text, held-out, and same-document sibling overlap, including pinned examples. Target records and hashes are automatically excluded. Managers can prepare a controlled **Experiments** comparison with no examples, fixed examples, and retrieved examples on the same ordered development targets. The published codebook/instructions and provider/model/settings are held constant, and fixed/retrieved counts must match. These remain preview jobs until explicitly started. The frozen report compares paired accuracy, valid coverage, and usage-based cost across conditions; unavailable usage/pricing is labelled unavailable. Error rows link to a manager view of the exact retrieved passages, ranking, source version, query, and annotation/text revision provenance. Query text and rendered context (including example text and labels) are stored in the application database; ZIP provenance omits raw fixed/retrieved example passages and rendered preview content. Semantic and hybrid ranking use caller-supplied embeddings; the service does not generate embeddings or send text to a provider. Preparing a comparison does not call a provider; starting its runs can incur provider charges. Retrieval/context retention controls remain unimplemented.

Create development and held-out selections with a seed. The system excludes development examples from held-out selection, including duplicate text imported with a different ID. AI-assisted drafting receives selected development examples and returns an editable draft; it never publishes automatically.

Assign records to independent annotators. Autosaved drafts, submitted revisions, exact evidence offsets, and concurrent edit conflicts are retained. AI predictions are reviewed through the same form with their origin kept separate from human labels.

AI runs begin as previews. The preview freezes study, selection, prompt, output schema, provider, model, generation settings, and an approximate cost when pricing is supplied. Job monitors show status and resolved-item counts, refresh active runs, and paginate item history; pause/resume and acknowledged retry controls make recovery visible. For a non-held-out annotation run, a manager can prepare a separate preview using a different model from the same provider while preserving the frozen sample, codebook, prompt, examples and generation settings. The alternative must be explicitly started, may incur charges, and records its source run. Network outcomes that may have reached a provider are marked ambiguous and require explicit inspection before retrying.

Evaluation supports categorical, ordinal, Boolean, multilabel, and evidence metrics. Missing, invalid, and failed outputs remain separate from valid pairs. Reports pin the study hash, selections, reference annotation revisions, and AI job. Managers can inspect categorical confusion matrices and click development/annotation matrix cells to view matching records. A frozen-evaluation record view shows source text, evidence spans and offsets, pinned labels, and annotation revision history. For AI evaluations it also shows the model output and frozen prompt configuration, with a link to the rendered per-record request and provider attempt. Managers can download a Markdown methods report for a frozen evaluation; it summarizes the codebook, sample, run, prompt identifiers, and aggregate metrics without including corpus rows or individual labels. Review user-authored codebook and prompt text before sharing the report. Held-out reports retain aggregate matrices but do not expose record-level slices or record detail. Frozen two-annotator reports also have a disagreement queue; managers can assign disagreements to a third team member, who can save immutable draft revisions and submit a final decision with rationale. Submitted decisions are locked, and the original labels remain unchanged. Managers can also freeze team-level pairwise agreement for three or more annotators; reports pin exact submitted annotation revisions and show aggregate pair scores and coverage without record-level text, IDs, or labels. Nominal/Boolean fields use accuracy, ordinal fields use weighted kappa, multiple-choice fields use exact match, and evidence fields use exact span agreement; free text is marked for manual review. These pairwise means are not a multi-rater reliability coefficient. Exports require an explicit label source (human, raw AI, or reviewed AI) and include CSV, JSONL, sanitized study configuration, a frozen-provenance methods report, evaluations, provenance, and SHA-256 checksums. The export methods report covers corpus/unit, sampling, codebook, prompt/model, retrieval, validation, and final label source; it omits source passages, individual labels, record IDs, and annotator identities. Review user-authored names and procedure text before sharing.

## Development

The repository has no dependency on the parent Hansard project. For local tests without Docker, use SQLite:

```powershell
$env:PYTHONPATH = "src"
$env:PTA_DATABASE_URL = "sqlite:///test.db"
$env:PTA_SECRET = "a-local-development-secret-with-32-chars"
python -m pytest -q
python -m ruff check src tests
python -m compileall -q src tests
```

SQLite is a test convenience. PostgreSQL through Docker is the supported team deployment database.

## Data and publication

The software does not grant rights to uploaded texts, labels, quotations, or model outputs. Researchers must review source licences, privacy, provider terms, institutional requirements, and whether exported data may be redistributed. Keep `.env`, database volumes, raw data, and generated artifacts private unless the relevant rights are clear. The owner has chosen to keep this repository private and unlicensed for now; no source-code reuse rights are granted. See [RELEASE_POLICY.md](RELEASE_POLICY.md), [RELEASE_REVIEW.md](RELEASE_REVIEW.md), and the [CHANGELOG.md](CHANGELOG.md) for release status and preparation evidence.

Research exports provide six frozen privacy choices for source text, metadata, identifiers, free-text annotation values, prompt/codebook content, and provider provenance. Choices affect generated export files and methods reports; they do not alter stored project data. Defaults include all categories, so review the export and user-authored names before sharing.
