# Migrations

Each standard release that needs a manual step for existing repositories adds a file here named
`<from>-to-<to>.md` with exact commands, expected diffs and a rollback. Migrations are executed by a
human or agent in a dedicated update PR; Copier migrations and tasks are not used.
