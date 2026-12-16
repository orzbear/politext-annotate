# Release readiness review

Review date: 2026-12-16

This records a local, non-publishing review. It is not legal advice, a public release, or a grant of rights. The owner-directed choice for now is to keep this project private and unlicensed. Do not publish a package or push a public release while the open checks below remain.

## Source-code distribution decision

- Decision: keep the repository private and unlicensed for now.
- No `LICENSE`/`COPYING` file or SPDX license metadata is added. No permission to reuse or redistribute the source code is granted by this review.
- A Git remote named `origin` is configured, but its hosting visibility could not be verified locally (`gh` CLI is unavailable). Confirm the host repository is private before pushing further work; no push or visibility change was made.

## Dependency inventory and rights

`pyproject.toml` declares eight direct runtime requirements: FastAPI, Uvicorn, SQLAlchemy, Psycopg with its binary extra, argon2-cffi, Jinja2, python-multipart, and PyYAML. `requirements.lock` has 28 exact pins, but it is not a clean lock for the current environment: only 6 pins match, 21 installed package versions differ, and pinned setuptools 81.0.0 is absent. The lock has no hashes and does not record the development extras. Therefore, dependency license metadata gathered from the active environment cannot be treated as the license inventory for the locked release dependencies.

The active environment's direct-package metadata reports MIT for FastAPI, SQLAlchemy, and argon2-cffi; BSD-3-Clause for Uvicorn; LGPL-3.0-only for Psycopg and psycopg-binary; Apache-2.0 for python-multipart; and incomplete legacy license metadata for Jinja2 and PyYAML. These are preliminary package metadata observations, not legal clearance. Exact dependency versions, transitive notices, and bundled asset obligations still need review against the final resolved lock.

**Result: blocked for public distribution.** Refresh the lock from a clean, reviewed environment, include the build and development dependencies needed by the documented workflow, capture hashes where practical, then review upstream license texts and notices for those exact versions and packaged assets. Do not infer permission solely from a package's short metadata field.

## Data and example rights

The prior project's `docs/LICENSING_AND_DATA_POLICY.md` says raw parliamentary source is private and processed-text redistribution is `pending_review`. [PHASE7_PILOT_REPORT.md](PHASE7_PILOT_REPORT.md) records that the Hansard corpus, record-level outputs, and full exports remain in the sibling project; this repository contains only aggregate pilot results and hashes. The current repository's sample fixture contains short generic synthetic examples, but synthetic status does not establish rights for any future corpus or user content.

**Result: do not distribute Hansard text, annotations, quoted text, provider data, or exports until source terms, rights to derived text/labels, privacy, provider terms, and institutional requirements are individually cleared.** The software license (when one is eventually chosen) will not grant those data rights.

## Fresh-source install check

A temporary filtered snapshot was assembled from the current working tree's tracked and non-ignored untracked files. It excluded `.env`, databases, virtual environments, caches, `debug.log`, and data directories. A new Python interpreter was created and the built wheel installed into it; `pta --help` passed.

This is a limited smoke check, not a complete fresh-checkout installation: the isolated pip installation first failed because build isolation could not reach PyPI to fetch `setuptools>=75`. The successful wheel install used the system setuptools to build without isolation, and the CLI smoke test exposed the existing `.venv` runtime packages through `PYTHONPATH`. Dependency resolution from the lockfile and a fully isolated end-to-end setup therefore remain unverified.

## Local archive inspection

Wheel and source distribution built from the filtered current-worktree snapshot (version `0.1.0`; artifacts remain in the local temporary review directory, not the repository):

| Artifact | Size | SHA-256 | Inspection |
|---|---:|---|---|
| `political_text_annotator-0.1.0-py3-none-any.whl` | 128,930 bytes | `86977801c60816f2a50484cd8da9b6b30f0ab1e867dd0336d8f44d7b828f61ff` | 49 entries; no license/notice file; no local database, debug log, `.env`, data directory, or matching credential-pattern strings found. |
| `political_text_annotator-0.1.0.tar.gz` | 161,952 bytes | `247e38f473926b500a2bb7800c1c8ceb563cff1fc6ca9b56a778669c6a72a378` | 79 entries; no license/notice file; no local database, debug log, `.env`, data directory, or matching credential-pattern strings found. |

Final filtered snapshot and artifacts are under `C:\Users\Orzbear\AppData\Local\Temp\pta-final-release-review-w9ibs71m\`. Installing the wheel in a newly created interpreter and running `pta --help` both passed, with the existing development environment's runtime dependencies exposed as described above.

The archive scan used a limited set of filename exclusions and common credential patterns; it cannot prove an archive contains no sensitive material. This build came from a filtered worktree snapshot, not a tagged clean Git checkout. Rebuild and inspect the exact archive from the reviewed release commit before any distribution. No artifact was published.

## Remaining release blockers

- Keep the hosting repository private; verify its actual visibility before pushing.
- Refresh and review a complete, hash-pinned dependency/build lock and upstream notices.
- Obtain formal rights review for source corpus, derived text, annotations, provider data, and any user-supplied content intended for distribution.
- Repeat installation from a clean checkout with dependency resolution available and no reused development-environment packages.
- Repeat archive inspection from a reviewed release commit, with human review of every included file.
- Continue to defer a source-code license until the owner wants to grant reuse rights.
