# Next steps, gaps, and solution options

The product direction is now defined in [PRODUCT_PLAN.md](PRODUCT_PLAN.md). Phase 1 deployment and test foundation work is complete for private development. Use [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md) as the authoritative execution order and phase gate; remaining gaps below are scheduled by its later phases.

## Next implementation phase

Phases 2 Codebook Studio, 3 Prompt Studio, 4 Experiment Lab, and 5 Collaboration and error analysis are complete for their defined private-development scopes. Phase 5 now includes pairwise team-agreement reports pinned to exact annotation revisions, as well as disagreement adjudication and record-level error inspection. Phase 6 Retrieval and contextual text annotation is the next planned phase, but its entry criteria still need to be checked; no Phase 6 work has started. See the verified criteria and evidence in [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md). Experiment-group metadata is not included in research ZIP exports. A synthetic municipal rapid-bus stance codebook remains available for software acceptance testing only. It is not research-validated; obtain an independently reviewed, rights-cleared codebook before making substantive research claims.

## Remaining high-priority gaps

### 1. Expand PostgreSQL and deployment coverage

The full workflow now passes against an isolated PostgreSQL 16 test database, and Docker startup has been smoke-tested. Expand PostgreSQL coverage to individual persistence services, simultaneous worker claims, migration upgrades, container restart, and backup/restore.

### 2. Real-provider acceptance (opt-in)

Mocked OpenAI and Gemini contract fixtures cover success and common failures. Keep real-provider checks explicit, use synthetic text, document possible charges and provider retention, and never run them in ordinary CI.

### 3. Research-team adjudication and agreement

Phase 5 is complete: third-party adjudicator assignment, append-only draft/final decisions, original-label preservation, confusion-matrix drill-down, frozen record inspection, methods reports, and manager-only pairwise agreement summaries for three or more annotators are implemented. PostgreSQL deployment and broader operational evidence remain separate validation gaps tracked below and in the checklist.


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

The manuscript informs the workflow disciplineâ€”explicit codebooks, held-out data, human validation, measurement of AI error, and provenanceâ€”not the substantive labels. Domain-specific projects should be expressed through task configuration or external analysis, not hard-coded into the application.
