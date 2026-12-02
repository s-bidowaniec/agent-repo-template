# Standard ownership

| Concern | Owner | Source of truth |
| --- | --- | --- |
| Policy, template, checker, toolchain pins, reusable CI | agent-repo-template | this repository |
| Runtime libraries, wire schemas, runtime vectors | agent-platform | its own repository |
| Hydraulic formats and vectors | hydro-core | its own repository |
| Private style packs | house-patterns | its own repository |
| Machine installation, private inventory, update orchestration | agent-setup (private) | private repository |
| Namespace registry (until agent-platform ships one) | agent-repo-template | `standard/namespaces.toml` |

## Version axes

Standard release (`vX.Y.Z` here), runtime release (agent-platform) and wire contracts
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
