# Next steps, gaps, and solution options

The product direction is now defined in [PRODUCT_PLAN.md](PRODUCT_PLAN.md). Phase 1 deployment and test foundation work is complete for private development. Use [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md) as the authoritative execution order and phase gate; remaining gaps below are scheduled by its later phases.

## Next implementation phase

Phases 2 Codebook Studio and 3 Prompt Studio are complete for their defined scopes. Phase 4 Experiment Lab is underway: managers can create experiment groups anchored to a development run and add runs only when the selection and ordered sample match. The next eligible item is comparing provider/model/codebook/prompt/context/generation settings in [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md). Experiment groups are not yet included in research ZIP exports. A synthetic municipal rapid-bus stance codebook remains available for software acceptance testing only. It is not research-validated; obtain an independently reviewed, rights-cleared codebook before making substantive research claims.

## Remaining high-priority gaps

### 1. Expand PostgreSQL and deployment coverage

The full workflow now passes against an isolated PostgreSQL 16 test database, and Docker startup has been smoke-tested. Expand PostgreSQL coverage to individual persistence services, simultaneous worker claims, migration upgrades, container restart, and backup/restore.

### 2. Real-provider acceptance (opt-in)

Mocked OpenAI and Gemini contract fixtures cover success and common failures. Keep real-provider checks explicit, use synthetic text, document possible charges and provider retention, and never run them in ordinary CI.

### 3. Research-team adjudication

The product supports pairwise evaluation but not a dedicated disagreement queue or adjudication record.

Add disagreement filters, adjudicator assignment, immutable adjudication revisions, and agreement reports while preserving every original label.

### 4. Import/export portability

Task configuration can be downloaded, but complete project configuration import is not implemented.

Add a validated setup-only import that excludes corpus data, labels, sessions, and secrets, with a preview and conflict policy before writing.


## Medium priority

- Add real provider usage/cost records with pricing timestamps and currency.
- Add queue pagination, search, and progress polling.
- Add retention/deletion controls for text, prompts, provider responses, and exports.
- Add redaction and provider-exclusion controls for sensitive metadata.
- Add PostgreSQL backup/restore and deployment documentation.
- Add release versioning, license, changelog, and fresh-checkout installation checks.

## Design principle

The manuscript informs the workflow discipline—explicit codebooks, held-out data, human validation, measurement of AI error, and provenance—not the substantive labels. Domain-specific projects should be expressed through task configuration or external analysis, not hard-coded into the application.
