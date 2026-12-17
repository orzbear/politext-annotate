# Next steps, gaps, and solution options

The researcher guide and current final beta rehearsal checklist are [USER_GUIDE.md](USER_GUIDE.md) and [FINAL_BETA_REHEARSAL.md](FINAL_BETA_REHEARSAL.md). The private unlabelled 1,000-record import file has been prepared under ignored `data/`; automated import/configuration, PostgreSQL workflow, container health, and synthetic database/artifact backup-restore checks pass. The owner still needs an interactive smoke check against their real workspace. Do not treat the sample as a model evaluation set.

The product direction is now defined in [PRODUCT_PLAN.md](PRODUCT_PLAN.md). Phase 1 deployment and test foundation work is complete for private development. Use [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md) as the authoritative execution order and phase gate; remaining gaps below are scheduled by its later phases.

## Next implementation phase

Phases 2–6 are complete for their defined private-development and synthetic-acceptance scopes. Phase 7 implementation and its formative real-text pilot gate are complete. The full test suite and v9-to-v10 migration passed against disposable PostgreSQL 16. The pilot used a rights-restricted Australian Hansard package already present in the prior project, plus existing human references and saved model runs; no new provider call occurred. See [PHASE7_PILOT_REPORT.md](PHASE7_PILOT_REPORT.md) and [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md). Its 120-record evaluation sample was compared across configurations, so a fresh locked holdout and double-coded human references remain needed for confirmatory claims. HTTPS deployment, container restart recovery, and backup/restore acceptance remain unverified. Before substantive retrieval claims, each project still needs its own labelled development sample, no-retrieval baseline, independent references, and reviewed codebook. Retrieval-quality validation against human judgments is not yet recorded. Stored-data redaction does not scrub independent backups, and historical hashes may no longer describe rewritten content. Experiment-group and raw retrieval-query records are not included as complete database entities in research ZIP exports; the methods report documents retrieval settings and query text while excluding retrieved passages; ZIP run provenance omits raw examples and rendered context. A synthetic municipal rapid-bus stance codebook remains software acceptance material only, not research validated.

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
- Add search and filtering for large datasets, assignments, and audit events; job progress and run-item pagination are implemented.
- Review whether additional per-entity retention controls are needed; stored-data literal redaction is available for metadata, prompts, provider history, and retrieval events. Whole-project automatic retention expires all linked project rows and job artifacts; per-entity lifetimes are not configurable, and database/artifact backups remain separate copies.
- The synthetic PostgreSQL plus artifact-volume backup/restore drill passed on 2026-12-17. The owner still needs to confirm their real workspace's login, expected projects and export integrity; encrypted off-host backups and recovery timing remain deployment decisions/checks.
- Release preparation: the owner chose private/unlicensed status for now; the versioning policy and changelog are documented. Before any public release, verify hosting visibility, refresh and review the dependency lock/notices, clear data rights, complete a fully isolated fresh-checkout install, and inspect the exact archive from a reviewed release commit. See [RELEASE_POLICY.md](RELEASE_POLICY.md) and [RELEASE_REVIEW.md](RELEASE_REVIEW.md).

## Design principle

The manuscript informs the workflow disciplineâ€”explicit codebooks, held-out data, human validation, measurement of AI error, and provenanceâ€”not the substantive labels. Domain-specific projects should be expressed through task configuration or external analysis, not hard-coded into the application.
