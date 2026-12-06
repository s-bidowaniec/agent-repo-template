---
title: Parallel work
summary: Issue claims, changelog fragments, and generated documentation
section: Workflow
---

# Add files, do not edit aggregates

Keep each change in files it owns. The standard checks the inputs on every PR, assembles
the release history during release preparation, and builds the documentation views on demand.
Run `just docs-generate` after changing inputs if you have local copies of the views.
`just docs` validates links and metadata, flags stale local copies, and rejects generated
outputs in Git. A clean checkout validates the same generated content in memory.

## Claims

Claim a ready issue in its thread. Add `docs/claims/42.md` on your branch for issue 42.
Use one file per issue, and leave the file out if you cannot push. If another session
already owns the issue, coordinate in the issue before starting.

```markdown
---
owner: Session A
status: in-progress
branch: feat/42-example
since: 2026-01-15
---

Record blockers or handoff details here and in the issue.
```

Statuses are `claimed`, `in-progress`, `blocked`, and `in-review`. Keep the branch and
owner current during handoff. Remove the file when the claim ends. Use a separate worktree
for each parallel task. `docs/claims.md` is the generated table.

## Release notes

Put one user-visible entry in `changelog.d/42-describe-change.fixed.md`. The middle suffix
selects a section: `breaking`, `added`, `changed`, `deprecated`, `removed`, `fixed`, or
`security`. Use a unique lowercase slug and a Markdown paragraph.

From the protected base, prepare a dedicated release PR with
`just changelog-release VERSION YYYY-MM-DD`. The assembler inserts a dated section and
consumes the pending fragments. Preview with
`uv run --locked repo-standard changelog --release VERSION YYYY-MM-DD`.
Conformance accepts history changes only when the file matches the assembly of the
base's fragments and those fragments are removed. Rebase and regenerate if the base
advances. Tag the release after the release PR merges.

## Documentation

Start each Markdown document under `docs/` with YAML front matter. The same format
applies to `planning/README.md`.

```yaml
---
title: Usage guide
summary: Set up and run the tool
section: Guides
---
```

`title` and `summary` are required. `section` defaults to `Documents`. For numbered
decisions in `docs/adr/`, set `status` as shown in the decision template.
Materialize `llms.txt`, `docs/index.md`, `docs/claims.md`, `docs/adr/README.md`, and
`docs/tools.md` with `just docs-generate`. Publish the generated views with the source
documentation when deploying docs. The release workflow attaches the generated views.

## Tools

A Python or Rust tool belongs in its own public module under a configured tool directory.
Start with the included example and put the short description on the first line of the
module docstring or Rust module documentation. Use a lowercase snake-case module name.
The profile registry discovers public modules automatically. CLI and MCP adapters can
use the same registry. The CLI spelling uses hyphens, and the MCP name uses the configured
namespace prefix plus the module name. The generated reference lists the MCP name when the
MCP capability and prefix are set. Keep private helpers in modules whose names start with
an underscore.

Put each Python tool's tests in `test_tool_<name>.py` beside the registry test. Put
each Rust tool's tests in `tests/<name>.rs` in the crate. The existing generic tests
check discovery and the presence of the individual test files. The skeleton supplies
the registry and handler boundary for the adapters.
