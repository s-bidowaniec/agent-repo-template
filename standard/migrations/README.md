# Migrations

Each standard release that needs a manual step for existing repositories adds a file here named
`<from>-to-<to>.md` with exact commands, expected diffs and a rollback. Migrations are executed by a
human or agent in a dedicated update PR; Copier migrations and tasks are not used.

- [Adopt per-change files](per-change-files.md) after installing a release with generated aggregates.

## Known pitfalls

- Flipping `adopt_existing` from false to true in a later `copier update` removes the seed files an earlier render created (README, CHANGELOG, pyproject, docs). Set it at adoption time, or transplant manually.
