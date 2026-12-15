# Political Text Annotator

Political Text Annotator is a self-hosted, corpus-neutral workspace for social-science text research. Researchers bring speeches, letters, posts, interviews, news, or other prepared text; define a versioned annotation task; code a development sample; connect OpenAI or Gemini; evaluate AI output against independent labels; and export a reproducible package.

Read [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) before extending or deploying this repository. It records the current implementation, known gaps, validation evidence, and useful reference code in the parent Hansard repository.

See [ACCEPTANCE_TESTING.md](ACCEPTANCE_TESTING.md) for the real-user workflow test and [NEXT_STEPS.md](NEXT_STEPS.md) for prioritized gaps and solution options.

The product direction is documented in [PRODUCT_PLAN.md](PRODUCT_PLAN.md). Every implementation phase has entry criteria, exit gates, and evidence requirements in [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md).

For Codex sessions, copy the short prompt in [CODEX_PROMPT.md](CODEX_PROMPT.md) to start the next checklist item or request a scoped review.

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

## Research workflow

Create a project and import UTF-8 CSV, JSONL, or TXT. An import preview maps the text and optional identifier columns, retains selected metadata, rejects malformed rows before writing, and creates immutable dataset versions. A changed import is a new version; earlier annotations continue to point to their original text hash.

New projects offer neutral starters for a custom codebook, a binary decision, or evidence-grounded coding. These starters are scaffolding only: researchers must replace the placeholder definitions and publish a task version before using the workflow for substantive analysis. Downloading a project configuration provides a portable setup template without copying corpus text, labels, or API keys. The default upload limit is 20 MiB per file and 40 MiB per combined preview; set `PTA_MAX_UPLOAD_MB` in `.env` to raise both limits deliberately.

Use **Codebook & schema** to edit fields and choice definitions. Categorical choices require a definition, inclusion rules, exclusion rules, and examples or borderline cases; each study also records decision rules for ambiguity and competing evidence. The editor and server validate this guidance and display the measurement level implied by each field type. Conditional visibility and requirements may depend on an earlier Boolean, single-choice, or ordinal field; inactive values are cleared. Supported fields are single choice, multiple choice, boolean, ordinal, short text, long text, and evidence spans. Save drafts, inspect JSON/YAML, publish immutable versions, and compare a draft with published codebooks or compare two published versions.

Every AI run freezes its selected study configuration and SHA-256 hash. It also records a content-derived prompt version and a rendered-request SHA-256 for each target; the worker checks the request hash before provider submission, and item results retain the identifiers. The run page links to the exact published codebook and hash used, even after the project draft changes. Per-record inspection distinguishes valid output, invalid structured output, provider refusal, and explicit abstention; the record page shows the structured result and provider attempt. AI-assisted codebook drafting produces a reviewable proposal; applying it changes the editable draft only. Publishing always requires a separate researcher action. Use **Prompts** to compose ordered system and user message sections with explicit separators, choose metadata, and preview the exact request for a development record. Preview, drafting, and test routes enforce development membership and reject held-out records or duplicate text hashes before preparing provider work. To test a saved prompt, select a published codebook and a development selection, review the frozen request preview, then explicitly start the provider run. Tests are limited to 50 records; an example matching the target by record ID or text hash is removed from that target's request. The test page lets researchers inspect each selected target individually, showing its text, full and sent metadata, examples, codebook, prompt context, provider, model, generation settings, and rendered request. Prompt tests can be compared when they use the same frozen development selection, ordered records, and codebook; the comparison highlights structured outcome differences and links to each exact run. Separate document or retrieved context is not configured yet. Existing single-template prompts are retained and rendered with their original message text.

Use **Experiments** to group annotation runs from a development selection. The first run fixes the selection and exact ordered record sample; additional runs must match it. Run comparison reports show configuration dimensions, per-record outcomes and request hashes, and supported reliability, missingness, invalid-output, usage-cost-estimate, and latency summaries. Compatible runs can use the same pinned independent reference-label revisions; shared label metrics are withheld across different codebooks. Held-out evaluations record first use and reuse, and require a fresh holdout after tuning. Experiment names and descriptions are metadata: do not put source text or personal information there. Experiment-group metadata is currently stored in the database and is not included in research ZIP exports.

Create development and held-out selections with a seed. The system excludes development examples from held-out selection, including duplicate text imported with a different ID. AI-assisted drafting receives selected development examples and returns an editable draft; it never publishes automatically.

Assign records to independent annotators. Autosaved drafts, submitted revisions, exact evidence offsets, and concurrent edit conflicts are retained. AI predictions are reviewed through the same form with their origin kept separate from human labels.

AI runs begin as previews. The preview freezes study, selection, prompt, output schema, provider, model, generation settings, and an approximate cost when pricing is supplied. Every record has durable attempts and validation status. Network outcomes that may have reached a provider are marked ambiguous and require explicit inspection before retrying.

Evaluation supports categorical, ordinal, Boolean, multilabel, and evidence metrics. Missing, invalid, and failed outputs remain separate from valid pairs. Reports pin the study hash, selections, reference annotation revisions, and AI job. Managers can inspect categorical confusion matrices and click development/annotation matrix cells to view matching records. A frozen-evaluation record view shows source text, evidence spans and offsets, pinned labels, and annotation revision history. For AI evaluations it also shows the model output and frozen prompt configuration, with a link to the rendered per-record request and provider attempt. Managers can download a Markdown methods report for a frozen evaluation; it summarizes the codebook, sample, run, prompt identifiers, and aggregate metrics without including corpus rows or individual labels. Review user-authored codebook and prompt text before sharing the report. Held-out reports retain aggregate matrices but do not expose record-level slices or record detail. Frozen two-annotator reports also have a disagreement queue; managers can assign disagreements to a third team member, who can save immutable draft revisions and submit a final decision with rationale. Submitted decisions are locked, and the original labels remain unchanged. Managers can also freeze team-level pairwise agreement for three or more annotators; reports pin exact submitted annotation revisions and show aggregate pair scores and coverage without record-level text, IDs, or labels. Nominal/Boolean fields use accuracy, ordinal fields use weighted kappa, multiple-choice fields use exact match, and evidence fields use exact span agreement; free text is marked for manual review. These pairwise means are not a multi-rater reliability coefficient. Exports require an explicit label source (human, raw AI, or reviewed AI) and include CSV, JSONL, configuration, evaluations, provenance, and SHA-256 checksums.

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

The software does not grant rights to uploaded texts, labels, quotations, or model outputs. Researchers must review source licences, privacy, provider terms, institutional requirements, and whether exported data may be redistributed. Keep `.env`, database volumes, raw data, and generated artifacts private unless the relevant rights are clear.
