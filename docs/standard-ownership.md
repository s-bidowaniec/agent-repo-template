# Standard ownership

| Concern | Owner | Source of truth |
| --- | --- | --- |
| Policy, template, checker, toolchain pins, reusable CI | agent-repo-template | this repository |
| Runtime libraries, wire schemas, runtime vectors | a dedicated runtime repository | its own repository |
| Domain formats and their vectors | the repository that owns the format | its own repository |
| Private assets | a private assets repository | its own repository |
| Machine installation, private inventory, update orchestration | a private setup repository | private repository |
| Namespace registry mechanism | agent-repo-template | `standard/namespaces.toml` (generic example) |
| Namespace registry of real repositories | the owner, privately | file passed with `--registry` |

## Version axes

Standard release (`vX.Y.Z` here), runtime release (runtime repository) and wire contracts
(`platform-contract/1`) are versioned independently. A formatting rule never bumps a wire contract.
A patch release cannot add a new blocking rule.

## File modes

`standard/manifest.toml` lists exact, semantic and seed files. Exact files are compared with a fresh
render; semantic files are checked for required settings; seed files belong to the repository.

## Release procedure

1. Update `standard/toolchain.toml` only in its own PR with a smoke test of the pinned set.
2. Open a PR, get an independent review, tag `vX.Y.ZrcN` on the merge commit.
3. Canary repositories adopt the candidate; after qualification tag `vX.Y.Z`.
4. Repositories update with `just standard-update X.Y.Z`; nobody edits exact files by hand.

## Adoption states

`adopted` (conforming), `adopting` (baseline plus expiring exceptions), `legacy` (frozen, named
exceptions), `archived`. Repositories not in the private inventory are reported, not changed.

## Forgejo adoption

Set `forge=forgejo` in Copier for a private Forgejo repository. The public standard still comes
from the pinned GitHub release. The generated workflows use the server and API URLs supplied by
Forgejo Actions. Set `forgejo_url` if a server URL fallback is needed. Set `forgejo_runner` to the
label registered with Forgejo Actions. It defaults to `self-hosted` for all three workflows. The
runner must have `uv` and gitleaks 8.21.2 on its PATH. The quality gate checks the gitleaks version
and runs `uvx --from rust-just==1.43.1 just check`.

When switching an existing Copier repository, update the `forge` field in the repository-owned
`.repo-standard.toml` to match the Copier answer. Apply the Forgejo branch protections after the
workflows reach the base branch. See [Branch protection](branch-protection.md#forgejo-profile).
