# Changelog

All notable user-facing changes are recorded here. This project has no published release yet; `pyproject.toml` currently declares `0.1.0` as its development package version. See [RELEASE_POLICY.md](RELEASE_POLICY.md).

## [Unreleased]

### Added

- Research workflow for text import, codebook configuration, human annotation, AI annotation, evaluation, and reproducible export.
- Prompt preview and comparison, development-sample experiments, and record-level inspection of frozen annotation and prediction provenance.
- Codebook-aware retrieval experiments with source and target leakage checks, passage inspection, and segmentation context windows.
- Team disagreement review, adjudication, agreement reporting, and methods reports.
- Project and export retention, deletion, redaction, provider-use controls, and export privacy choices.
- Operations, acceptance, and formative pilot documentation.

### Changed

- Existing studies and annotations use versioned configurations, revisions, and explicit evaluation samples to support reproducibility.

### Security

- Provider requests and research exports have configurable privacy controls; users remain responsible for source-data rights, provider terms, and reviewing generated files before sharing.

### Migration

- Database schema upgrades are numbered through migration v10. Back up the database and generated artifacts together before upgrading; follow [OPERATIONS.md](OPERATIONS.md) and verify the target release's migration notes.

### Known limitations

- This is not a published or licensed release. Public deployment, a fresh confirmatory holdout with double-coded human references, retrieval-quality validation, HTTPS deployment, restart recovery, and backup/restore acceptance remain outstanding. See [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).
