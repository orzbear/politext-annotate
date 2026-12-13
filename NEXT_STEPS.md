# Next steps, gaps, and solution options

The product direction is now defined in [PRODUCT_PLAN.md](PRODUCT_PLAN.md). Use [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md) as the authoritative execution order and phase gate. The items below remain the current gap inventory and should be scheduled through that checklist.

## Highest priority

### 1. Live PostgreSQL and Docker acceptance

Gap: local tests use SQLite and Compose syntax only.

Recommended solution: add a CI job that builds the image, starts PostgreSQL/web/worker, runs `pta init`, creates a user, and executes a small HTTP smoke test against the live container. Keep SQLite for fast unit tests.

### 2. Browser-level testing

Gap: HTTP integration tests validate routes but not browser JavaScript, form rendering, evidence selection, or navigation.

Recommended solution: add Playwright tests for login, task editing, prompt preview, evidence selection, job start/polling, and export downloads. Use a mocked provider service or worker fixture.

### 3. Real provider contract tests

Gap: the current end-to-end test mocks the provider boundary.

Recommended solution: add recorded/mock HTTP responses for OpenAI and Gemini covering valid structured output, malformed output, refusal, timeout, 429, 5xx, and provider schema mismatch. Keep real-provider smoke tests opt-in and never run them in ordinary CI.

### 4. Research-team adjudication

Gap: the current product supports pairwise evaluation but not a dedicated disagreement queue or adjudication record.

Recommended solution: add disagreement filters, an adjudicator assignment, an immutable adjudication revision, and explicit agreement reports. Preserve each original annotator label.

### 5. Import/export portability

Gap: task configuration can be downloaded, but complete project configuration import is not yet implemented.

Recommended solution: add a validated import endpoint for project/task setup, explicitly excluding corpus data, labels, sessions, and secrets. Require a preview and conflict policy before writing.

## Medium priority

- Add real provider usage/cost records with pricing timestamps and currency.
- Add queue pagination, search, and progress polling.
- Add retention/deletion controls for text, prompts, provider responses, and exports.
- Add redaction and provider-exclusion controls for sensitive metadata.
- Add PostgreSQL backup/restore and deployment documentation.
- Add release versioning, license, changelog, and fresh-checkout installation checks.

## Design principle

The manuscript informs the workflow discipline—explicit codebooks, held-out data, human validation, measurement of AI error, and provenance—not the substantive labels. Domain-specific projects should be expressed through task configuration or external analysis, not hard-coded into the application.
