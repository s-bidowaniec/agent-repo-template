# AGENTS.md

Entry point for agents and humans working on the standard itself (agent-repo-template).

## Purpose

This repository defines **repo-standard/1**: a Copier template, a conformance checker
(`repo-standard`), reusable GitHub workflows and the namespace registry. It must never contain
private inventory, project data, machine paths or credentials: it is public.

## Read first

1. [docs/standard-ownership.md](docs/standard-ownership.md): what lives where and who owns it.
2. [docs/adr/README.md](docs/adr/README.md): decisions behind the distribution model.
3. [docs/branch-protection.md](docs/branch-protection.md): required status checks.
4. [standard/rules.toml](standard/rules.toml) and [standard/manifest.toml](standard/manifest.toml).

## Commands

| Task | Command |
| --- | --- |
| Set up | `uv sync` |
| Lint, types, tests | `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest` |
| Regenerate the registry doc | `uv run repo-standard namespaces --write template/docs/NAMESPACES.md` |
| Render a profile by hand | `uvx --from copier==9.14.1 copier copy --vcs-ref HEAD . /tmp/x` |

## Rules

1. Work on a branch `<type>/<issue>-<slug>`; open a PR; never push to `main`; never merge your own PR.
2. A change to `template/` that affects generated files needs a test in `python/tests/` and a fragment in `changelog.d/`. Prepare the release history with `repo-standard changelog --release VERSION DATE --write`.
3. Exact files are refreshed by `copier update`; keep seed files minimal because repositories own them.
4. Releases are immutable tags `vX.Y.Z` (candidates `vX.Y.ZrcN`); never move a tag. Pin third-party actions by full SHA.
5. Update tool pins only in `standard/toolchain.toml`, with a smoke test of the whole set.
6. English only. No placeholders such as fabricated checksums or SHAs.

## Data

No real data, secrets, machine paths or e-mail addresses (except `users.noreply.github.com`). The
public-repository scan (gitleaks plus `repo-standard data`) must report 0 findings before any push.

## Layout

| Path | What |
| --- | --- |
| `copier.yml`, `template/` | The Copier template (delimiters `@{ }@`, `@% %@`) |
| `standard/` | Manifest, rules, toolchain pins, namespace registry, migrations |
| `python/src/repo_standard/` | Conformance checker and task dispatcher |
| `.github/workflows/reusable-*.yml` | Reusable workflows called by generated repositories |
| `docs/` | ADRs, ownership, branch protection |
| `examples/` | Reference CLIs, not rendered into projects |

## Before you open a PR

- Lint, types and tests pass (see Commands). Paste the summary into the PR.
- State the contract impact and list which profiles you rendered.

## Handoff

Push the branch, record the PR number and the next step in the issue. Leave no unpushed worktree.
