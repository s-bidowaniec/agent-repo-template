# Adopt per-change files after a standard update

Run `just standard-update VERSION` in a clean worktree. Copier preserves legacy indexes,
the claims table, release history, local recipes, and source code. Review and commit the
update as usual. Activate generated views in a focused migration commit.

1. Move each still-active claim from the old table to `docs/claims/<issue>.md`.
   Save any claims policy or handoff instructions in a standalone document.
2. Move entries from the `Unreleased` section of `CHANGELOG.md` into individual
   `changelog.d/<slug>.<category>.md` files. Keep the empty `## [Unreleased]` heading
   and preserve published release sections.
3. Preserve custom navigation, process notes, and archived indexes as separately named
   source documents. Add front matter to Markdown under `docs/` and to
   `planning/README.md`, if present. For ADRs, move the status into front matter.
   The managed parallel work guide includes the input formats. Move any work-plan
   settings that point into a generated index to their new source document.
4. Remove `llms.txt`, `docs/index.md`, `docs/claims.md`, and `docs/adr/README.md`
   from Git after migrating their content. Bring the generated-path ignore rules from
   a fresh render into the existing `.gitignore`. Include `docs/tools.md` in those rules.
5. Update the repository-owned `AGENTS.md` with the rendered
   **Add files, do not edit aggregates** section. Copy the `docs-generate` and
   `changelog-release` recipes from a fresh render for your profile. If using the
   older `standard-update` recipe, copy its current version when answer forwarding is needed.
6. Move tooling to one public module and one test file per tool. Use the registry and
   generic test from a fresh render as a reference and keep your existing CLI/MCP
   entry points. Add a table to `.repo-standard.toml` after the top-level settings.
   List your actual tool module directories in `tool_roots`. An empty list is valid
   for a repository without tools.

   ```toml
   [aggregates]
   generated = true
   tool_roots = ["src/package/tools", "crates/tool/src/tools"]
   ```

7. Stage the new sources and removals, run `just docs-generate`, `just docs` and
   `just check`. Verify that the generated views contain your claims, docs, and tools
   and remain out of `git status --short`. Merge the migration through conformance.

The migration adds inputs and removes legacy aggregates. The first activation can reshape
`Unreleased`. Subsequent PRs can change `CHANGELOG.md` only through release assembly.
Before merging the migration, revert its commit to restore the previous policy and layout.
