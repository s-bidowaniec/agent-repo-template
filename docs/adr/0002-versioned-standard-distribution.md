# ADR 0002: Versioned standard distribution

- Status: Accepted
- Date: 2026-12-02
- Supersedes: none (ADR 0001 lives in generated repositories and adopts the platform contract)

## Context

Seven repositories carried hand-copied standard files with no way to know which version they had or
to roll out a fix. A warn-only CI switch let drift accumulate.

## Decision

Distribute the standard as a Copier template released by immutable tags (`vX.Y.Z`, candidates
`vX.Y.ZrcN`). Each repository records the answers in `.copier-answers.yml` and pins reusable
workflows by the full commit SHA of the release. A shared checker (`repo-standard`, installed from
the same release) compares exact files with a fresh render. Template tasks and migrations are not
used, so no `--trust` is needed. Third-party actions and hooks are pinned by full SHA in
`standard/toolchain.toml`.

## Alternatives rejected

- Git submodule or subtree of shared files: no per-profile applicability, no 3-way update.
- Copy and paste with a warn-only gate: drift is invisible and permanent.
- Floating `@v1` workflow references: a moved tag changes every repository at once.

## Consequences

Release candidates are consumed first by canary repositories. A major release must ship a migration
note under `standard/migrations/`. Exceptions are structured and expire.

## Compatibility and migration

Existing repositories adopt in a dedicated PR; see `docs/standard-ownership.md`.

## Validation

`python/tests/test_template_profiles.py` and `test_template_update.py`.
