# Release policy

This policy describes how maintainers prepare software releases. It does not grant rights to use, copy, modify, or redistribute this software or any research data.

## Current status

- The package metadata in `pyproject.toml` currently declares version `0.1.0`.
- Owner direction is to keep the repository private and unlicensed for now; no public release tag or source-code license has been recorded.
- Treat the current version as a development baseline, not evidence of a supported public release.
- Do not publish or redistribute the project. The owner has not granted source-code reuse rights, and release contents, dependencies, and data rights remain unreviewed. See [RELEASE_REVIEW.md](RELEASE_REVIEW.md).

## Versioning

Use Semantic Versioning (`MAJOR.MINOR.PATCH`) once a public API and release process are established. While the major version is zero, the public API may change and compatibility is not guaranteed. Increment the patch number for backwards-compatible fixes, the minor number for backwards-compatible functionality, and the major number for incompatible changes after the project reaches 1.0.0.

Keep `pyproject.toml` as the authoritative package version. A release tag uses the matching `v` prefix (for example, `v0.2.0`). Before publishing, verify that package metadata, tag, changelog heading, and release notes all name the same version. Do not change the version merely to create a release candidate; first complete the release checks below.

## Changelog

Maintain [`CHANGELOG.md`](CHANGELOG.md) by hand. Keep an `[Unreleased]` section and group user-facing changes under the headings Added, Changed, Deprecated, Removed, Fixed, Security, or Migration as applicable. Record observable product changes and upgrade actions; do not paste commit history or include secrets, private corpus text, personal data, or provider payloads.

When preparing a release, review the diff since the previous release, move applicable entries into a dated/versioned section, describe migration and known limitations, and leave a fresh `[Unreleased]` section. Link the release notes to the matching tag when published.

## Release checks and boundaries

Before public distribution, maintainers must:

1. Record the owner's source-code license decision and add the corresponding license file and package metadata, or explicitly decide to keep distribution private and unlicensed. The current decision is private and unlicensed; revisit it before any public distribution.
2. Review dependency licenses, notices, bundled assets, and any included examples.
3. Review corpus, annotation, quotation, and provider-data rights separately from the software license. A software license does not authorize redistribution of research data.
4. Complete the applicable checklist verification, inspect the exact release archive, and ensure no secrets, restricted corpus content, unreviewed provider data, or local artifacts are included.
5. Confirm package version, release tag, changelog, migration notes, and documented limitations agree.

Until these checks are complete, this policy and changelog are planning records only; they do not declare a public release.

## References

- [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html)
- [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/)
