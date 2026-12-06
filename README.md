# agent-repo-template

The repository standard (**repo-standard/1**) for Python and Rust projects that humans and coding
agents work on together: one Copier template, one conformance checker, reusable CI workflows and a
registry of MCP and environment-variable prefixes.

## Use it

```bash
# New repository (pin a release tag; never "latest")
uvx --from copier==9.14.1 copier copy --vcs-ref v1.0.0rc9 \
    https://github.com/s-bidowaniec/agent-repo-template.git ./my-repo
# Required answers include standard_sha: the full commit SHA of that tag
#   git ls-remote https://github.com/s-bidowaniec/agent-repo-template.git v1.0.0rc9
```

Multiselect answers (`capabilities`) need list syntax: `-d 'capabilities=[mcp, windows]'`.
Adopting an existing repository: add `-d adopt_existing=true` so that no seed package, crate, justfile, README or ADR is created (or recreated by `copier update`).
For a Forgejo repository, also set `-d forge=forgejo` and follow the first-PR review procedure in
[Forgejo adoption](docs/standard-ownership.md#forgejo-adoption).

Always copy from the URL, not from a local path: a local source path would be recorded in
`.copier-answers.yml` and the conformance check rejects machine-local paths.

Update an existing repository in a clean worktree:

```bash
just standard-update 1.0.1
uv run repo-standard check --root .
```

Pass additional Copier answers as `-d KEY=VALUE` pairs. The update records the answers, synchronizes
the repository's standard settings and refreshes `uv.lock`.

```bash
just standard-update 1.0.1 -d forge=forgejo -d forgejo_runner=self-hosted -d review_policy=model-record
uv run repo-standard check --root .
```

Forgejo answers: `forgejo_runner` (Linux quality job), `forgejo_light_runner` (conformance, review
gate and quality gate aggregator; empty means `forgejo_runner`), `forgejo_windows_runner` (Windows
quality job) and `forgejo_url` (optional server URL fallback).

For repositories with an older update recipe, see [Updating an existing repository](docs/standard-ownership.md#updating-an-existing-repository).

## What you get

- Exact files refreshed by `copier update`: editor and Git attributes, pre-commit, CI caller, shared
  docs, schemas, PR and issue forms, `.standard/ruff.toml`, `.standard/toolchain.toml`.
- Semantic files you own but the checker validates: `pyproject.toml`, `Cargo.toml`, `justfile`, `AGENTS.md`.
- Seed files created once: README, CHANGELOG, docs index, ADRs, planning tables, a minimal package.
- CI pinned by full commit SHA, with required statuses documented in [Branch protection](docs/branch-protection.md).

Profiles: `python`, `rust`, `mixed`, `assets`. Capabilities: `mcp`, `native`, `qgis`, `windows`.

## Namespaces

`standard/namespaces.toml` lists public allocations and an example. The checker merges an
optional private overlay with the bundled registry and checks the combined allocations for
collisions. Configure the overlay with `namespaces` in `.repo-standard.toml` or
`REPO_STANDARD_NAMESPACES`. The `namespaces` command uses the same inputs to render Markdown.
See [Private namespace overlays](docs/standard-ownership.md#private-namespace-overlays).

## Checker

`repo-standard check --root .` is read-only and prints one JSON envelope (exit 0 clean, 4 policy
refusal, 5 incomplete). Rule families are listed in [standard/rules.toml](standard/rules.toml).
Legacy debt lives in `.standard/baseline.json` (per finding, never a count); exceptions live in
`.standard/exceptions.toml` and expire. There is no repository-wide warn-only mode.

## Maintaining the standard

See [AGENTS.md](AGENTS.md) and [docs/standard-ownership.md](docs/standard-ownership.md).

## License

Dual-licensed under [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE), at your option.
