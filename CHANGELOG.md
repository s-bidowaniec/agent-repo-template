# Changelog

All notable changes are recorded here ([Keep a Changelog](https://keepachangelog.com/en/1.1.0/), [SemVer](https://semver.org/)).

## [Unreleased]

## [1.0.0rc19] - 2026-12-05

### Changed

- STD-030 blocks additional GIS, CAD, mesh and survey formats, project PDFs,
  recognizable 2DM records, and dense coordinate series.
- Data-file waivers now require a size limit and SHA-256 digest in the fixture
  registry. Convert legacy `paths` and `STD-030.data-file` entries to verified
  registrations before upgrading. CSV and XLSX are blocked at every size.

### Added

- Local and private CI scans can use an external denylist of case-insensitive
  regular expressions. Findings omit matched content and redact matched file names.

## [1.0.0rc18] - 2026-12-04

### Changed

- The managed Rust toolchain and reusable GitHub workflow use Rust 1.96.0. Repositories
  retain ownership of their Cargo MSRV.

### Fixed

- The Rust dependency audit uses cargo-deny 0.20.2 to read CVSS 4.0 advisories.
- Managed Clippy configuration inherits the MSRV from each crate's Cargo manifest.
- Conformance reports MCP prefix mismatches. Before running Copier, `standard-update`
  rejects mismatched stored namespace answers unless explicitly overridden and refuses
  overrides that would discard a declared capability or clear or replace a declared
  MCP prefix. It prints overrides that preserve the repository's declared settings.
- `standard-update` accepts capability lists in any order, including duplicates. It
  checks repository-owned files before running Copier and identifies the failed step
  if an update may have partially changed the worktree.

## [1.0.0rc17] - 2026-12-03

### Fixed

- GitHub and Forgejo queue review gate runs per PR so description edits let active runs
  finish. GitHub also retains multiple pending review runs during bursts of edits.

## [1.0.0rc16] - 2026-12-03

### Fixed

- An adopted repository with an empty baseline can enable the Python ratchet in a reviewed
  PR. Conformance verifies eligibility against the protected merge base, and quality checks
  that the baseline matches the pinned Ruff and mypy findings at the PR head.
- GitHub and Forgejo check conformance and Python quality at the PR head. Forgejo conformance
  explicitly fetches the PR base before comparing the baseline.

## [1.0.0rc15] - 2026-12-03

### Fixed

- GitHub and Forgejo jobs install uv from the official release archive and verify its
  SHA-256 using the shared toolchain pins. The Forgejo quality job fetches the PR base
  explicitly before running the ratchet.
- Local test-tier runs on macOS use the Linux selections. The contract-directory task
  validates additional selectors before the required tier runs them.
- Template tests check that Copier's repository-owned file choices match the managed
  file manifest.

## [1.0.0rc14] - 2026-12-03

### Added

- Declare required repository recipes in `checks.required`. The shared quality gates
  validate the Just graph and fail when a required recipe is missing, fails, or reports a skip.
  Forgejo includes a required Windows quality job when the Windows capability is enabled.
- Declare test collection, required execution, and manually dispatched stages in
  `test_tiers`, with confined selectors, per-OS applicability, dependency groups, and
  producer checks.
- Build records the current sdist and wheel. Smoke verifies their digests, installs locked
  runtime dependencies in a fresh venv, and checks distribution metadata, module ownership,
  and optional installed resources outside the checkout.
- Documentation checks recognize explicit HTML anchor aliases, require unique numbered ADRs
  and index rows, verify `llms.txt` coverage, and validate optional work-plan evidence tables.
- Data checks scan both the Git index and the working tree, recognize database sidecars
  and data directory families, and verify fixture hashes and provenance.
- An opt-in Ruff and mypy ratchet compares individual diagnostics with the protected merge
  base and requires clean diagnostics in changed scopes.
- Contract test helpers verify emitted CLI schemas, error codes, exit status, conditional
  retries, path refusal, publication readback, and worker closure.
- Copier can preserve repository-owned protocol schemas and policy docs at selected managed
  paths while conformance continues to validate the files.

## [1.0.0rc13] - 2026-12-03

### Added

- Conformance validates repository-owned `schemas/error-codes.local.json` extensions and
  rejects collisions with the managed catalog.
- Added private namespace overlays for conformance and Markdown generation. The bundled
  registry contains only public allocations and the example, and conformance checks
  collisions across the bundled registry and overlay.

### Fixed

- The review gate accepts an optional parenthetical qualifier on the single review record heading.
- Managed smoke installs the locked runtime dependencies, including Git sources, before installing
  and importing the built wheel in an isolated environment.
- The `deny` recipe identifies `cargo deny check` as the skipped command when pip-audit still runs.
- Managed Copier updates synchronize the selected profile in `.repo-standard.toml`. Documented
  switching an existing Python repository to mixed and tested it from rc12.

## [1.0.0rc12] - 2026-12-03

### Changed

- Contract change to `platform-contract/1`: CLI envelopes and log records represent
  `duration_ms` as non-negative integer milliseconds. The checker emits whole milliseconds.
- GitHub generates a separate managed `standard.yml` for conformance. Repositories carrying
  a CI drift exception can preserve their `ci.yml` with the `repo_owned_ci` Copier answer.
- `.standard/fixtures.toml` supports exact-path, per-rule STD-030 waivers. Legacy `paths`
  entries waive only the data-file rule.

### Fixed

- The data scanner accepts the `git@` transport user in URLs and SCP-style remotes, and the
  placeholder checker accepts a literal closing Copier variable delimiter.
- The rendered toolchain pins pytest 9.0.3. Conformance verifies rendered Python toolchain pins
  alongside dependency pins.
- A first adoption can establish a baseline when the base commit has no Copier answers.
- The Git attributes comment documents LF for PowerShell and CRLF for batch and CMD.

## [1.0.0rc11] - 2026-12-02

### Fixed

- Documented the trusted local Forgejo review gate for the first adoption PR and the exact
  Forgejo status contexts to require after adoption.
- `just standard-update` forwards Copier answers and synchronizes the forge, review policy,
  release pins and `uv.lock`. Conformance identifies stale settings after a plain Copier update.
- The docs checker treats unstaged deletions as absent. Links to deleted files are reported at
  the source link.
- Copier preserves repository-owned `tools/check_docs.py` and `tools/check_no_data.py` on
  adoption and update.

## [1.0.0rc10] - 2026-12-02

### Added

- Copier's `forge=forgejo` profile renders exact-managed Forgejo Actions workflows for conformance,
  `just check`, and a trusted-base review gate that validates the PR review record against the
  current head SHA. GitHub remains the default.

### Changed

- Forgejo workflows use the Copier `forgejo_runner` label, which defaults to `self-hosted`.
  The quality gate pins `rust-just` to 1.43.1 and requires gitleaks 8.21.2.
- Both forges default to `review_policy = "model-record"`. The review gate checks the live PR
  description for an independent review of the current head. Repositories can opt into
  `owner-approval` to require maintainer approval or attestation.

## [1.0.0rc9] - 2026-12-02

Supersedes `v1.0.0rc8`, which was tagged by mistake with a broken test module (syntax error) and must not be used. Content is otherwise the rc8 list below.

## [1.0.0rc8] - 2026-12-02 (withdrawn)

### Security

- The public registry (`standard/namespaces.toml`, `docs/NAMESPACES.md`) and ownership text no longer name private repositories. The real inventory is supplied privately with `repo-standard check --registry FILE` (or `REPO_STANDARD_REGISTRY`); without it, code is checked against the prefixes declared in `.repo-standard.toml`. Tags `v1.0.0rc1` to `v1.0.0rc7` still contain the earlier registry.

### Changed

- Review gate: maintainers come from the base commit's CODEOWNERS (with an explicit bootstrap input), the latest decisive review of each reviewer counts, and `review.yml` re-runs on `pull_request_review`.
- Conformance passes `--merge-base origin/<base>` on pull requests; a baseline that cannot be read at the base fails closed, a missing one is empty.
- Test: `copier update` with `adopt_existing=true` preserves repository-owned files.

## [1.0.0rc7] - 2026-12-02

### Fixed

- `scripts/setup_labels.py` carries inline `noqa` again: a per-file ignore in the shared `.standard/ruff.toml` is overridden by the repository's own `per-file-ignores`. A test now runs ruff on every rendered profile.
- The seed package docstring ends with a period (D400 and D415 on rendered repositories).

### Migration note

Changing `adopt_existing` from false to true through `copier update` deletes seed files that earlier renders created. Adopt existing repositories with `adopt_existing=true` from the start, or transplant by hand.

## [1.0.0rc6] - 2026-12-02

### Added

- Answer `adopt_existing`: no seed package, crate, justfile, README, ADR or planning files are created or recreated in an existing repository.
- `.standard/fixtures.toml` key `language_paths` registers deliberate non-English fixtures for STD-090.

### Changed

- `docs/onboarding.md` is a seed file (it describes `just` tasks that adopters may not have yet).
- Agent trailers such as `noreply@vendor` are allowed by STD-030.email; `.env.example` is not a secret file.
- `scripts/setup_labels.py` has no inline `noqa`; `.standard/ruff.toml` carries a scoped per-file ignore.
- README documents the list syntax for `capabilities`.

### Fixed

- The reusable Python workflow builds the wheel before the installed-wheel smoke test.

## [1.0.0rc5] - 2026-12-02

### Added

- `just standard-update` also rewrites the version in `.repo-standard.toml` and `AGENTS.md` and the `repo-standard` source rev in `pyproject.toml`; conformance reports `STD-001.version-mismatch` and `STD-001.pin-mismatch` when they drift from `.copier-answers.yml`.

## [1.0.0rc4] - 2026-12-02

### Fixed

- `just standard-update VERSION` resolves the release SHA from the recorded https template source and refreshes `standard_sha` and `standard_version`, so the CI pins move with the update.

## [1.0.0rc3] - 2026-12-02

### Fixed

- Every profile seeds `tests/contract/test_repo_config.py`, so `mypy` and `pytest tests/contract` no longer fail on an empty directory.

## [1.0.0rc2] - 2026-12-02

### Changed

- Tool pins: copier 9.14.1 (advisories PYSEC-2026-2134/2135 fixed there) and pytest 9.0.3 (PYSEC-2026-1845), found by the pinned pip-audit.
- Namespace check compares env prefixes without the trailing underscore.

### Fixed

- `repo-standard task smoke` resolves the wheel path before installing.
- `scripts/setup_labels.py` passes the standard lint rules.

### Added

- Copier template with profiles `python`, `rust`, `mixed`, `assets`.
- `repo-standard` checker: drift, docs, data, namespaces, pins, baseline ratchet, exceptions, review gate.
- Reusable workflows: conformance, review, python, rust, release.
- Namespace registry and generated `docs/NAMESPACES.md`.
