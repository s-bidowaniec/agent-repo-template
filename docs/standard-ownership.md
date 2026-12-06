# Standard ownership

| Concern | Owner | Source of truth |
| --- | --- | --- |
| Policy, template, checker, toolchain pins, reusable CI | agent-repo-template | this repository |
| Runtime libraries, wire schemas, runtime vectors | a dedicated runtime repository | its own repository |
| Domain formats and their vectors | the repository that owns the format | its own repository |
| Private assets | a private assets repository | its own repository |
| Machine installation, private inventory, update orchestration | a private setup repository | private repository |
| Published namespace allocations | agent-repo-template | `standard/namespaces.toml` |
| Private namespace allocations | repository owner | overlay TOML in a private repository |

## Version axes

Standard release (`vX.Y.Z` here), runtime release (runtime repository) and wire contracts
(`platform-contract/1`) are versioned independently. A formatting rule never bumps a wire contract.
A patch release cannot add a new blocking rule.

## File modes

`standard/manifest.toml` lists exact, semantic and seed files. Exact files are compared with a fresh
render; semantic files are checked for required settings; seed files belong to the repository.

## Release procedure

1. Update `standard/toolchain.toml` only in its own PR with a smoke test of the pinned set.
2. Prepare the release history with `uv run --locked repo-standard changelog --release VERSION YYYY-MM-DD --write`.
   Open a release PR, get an independent review, and tag `vX.Y.ZrcN` on the merge commit.
3. Canary repositories adopt the candidate; after qualification tag `vX.Y.Z`.
4. Repositories update with `just standard-update X.Y.Z`; nobody edits exact files by hand.

## Adoption states

`adopted` (conforming), `adopting` (baseline plus expiring exceptions), `legacy` (frozen, named
exceptions), `archived`. Repositories not in the private inventory are reported, not changed.

## Private namespace overlays

Keep the overlay TOML in a private repository. Use the same allocation format as the bundled
registry. For example, an overlay can contain these entries:

```toml
schema_version = "repo-standard-namespaces/1"

[[repos]]
repo = "sample-tool"
mcp_prefix = "sample_"
env_prefix = "SAMPLE_TOOL_"
status = "active"
```

In the consuming repository's `.repo-standard.toml`, set the top-level
`namespaces = "../private-registry/namespaces.private.toml"`. Relative config paths resolve
from the repository root. Both `repo-standard check` and `repo-standard namespaces` select the
first configured path in this order:

1. `--registry FILE`
2. `REPO_STANDARD_NAMESPACES`
3. `REPO_STANDARD_REGISTRY` (legacy environment variable)
4. `namespaces` in `.repo-standard.toml` under `--root`

Relative CLI and environment paths resolve from the current working directory. Supply the
environment variable at runtime when the overlay location belongs in local configuration.

The checker appends overlay allocations to the public registry and combines their
`generic_env` allowlists. It rejects duplicate repository names and shared environment or
MCP prefixes, including extra prefixes and deprecated aliases. When an overlay is configured,
the repository being checked must appear in the merged registry. Without an overlay, an
unlisted repository uses the prefixes it declares in `.repo-standard.toml`.

Run `repo-standard namespaces --root PROJECT --write FILE` to generate Markdown. The command
rejects collisions before writing. Store Markdown rendered with a private overlay in a private
repository. The template's managed `docs/NAMESPACES.md` is generated with the bundled public
registry alone.

## Repository data check

The default `repo-standard data` command scans the Git index and working-tree files using the
fixture registry from each view. `--staged` checks changed index entries for pre-commit.
The scanner recognizes database sidecars and members of `.gdb` and `.zarr` directories.
The root `uv.lock` and `Cargo.lock` retain their size exemption.

CSV and XLSX are data files at every size. For the other extension, PDF path and
content signature rules, see [ADR 0004](adr/0004-repository-data-detection.md).
Keep real data, credentials and private values outside the repository. Gitleaks runs independently.

### External denylist

Set `REPO_STANDARD_DATA_DENYLIST` in the local hook environment or private runner environment
to the path of a UTF-8 file outside the repository. Relative paths resolve from the
repository root. Each nonblank line is a case-insensitive Python regular expression.
Lines starting with `#` after trimming whitespace are comments. The scanner checks
repository-relative names and individual text lines, with Windows-1252 fallback for text.
Reports redact matching names and omit identifying patterns and line text. An unreadable or
invalid configured list fails the scan. With the variable unset, CI runs the built-in checks.
During migration, point the variable at the external pattern file used by the legacy guard.
Keep that file out of Git.

## Fixture registry

Use the optional repository-owned `.standard/fixtures.toml` for deliberate synthetic fixtures
and reviewed public test assets. A `[[fixtures]]` entry declares an exact repository-relative
`path`, its `sha256`, `max_bytes`, `purpose`, and the specific `rules` to waive.
Use `kind = "synthetic"` with a `generator` description or
`kind = "public-test-asset"` with an HTTPS `source` and a `license`.
The hash and size must match before the scanner applies the waiver. Every other
STD-030 rule still applies. External denylist findings have no fixture waiver.

Convert legacy top-level `paths` entries and any `STD-030.data-file` entries under
`[rules_by_path]` to verified `[[fixtures]]` registrations. Exact-path legacy entries
for `STD-030.local-path` and `STD-030.email` continue to work.
`language_paths` accepts globs and applies only to `STD-090.language`.
Only content-bound entries can waive the size rule. Secret filenames and private asset
paths remain prohibited.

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

## Rust build toolchain and MSRV

The managed `rust-toolchain.toml` and the reusable GitHub Rust workflow use Rust 1.96.0.
Conformance checks the managed toolchain against the pinned template. The reusable audit
runs cargo-deny 0.20.2 with the same version of Rust. Install cargo-deny 0.20.2 for local
`just deny` runs and for self-hosted runners that run that recipe.

Clippy reads the MSRV (minimum supported Rust version) from each crate's
`package.rust-version` in `Cargo.toml`. New crates inherit the workspace default of 1.88.
Existing Cargo manifests are repository-owned. A repository that promises support for an
older compiler should test that compiler separately. Managed CI builds and tests with the
shared build pin.

## Linux ARM64 runners

Register a Forgejo runner label for the architecture and select it with `forgejo_runner`.
Use the Linux ARM64 archives for pinned binaries, including gitleaks. GitHub repositories
that need ARM64 jobs can add a separate repository-owned workflow.

Check dependency wheels for the target Python and architecture. Fiona 1.10.1 has no Linux
aarch64 wheel. A repository that needs that release on Linux ARM64 can pin the upstream
release source and build against system GDAL. Record the source revision, GDAL version
and build prerequisites in the repository's setup documentation and test that build on ARM64.
See the [Fiona 1.10.1 release files](https://pypi.org/project/fiona/1.10.1/#files).

## Forgejo adoption

Set `forge=forgejo` in Copier for a private Forgejo repository. The public standard still comes
from the pinned GitHub release. The generated workflows use the server and API URLs supplied by
Forgejo Actions. Set `forgejo_url` if a server URL fallback is needed. Set `forgejo_runner` to the
label registered with Forgejo Actions. It defaults to `self-hosted` and selects the runner for the
Linux quality job. Set `forgejo_light_runner` to move the light jobs to another label: the
`standard / conformance` job, the `review / gate` job and the `quality / gate` aggregator. It
defaults to empty, which means the light jobs use the current `forgejo_runner` value when the
workflows are rendered. An empty answer is not written to `.copier-answers.yml`, so a later change
of `forgejo_runner` moves the light jobs too. An explicit label is trimmed of surrounding
whitespace, because Forgejo matches labels exactly, then recorded and kept by later updates. A
whitespace-only answer counts as empty. Pass `-d forgejo_light_runner=` to drop an override and inherit `forgejo_runner` again.
Each workflow downloads the uv archive pinned in `standard/toolchain.toml`, verifies its SHA-256,
and prepends it to the job PATH. Runners need Bash, Git, curl, a SHA-256 utility and an archive
extractor (tar on Linux, unzip on Windows). The quality job also checks for gitleaks 8.21.2 and
runs `uvx --no-config --from rust-just==1.43.1 just check` with the declared Python floor.
Repositories with the Windows capability must provide the applicable build dependencies. Set
`forgejo_windows_runner` to the Windows runner label, which defaults to `windows`.
Both jobs must succeed before the required quality status passes.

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

## Required repository checks

Declare recipe names in `.repo-standard.toml` and define them in the repository's `justfile` or
its imported `just.local`.

```toml
[checks]
required = ["local-protocol", "local-resources"]
```

Give each recipe a unique `local-*` name and a command that runs without arguments on every
enabled CI platform. Exit nonzero on failure. If a capability is unavailable, emit a line starting
with `skip:` or exit 77. Either makes a required check fail.

The rendered `just check` validates the recipe graph and invokes the required checks through
`repo-checks`. For an existing repository, copy the `check-graph` and `repo-checks` recipes from
a fresh render and add them to `check`, before and after the ordered standard dependencies,
respectively. Copier preserves the repository-owned justfile during updates.

GitHub calls `repo-standard task repo-checks` in the required OS matrix. An adopted repository with
its own GitHub CI must add that command to each applicable matrix job and make its stable quality
status depend on those jobs. Forgejo validates the graph before calling `just check`.
The aggregate accepts only a successful result from every required job.

## Test tiers

The default test suite and `tests/contract` still run. Add named selectors to
`.repo-standard.toml` when you need extra collection, required execution, or manual dispatch.

```toml
[test_tiers]
roots = ["tests", "stage_contracts"]

[[test_tiers.selections]]
name = "stage-index"
mode = "collect"
selectors = ["stage_contracts"]

[[test_tiers.selections]]
name = "protocol-readback"
mode = "required"
selectors = ["tests/test_protocol.py::test_readback"]
producers = ["example_tool"]

[[test_tiers.selections]]
name = "native-publication"
mode = "stage"
selectors = ["stage_contracts/test_native.py"]
platforms = ["windows"]
group = "native-tests"
environment = { EXAMPLE_OFFLINE = "1" }
```

Selectors can name a directory, a Python test file, or a pytest node within a file. Each selection
runs with the locked runtime and optional dependency group. Required producer modules must import
before pytest starts. Collection with zero tests fails. Required and stage execution also fail if
pytest reports a skipped or expected-failure case. Use named Linux and Windows selections when
platform cases differ. Local macOS runs follow the Linux selections.

`just contract` collects declared cases before running the named required cases.
For an existing justfile, append `uv run --locked repo-standard task test-tiers` to the
`contract` recipe. Use `just collect-contracts` for collection evidence alone and
`just stage-contract NAME` for an explicitly selected stage. GitHub's `ci` workflow
and Forgejo's `quality` workflow accept the same declared stage name in a manual dispatch.
The existing `test-full`, `test-live` and `test-real` tasks remain explicit entry points.

## Installed-artifact checks

`just build` builds an sdist and wheel with the calling Python interpreter and records both
digests in `dist/.repo-standard-build.json`. `just smoke` requires this receipt, verifies the
artifacts and checkout against it, then installs the selected wheel in a separate venv.
An explicit `repo-standard task smoke -- dist/NAME.whl` must match the receipt.
Smoke installs locked registry wheels without source builds. An explicitly commit-pinned
Git runtime dependency can still build from its locked source.

To check installed resources or an installed API, declare a repository-owned Python script
and any fixture inputs it takes as positional arguments.

```toml
[smoke]
script = "tools/check_installed.py"
fixtures = ["tests/fixtures/example.json"]
```

The script runs under `python -I` from outside the checkout after the harness verifies module
ownership and installed distribution metadata. It receives absolute fixture paths.
Use `importlib.resources` for packaged resources. The GitHub release workflow runs smoke
before recording checksums.

## Product contract evidence

Use the assertions in `repo_standard.contract_checks` from repository-owned pytest tests.
`run_cli_case` and `assert_cli_parity` exercise real entry points and check strict UTF-8 JSON,
the repository's envelope and log schemas, and the managed catalog plus local error codes.
Declare an expected retry outcome and a reason when a particular occurrence differs from
the catalog's retry default.

Use an independent filesystem reader for publication evidence and an independent process
probe for worker closure. The helpers check refusal without changes, one successful writer
under contention, the winning artifact's bytes, worker disposition, observed native status,
descendant closure, and absence of publication on worker refusal. Product tests supply
their own native primitives, path scenarios, and memory readings.

```toml
[contract_evidence]
cli = ["cli-wire"]
paths = ["path-refusal"]
publication = ["publish-linux", "publish-windows"]
worker = ["worker-linux", "worker-windows"]
```

Each listed selection must be required and collectively cover every enabled CI OS for its
contract. The runner reports the tested Git head and OS alongside execution.

For existing product schemas or policy documents, set Copier's `repo_owned_files` answer
with the eligible paths you own. Copier preserves their bytes through updates and conformance
validates them as repository-owned documents or Draft 2020-12 schemas. Choices include the CLI
envelope and log schemas, contributing guide, TDD guide, Definition of Ready, and governance guide.
The base error catalog stays managed. Keep domain error-code extensions in
`schemas/error-codes.local.json`. Release updates retain the recorded ownership selection.

### Windows runner qualification

Use a real Windows runner with the supported filesystem and the declared Python floor to
record the required status from the same head. Verify wheel and resource provenance under
`-I`, then run restricted stage dispatch and the named Windows selectors. Native product
qualification includes junction and reparse refusal, sharing conflicts and cleanup,
exclusive directory publication with independent readback, and Job Object cancellation
and timeout with a live descendant and native memory readings. Portable synthetic tests
exercise the assertion logic and argument handling for those cases.

## Documentation navigation

New repositories generate navigation from Markdown front matter and reserve the changelog
for assembled release notes. The template's parallel work guide documents the input formats.
Existing projects can follow the [per-change file migration](../standard/migrations/per-change-files.md)
after `just standard-update VERSION`.

The docs check validates tracked Markdown destinations and anchors. It also checks that
`docs/adr/README.md` lists each numbered decision once under its actual number and that
`llms.txt` has a list link for every Markdown file under `docs/` and the planning index when present.
On GitHub, use `<a id="old-heading"></a>` to preserve incoming links when renaming headings.
The checker also recognizes `id` on spans, divs and HTML headings, and `name` on anchors.
On Forgejo, use `<a id="user-content-old-heading"></a>` and link to `#old-heading`.
Forgejo rewrites the link fragment and preserves the explicit ID as written.
[Forgejo Markdown post-processing](https://codeberg.org/forgejo/forgejo/src/tag/v16.0.5/modules/markup/html.go)

Configure other ADR and navigation paths or opt in to work-plan checks in
`.repo-standard.toml`. An archive index stands for Markdown documents under its own directory.

```toml
[documentation]
adr_index = "docs/adr/README.md"
adr_number_header = "ADR"
archive_indexes = ["docs/archive/README.md"]
llms_indexes = ["src/example_tool/AGENTS.md"]

[documentation.work_plan]
plan = "planning/work.md"
index = "docs/index.md"
plan_headers = ["Task", "Ticket"]
index_headers = ["Key", "Issue"]
evidence_headers = ["State", "Selection"]
paths_header = "Paths"
executed_states = ["executed-local", "executed-ci"]
collected_states = ["collected"]
reference_states = ["planned", "historical", "external"]
```

The first declared header in each table holds the work key. When evidence columns are
configured, use comma-separated selection names from `test_tiers`. Executed states require
required or stage selections and collected states require collection selections.
Use backticks around repository-relative paths in the optional paths column.
Reference states can cite future, historical, or external evidence without claiming current execution.

## Python lint and type-check debt

The standard runs the pinned Ruff and mypy checks with zero allowances by default.
During stage A2, leave `checks.python_ratchet` disabled and the baseline empty until
the lint and type-check settings are ready.

### Stage A3 baseline initialization

1. Start the PR branch from the current protected base. The base must already use the standard,
   have `checks.python_ratchet` disabled or unset, and have no baseline findings or tool metadata.
   Keep the existing Python layout, Ruff settings, and mypy settings in the initialization PR.
2. Set `python_ratchet = true` in `[checks]`. Update the repository-owned `lint` and `typecheck`
   recipes to invoke the rendered `lint-python` and `typecheck-python` tasks. Keep any Rust, shell,
   or repository checks in those recipes.
3. Run `uv run --locked repo-standard task lint-python -- fingerprints` and
   `uv run --locked repo-standard task typecheck-python -- fingerprints`. These commands emit
   one JSON record per diagnostic and exit 4 when they find diagnostics. Put all records into the
   `findings` array in `.standard/baseline.json`, with each fingerprint recorded once.
4. Commit the baseline and run the two tasks without `fingerprints`, with `REPO_STANDARD_BASE`
   set to the fetched protected base ref. CI checks the exact set for each pinned tool on the
   PR head, and the conformance and quality logs identify the initialization. Complete the
   [review gate](branch-protection.md#model-record) for that same head before merging.

Eligibility comes from the protected Git history. Once enabled, the ratchet must stay enabled
and later PRs can remove baseline entries as findings are resolved. It rejects additions against
the merge base and requires clean diagnostics in changed function, class, or module scopes.
Missing tools, unreadable Git state, reduced scope, and malformed diagnostic reports fail the gate.

## Updating an existing repository

The update command resolves the requested release and synchronizes the Copier answers,
`.repo-standard.toml`, the version in `AGENTS.md`, the source revision in `pyproject.toml` and
`uv.lock`. Run it in a clean worktree and review the resulting diff.

The update stops before running Copier if stored capabilities or the stored MCP prefix
differ from `.repo-standard.toml` and the corresponding answer was omitted. It also
refuses overrides that would remove a capability or clear or replace an MCP prefix still
declared in `.repo-standard.toml`.

To deliberately remove a capability or change a prefix, first commit the corresponding
edit to `.repo-standard.toml`, then pass the full new capability list or prefix with
`-d`. Use `-d 'capabilities=[]'` to remove all capabilities and `-d mcp_prefix=` to
clear the prefix. Conformance reports differences between the declared settings and the
recorded answers until the update synchronizes them.

If the repository's existing justfile has the older `standard-update VERSION:` recipe, use the
update command from the trusted target release. Set `STANDARD_SOURCE` and `STANDARD_SHA` as above
and `VERSION` to that release version, without the leading `v`.

```bash
uvx --no-config --from "git+${STANDARD_SOURCE}@${STANDARD_SHA}" \
  repo-standard task standard-update -- "$VERSION" -d forge=forgejo
```

To enable the same answer forwarding in future updates, copy the `standard-update` recipe from
the release's rendered justfile into the repository-owned justfile.

For repositories with a custom smoke workaround, the managed `smoke` recipe now installs
the locked runtime dependencies and the wheel. Copy the rendered `smoke` and `deny` recipes
into an existing justfile to pick up their new behavior.

To migrate a catalog extension previously covered by a drift exception, move the local
entries into `schemas/error-codes.local.json` with `schema_version` and `codes` as shown in the
rendered platform contract. Restore the managed catalog, remove the exception and run
`just conformance`.

## Switching from Python to mixed

1. Commit the existing Python tree and any repository-owned Rust workspace first. With
   `adopt_existing=true`, provide a root `Cargo.toml` and the workspace crates yourself.
   When `adopt_existing=false`, Copier can seed a workspace and crate.
2. From the clean checkout, run `just standard-update VERSION -d profile=mixed`. For a justfile
   with the older recipe, use the trusted release command above with `-d profile=mixed`.
   Both commands run `copier update` and synchronize `profile = "mixed"` in
   `.repo-standard.toml`. After a direct `copier update`, update that field yourself and
   synchronize the release pins and `uv.lock` as described above.
3. Update the profile-dependent recipes in the repository-owned justfile using a fresh
   `mixed` render as a reference. Bring across the Rust steps in `fmt`, `fmt-check`, `lint`,
   `test`, `contract`, `doctest`, `test-full` and `deny`. Retain any project-specific
   commands and verify the workspace members in `Cargo.toml`.
4. Generate or refresh `Cargo.lock` with `cargo generate-lockfile` as needed, then commit it.
   Run `just check` and inspect the CI diff. GitHub's managed CI gains a Rust job. A
   repository-owned GitHub workflow needs its own Rust check. Forgejo's quality job runs
   `just check` and uses the updated recipes.
