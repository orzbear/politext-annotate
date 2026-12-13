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

The end-to-end test uses SQLite, FastAPI's HTTP test client, and a mocked provider. It does not send text to OpenAI or Gemini and does not incur API charges.

## Verified workflow

`tests/test_workflow.py` performs the following in order:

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

## Edge cases covered

The edge-case tests cover invalid UTF-8, malformed JSONL, duplicate IDs, invalid metadata, invalid prompt templates, invalid evidence spans, provider capability mismatches, retry/ambiguity flags, and CSV formula-injection protection.

## Not yet verified by this suite

- Live PostgreSQL startup and migration recovery.
- A real Docker image build and container restart sequence.
- Real OpenAI/Gemini HTTP responses, provider rate limits, refusals, and billing metadata.
- Browser rendering in Playwright across multiple browsers.
- Large-corpus performance and concurrent workers.
- Backup/restore, HTTPS deployment, and production secret rotation.

