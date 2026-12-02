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

## Fixture registry

Use the optional repository-owned `.standard/fixtures.toml` for synthetic fixtures that
deliberately trigger a scanner rule. Register the exact repository-relative path with forward
slashes and list the full STD-030 rule IDs to waive for that file.

```toml
language_paths = ["tests/samples/localized-*.txt"]

[rules_by_path]
"tests/fixtures/sample.csv" = ["STD-030.data-file"]
"tests/fixtures/path-example.txt" = ["STD-030.local-path"]
```

Every other STD-030 rule still applies. The staged scan reads the registry from the Git
index. The legacy top-level `paths` array waives only `STD-030.data-file` for the
listed exact paths. `language_paths` accepts globs and applies only to
`STD-090.language`. Use the registry for deliberate synthetic fixtures and keep real data,
credentials and private values out of the repository. Gitleaks runs independently.

## GitHub adoption

GitHub conformance lives in the exact-managed `.github/workflows/standard.yml`. If an existing
repository owns a file at that path, move any custom jobs to a differently named workflow and
commit the removal of the original file before running Copier. Copier then installs the managed
workflow and keeps its reusable-workflow pin current through subsequent updates.

If a repository keeps its own `.github/workflows/ci.yml` under an `STD-001.drift` exception,
pass `-d repo_owned_ci=true` on adoption or run
`just standard-update VERSION -d repo_owned_ci=true` on the first update with this option.
Copier remembers the answer and preserves the existing file. Keep its reusable-workflow pins
current and remove any duplicate conformance job and corresponding `needs` entry from the
custom CI. The managed `standard.yml` supplies the `standard / conformance` required check.

## Forgejo adoption

Set `forge=forgejo` in Copier for a private Forgejo repository. The public standard still comes
from the pinned GitHub release. The generated workflows use the server and API URLs supplied by
Forgejo Actions. Set `forgejo_url` if a server URL fallback is needed. Set `forgejo_runner` to the
label registered with Forgejo Actions. It defaults to `self-hosted` for all three workflows. The
runner must have `uv` and gitleaks 8.21.2 on its PATH. The quality gate checks the gitleaks version
and runs `uvx --from rust-just==1.43.1 just check`.

When switching an existing Copier repository, run `just standard-update VERSION -d forge=forgejo`
and pass the desired runner label and review policy as additional `-d KEY=VALUE` pairs.

On the first adoption PR, there is no `review / gate (pull_request_target)` status because Forgejo
loads that workflow from the base branch. After the independent review, run the same gate from
a trusted checkout outside the PR worktree. Set `FORGEJO_API_URL` to the server's API URL ending
in `/api/v1` and export a read-only `FORGEJO_TOKEN` with access to the repository. Set
`STANDARD_SOURCE` to the public template's HTTPS Git URL and `STANDARD_SHA` to the trusted
release's full commit SHA. Use the reviewed PR head SHA as `HEAD_SHA`.

```bash
uvx --no-config --from "git+${STANDARD_SOURCE}@${STANDARD_SHA}" \
  repo-standard review --forge forgejo --repo "$REPO" --pr "$PR_NUMBER" --head-sha "$HEAD_SHA"
```

For owner approval, add `--review-policy owner-approval --base-sha "$BASE_SHA"` with the protected
base commit and `--bootstrap-maintainers "$REPO_OWNER"` for a base without CODEOWNERS. Run the
command again if the PR head changes. Record the successful verdict for that head on the PR
before merging, then require the Forgejo contexts once the workflows reach the protected branch.
See [Branch protection](branch-protection.md#forgejo-profile).

## Updating an existing repository

The update command resolves the requested release and synchronizes the Copier answers,
`.repo-standard.toml`, the version in `AGENTS.md`, the source revision in `pyproject.toml` and
`uv.lock`. Run it in a clean worktree and review the resulting diff.

If the repository's existing justfile has the older `standard-update VERSION:` recipe, use the
update command from the trusted target release. Set `STANDARD_SOURCE` and `STANDARD_SHA` as above
and `VERSION` to that release version, without the leading `v`.

```bash
uvx --no-config --from "git+${STANDARD_SOURCE}@${STANDARD_SHA}" \
  repo-standard task standard-update -- "$VERSION" -d forge=forgejo
```

To enable the same answer forwarding in future updates, copy the `standard-update` recipe from
the release's rendered justfile into the repository-owned justfile.
