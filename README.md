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

Use **Codebook & schema** to edit fields and choice definitions. Supported fields are single choice, multiple choice, boolean, ordinal, short text, long text, and evidence spans. Save drafts, inspect the JSON/YAML configuration, and publish an immutable study version. Use **Prompts** to choose the metadata sent to a model and render the exact request for a sample record.

Create development and held-out selections with a seed. The system excludes development examples from held-out selection, including duplicate text imported with a different ID. AI-assisted drafting receives selected development examples and returns an editable draft; it never publishes automatically.

Assign records to independent annotators. Autosaved drafts, submitted revisions, exact evidence offsets, and concurrent edit conflicts are retained. AI predictions are reviewed through the same form with their origin kept separate from human labels.

AI runs begin as previews. The preview freezes study, selection, prompt, output schema, provider, model, generation settings, and an approximate cost when pricing is supplied. Every record has durable attempts and validation status. Network outcomes that may have reached a provider are marked ambiguous and require explicit inspection before retrying.

Evaluation supports categorical, ordinal, Boolean, multilabel, and evidence metrics. Missing, invalid, and failed outputs remain separate from valid pairs. Reports pin the study hash, selection IDs, reference annotation revisions, and AI job. Exports require an explicit label source (human, raw AI, or reviewed AI) and include CSV, JSONL, configuration, evaluations, provenance, and SHA-256 checksums.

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

