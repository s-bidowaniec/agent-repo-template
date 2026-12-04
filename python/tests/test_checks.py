"""S02: bad fixtures fail with stable rule IDs, clean fixtures pass; no output leaks values."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import git
from repo_standard import error_codes, names, review
from repo_standard.check import CheckOptions, run_check
from repo_standard.cli import main
from repo_standard.config import RepoConfig
from repo_standard.data import MAX_BYTES, check_data
from repo_standard.dependencies import check_uv_sources, check_workflow_pins
from repo_standard.docs import check_placeholders
from repo_standard.docs_check import check_tree
from repo_standard.drift import check_version_sync
from repo_standard.exceptions import is_waived, load_exceptions
from repo_standard.findings import Finding
from repo_standard.hygiene import check_hygiene
from repo_standard.ratchet import apply_baseline, check_expansion
from repo_standard.repo_files import list_files, read_text
from repo_standard.tasks import parse_ls_remote, sync_semantic_pins

CFG_V1 = RepoConfig(
    "1.0.0rc1", "python", (), "3.12", "python/src", "public", "MIT", "DEMO", "", 120, "b", "e"
)
CFG = RepoConfig(
    "1.0.0rc1",
    "python",
    (),
    "3.12",
    "python/src",
    "public",
    "MIT",
    "DEMO",
    "",
    120,
    "b.json",
    "e.toml",
)


def _w(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_data_policy_flags_secret_data_and_paths_without_leaking(tmp_path: Path) -> None:
    secret_marker = "/home/" + "someone/private"
    _w(tmp_path, ".env", "TOKEN=x")
    _w(tmp_path, "mesh.2dm", "x")
    address = "a" + "@corp.invalid"
    _w(tmp_path, "notes.md", f"see {secret_marker}/file and {address}")
    _w(tmp_path, "ok.md", "bot 1+x@users.noreply.github.com")
    found = check_data(tmp_path, CFG)
    rules = {f.rule for f in found}
    assert {
        "STD-030.secret-file",
        "STD-030.data-file",
        "STD-030.local-path",
        "STD-030.email",
    } <= rules
    assert secret_marker not in json.dumps([f.as_dict() for f in found])
    assert all(f.level == "blocker" for f in found)


def test_blocker_family_cannot_be_baselined_or_waived(tmp_path: Path) -> None:
    f = Finding("STD-030.local-path", "a.md", "x", detail="path")
    new, suppressed = apply_baseline([f], {f.fingerprint})
    assert new == [f]
    assert suppressed == 0
    assert is_waived(f, []) is None


def test_baseline_hides_old_but_not_new_findings() -> None:
    old = Finding("STD-090.language", "a.md", "m")
    new = Finding("STD-090.language", "b.md", "m")
    remaining, count = apply_baseline([old, new], {old.fingerprint})
    assert remaining == [new]
    assert count == 1


def test_baseline_expansion_is_detected(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    _w(tmp_path, ".copier-answers.yml", "{}\n")
    _w(tmp_path, "b.json", json.dumps({"findings": [{"fingerprint": "aa"}]}))
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "one")
    base = git(tmp_path, "rev-parse", "HEAD").strip()
    _w(
        tmp_path, "b.json", json.dumps({"findings": [{"fingerprint": "bb"}]})
    )  # swap: delete one, add another
    assert [f.rule for f in check_expansion(tmp_path, "b.json", base)] == [
        "STD-020.baseline-expanded"
    ]


def test_baseline_can_be_established_only_on_first_adoption(tmp_path: Path) -> None:
    rel = ".standard/baseline.json"
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "commit", "--allow-empty", "-qm", "before adoption")
    first_base = git(tmp_path, "rev-parse", "HEAD").strip()
    _w(tmp_path, ".copier-answers.yml", "{}\n")
    git(tmp_path, "add", ".copier-answers.yml")
    git(tmp_path, "commit", "-qm", "adopt without baseline")
    _w(tmp_path, rel, json.dumps({"findings": [{"fingerprint": "new"}]}))
    assert check_expansion(tmp_path, rel, first_base) == []
    assert [f.rule for f in check_expansion(tmp_path, rel, "HEAD")] == ["STD-020.baseline-expanded"]
    assert [f.rule for f in check_expansion(tmp_path, rel, "missing-ref")] == [
        "STD-020.baseline-lookup"
    ]


def test_check_json_emits_integer_milliseconds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    times = iter((1.0, 1.0, 1.0125))
    monkeypatch.setattr("repo_standard.cli.time", SimpleNamespace(monotonic=lambda: next(times)))
    assert main(["check", "--root", str(tmp_path), "--no-drift"]) == 4
    duration = json.loads(capsys.readouterr().out)["meta"]["duration_ms"]
    assert type(duration) is int
    assert duration == 12


def test_exceptions_expire_and_reject_blanket_paths(tmp_path: Path) -> None:
    body = (
        'exceptions = [{id="E1", rules=["STD-090"], paths=["old/*"], rationale="r", adr="a", issue="i", owner="o",'
        ' approval="p", start="2026-01-01", expiry="2026-02-01", compensating_check="c", removal_criteria="r"},\n'
        '{id="E2", rules=["STD-090"], paths=["**"], rationale="r", adr="a", issue="i", owner="o", approval="p",'
        ' start="2026-12-01", expiry="2027-01-01", compensating_check="c", removal_criteria="r"},\n'
        '{id="E3", rules=["STD-090"], paths=["x/*"], rationale="r", adr="a", issue="i", owner="o", approval="p",'
        ' start="2026-12-01", expiry="2027-01-15", compensating_check="c", removal_criteria="r"}]\n'
    )
    _w(tmp_path, "e.toml", body)
    usable, problems = load_exceptions(tmp_path, "e.toml", date(2026, 12, 2))
    assert {p.rule for p in problems} == {"STD-080.expired", "STD-080.too-broad"}
    assert [e.id for e in usable] == ["E3"]
    assert is_waived(Finding("STD-090.language", "x/a.md", "m"), usable) == "E3"


def test_workflow_pins_and_standard_pin(tmp_path: Path) -> None:
    sha = "a" * 40
    _w(
        tmp_path,
        ".github/workflows/ci.yml",
        f"jobs:\n  a:\n    uses: actions/checkout@v4\n  b:\n    uses: o/agent-repo-template/.github/workflows/x.yml@{'b' * 40}\n  c:\n    uses: ./local.yml\n",
    )
    rules = [f.rule for f in check_workflow_pins(tmp_path, sha)]
    assert rules == ["STD-001.floating-ref", "STD-001.standard-pin"]


def test_uv_sources_reject_paths_and_branches(tmp_path: Path) -> None:
    _w(
        tmp_path,
        "pyproject.toml",
        '[tool.uv.sources]\na = {path = "../a", editable = true}\nb = {git = "https://example.org/b.git"}\nc = {git = "https://example.org/c.git", rev = "abc"}\n',
    )
    assert [f.rule for f in check_uv_sources(tmp_path)] == [
        "STD-040.path-source",
        "STD-040.branch-pin",
    ]


def test_docs_checker_requires_tracked_targets_and_anchors(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    _w(
        tmp_path,
        "a.md",
        "# A\n[ok](b.md#top) [bad](c.md) [anchor](b.md#nope) [local](untracked.md)\n",
    )
    _w(tmp_path, "b.md", "# Top\n")
    _w(tmp_path, "untracked.md", "# U\n")
    git(tmp_path, "add", "a.md", "b.md")
    problems = check_tree(tmp_path)
    assert len(problems) == 3
    assert any("untracked" in p for p in problems)


def test_conformance_treats_unstaged_markdown_deletions_as_absent(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    _w(
        tmp_path,
        ".repo-standard.toml",
        'schema_version = "repo-standard-config/1"\nprofile = "python"\n',
    )
    _w(tmp_path, "README.md", "# Demo\n[Guide](guide.md)\n")
    _w(tmp_path, "guide.md", "# Guide\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "docs")
    (tmp_path / "guide.md").unlink()
    report = run_check(tmp_path, CheckOptions(with_drift=False))
    docs_findings = [f for f in report.findings if f.rule == "STD-010.docs-link"]
    assert [(f.path, f.message) for f in docs_findings] == [
        ("README.md", "README.md:2: broken link -> 'guide.md' (missing)")
    ]


def test_registry_has_no_prefix_collisions_and_docs_are_generated() -> None:
    registry = names.load_registry()
    assert {entry["repo"] for entry in registry["repos"]} == {
        "example-service",
        "octomesh-cli",
        "spatial-cad-mcp",
    }
    assert names.check_registry_consistency(registry) == []
    generated = names.namespaces_markdown(registry)
    committed = (Path(__file__).resolve().parents[2] / "template/docs/NAMESPACES.md").read_text()
    assert generated == committed


@pytest.mark.parametrize(
    ("repo", "mcp", "env", "extra", "aliases"),
    [
        ("spatial-cad-mcp", "cadmesh_", "MCP_CAD_", ["dxf_", "gis_", "ifc_", "hdm_"], []),
        ("octomesh-cli", "mesh_", "OCTOMESH_", ["octo_"], []),
    ],
)
def test_published_namespace_allocations(
    repo: str, mcp: str, env: str, extra: list[str], aliases: list[str]
) -> None:
    entry = names.find_entry(names.load_registry(), repo)
    assert entry is not None
    assert entry["mcp_prefix"] == mcp
    assert entry["env_prefix"] == env
    assert entry.get("mcp_extra_prefixes", []) == extra
    assert entry.get("mcp_deprecated_aliases", []) == aliases


def test_planned_namespace_allows_empty_mcp_config(tmp_path: Path) -> None:
    _w(
        tmp_path,
        "overlay.toml",
        '[[repos]]\nrepo = "demo"\nmcp_prefix = "demo_"\nenv_prefix = "DEMO_"\nstatus = "planned"\n',
    )
    cfg = RepoConfig(
        "1", "python", (), "3.12", "python/src", "private", "MIT", "DEMO", "", 120, "b", "e"
    )
    assert names.check_names(tmp_path, cfg, "demo", tmp_path / "overlay.toml") == []


@pytest.mark.parametrize(
    ("repo", "allocation", "detail"),
    [
        ("demo", 'mcp_prefix = "cadmesh_"', "cadmesh_"),
        ("demo", 'mcp_extra_prefixes = ["dxf_"]', "dxf_"),
        ("demo", 'mcp_prefix = "legacy_"', "legacy_"),
        ("demo", 'mcp_deprecated_aliases = ["mesh_"]', "mesh_"),
        ("demo", 'env_prefix = "OCTOMESH"', "OCTOMESH"),
        ("OCTOMESH-CLI", 'mcp_prefix = "demo_"', "octomesh-cli"),
    ],
)
def test_overlay_collisions_block_check_and_render(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], repo: str, allocation: str, detail: str
) -> None:
    _w(
        tmp_path,
        ".repo-standard.toml",
        'schema_version = "repo-standard-config/1"\nprofile = "python"\n'
        'namespaces = "overlay.toml"\n',
    )
    _w(tmp_path, "overlay.toml", f'[[repos]]\nrepo = "{repo}"\n{allocation}\n')
    report = run_check(tmp_path, CheckOptions(repo="example-service", with_drift=False))
    assert [f.detail for f in report.blocking if f.rule == "STD-050.registry-collision"] == [detail]
    assert main(["namespaces", "--root", str(tmp_path)]) == 4
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "STD-050.registry-collision" in captured.err


@pytest.mark.parametrize("source", ["config", "environment", "legacy", "flag"])
def test_cli_uses_merged_namespace_overlay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], source: str
) -> None:
    root = tmp_path / "project"
    overlay = tmp_path / "inventory" / "allocations.toml"
    _w(
        tmp_path,
        "inventory/allocations.toml",
        'schema_version = "repo-standard-namespaces/1"\ngeneric_env = ["DEMO_SHARED", "HOME"]\n'
        '[[repos]]\nrepo = "demo"\nmcp_prefix = "demo_"\nenv_prefix = "DEMO_"\nstatus = "active"\n',
    )
    config_path = "../inventory/allocations.toml" if source == "config" else "missing.toml"
    _w(
        root,
        ".repo-standard.toml",
        'schema_version = "repo-standard-config/1"\nprofile = "python"\n'
        f'namespaces = "{config_path}"\nenv_prefix = "DEMO"\nmcp_prefix = "demo_"\n',
    )
    args = ["--root", str(root)]
    if source == "flag":
        monkeypatch.setenv(names.ENV_NAMESPACES, "missing.toml")
        args += ["--registry", str(overlay)]
    elif source == "environment":
        monkeypatch.setenv(names.LEGACY_ENV_REGISTRY, "missing.toml")
        monkeypatch.setenv(names.ENV_NAMESPACES, str(overlay))
    elif source == "legacy":
        monkeypatch.setenv(names.LEGACY_ENV_REGISTRY, str(overlay))

    assert main(["check", "--repo", "demo", "--no-drift", *args]) == 4  # Minimal project.
    assert "STD-050" not in capsys.readouterr().err
    output = overlay.parent / "NAMESPACES.md"
    assert main(["namespaces", "--write", str(output), *args]) == 0
    rendered = output.read_text()
    assert "| demo |" in rendered
    assert "| octomesh-cli |" in rendered
    assert "`DEMO_SHARED`" in rendered
    assert rendered.count("`HOME`") == 1


def test_invalid_overlay_fails_closed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _w(tmp_path, "overlay.toml", '[[repos]]\nrepo = "demo"\nmcp_extra_prefixes = "wrong"\n')
    args = ["--root", str(tmp_path), "--registry", str(tmp_path / "overlay.toml")]
    assert main(["namespaces", *args]) == 5
    result = json.loads(capsys.readouterr().out)
    assert result["error"]["code"] == "E_CONFIG"
    assert "valid [[repos]]" in result["error"]["message"]


def test_name_scan_uses_a_supplied_registry(tmp_path: Path) -> None:
    _w(
        tmp_path,
        "python/src/x/server.py",
        'import os\nos.environ.get("OTHER_THING")\nos.environ["DEMO_OK"]\n'
        '@mcp.tool(name="old_demo_summary")\n'
        '@mcp.tool(name="zzz_other")\ndef f(): ...\n',
    )
    registry = tmp_path / "private.toml"
    registry.write_text(
        'generic_env = ["HOME"]\n[[repos]]\nrepo = "svc"\nmcp_prefix = "demo_"\nmcp_deprecated_aliases = ["old_demo_"]\nenv_prefix = "DEMO_"\nstatus = "active"\n',
        encoding="utf-8",
    )
    cfg = RepoConfig(
        "1",
        "python",
        (),
        "3.12",
        "python/src",
        "public",
        "GPL",
        "DEMO_",
        "demo_",
        120,
        "b",
        "e",
    )
    rules = {(f.rule, f.detail) for f in names.check_names(tmp_path, cfg, "svc", registry)}
    assert ("STD-050.env-name", "OTHER_THING") in rules
    assert ("STD-050.mcp-name", "zzz_other") in rules
    assert not any(d in ("DEMO_OK", "old_demo_summary") for _, d in rules)
    unknown = names.check_names(tmp_path, cfg, "not-listed", registry)
    assert [f.rule for f in unknown] == ["STD-050.unregistered"]


def test_without_a_registry_the_declared_prefixes_apply(tmp_path: Path) -> None:
    _w(
        tmp_path,
        "python/src/x/server.py",
        'import os\nos.environ.get("OTHER_THING")\nos.environ["DEMO_OK"]\n'
        '@mcp.tool(name="demo_a")\n'
        '@mcp.tool(name="zzz_b")\ndef f(): ...\n',
    )
    cfg = RepoConfig(
        "1", "python", (), "3.12", "python/src", "private", "MIT", "DEMO", "demo_", 120, "b", "e"
    )
    rules = {(f.rule, f.detail) for f in names.check_names(tmp_path, cfg, "anything")}
    assert rules == {("STD-050.env-name", "OTHER_THING"), ("STD-050.mcp-name", "zzz_b")}


def test_public_tree_names_no_private_repository() -> None:
    root = Path(__file__).resolve().parents[2]
    parts = [
        "mesh" + "forge",
        "qgis" + "[-_]maps",
        "hydro" + "[-_](core|profiles|reports)",
        "house" + "-patterns",
        "droid" + "ops",
        "agent" + "-platform",
        "agent" + "-setup",
        "/run/" + "media",
        "/home/" + "stanislaw",
        "Na" + "boo",
        "Tatoo" + "ine",
        "q_" + "main",
    ]
    banned = re.compile("|".join(parts), re.I)
    for path in list_files(root):
        assert not banned.search(path), "Found a private value in a public path"
        assert not banned.search(read_text(root, path)), path


def test_local_error_codes_merge_without_managed_changes(tmp_path: Path) -> None:
    entry = {"exit": 2, "retryable": False, "meaning": "Inputs use different stationings."}
    base = error_codes.load_error_catalog(tmp_path)
    local = {"schema_version": "error-codes/1", "codes": {"E_STATIONING_MIX": entry}}
    _w(tmp_path, error_codes.LOCAL, json.dumps(local))
    merged = error_codes.load_error_catalog(tmp_path)
    assert merged["exit_codes"] == base["exit_codes"]
    assert merged["codes"] == {**base["codes"], "E_STATIONING_MIX": entry}


@pytest.mark.parametrize(
    ("codes", "message"),
    [
        ('"E_CONFIG": {}', "collides"),
        ('"outside": {}', "must match"),
        ('"E_DEMO": {"exit": true, "retryable": false, "meaning": "Sample."}', "needs exit"),
        ('"E_DEMO": {"exit": 0, "retryable": false, "meaning": "Sample."}', "needs exit"),
        ('"E_DEMO": {"exit": 2, "retryable": "no", "meaning": "Sample."}', "needs exit"),
        ('"E_DEMO": {}, "E_DEMO": {}', "duplicate JSON key"),
    ],
)
def test_conformance_rejects_invalid_local_error_codes(
    tmp_path: Path, codes: str, message: str
) -> None:
    _w(
        tmp_path,
        ".repo-standard.toml",
        'schema_version = "repo-standard-config/1"\nprofile = "python"\n',
    )
    _w(tmp_path, error_codes.LOCAL, f'{{"schema_version": "error-codes/1", "codes": {{{codes}}}}}')
    report = run_check(tmp_path, CheckOptions(with_drift=False))
    findings = [f for f in report.blocking if f.rule == "STD-010.error-catalog"]
    assert len(findings) == 1
    assert findings[0].path == error_codes.LOCAL
    assert message in findings[0].message


def test_review_gate_binds_to_the_head_sha() -> None:
    head = "c" * 40
    owners = {"maint"}
    approved = [{"state": "APPROVED", "user": {"login": "Maint"}, "commit_id": head}]
    assert review.evaluate(approved, [], owners, head)[0]
    assert not review.evaluate(approved, [], owners, "d" * 40)[0]
    author_checkbox = [{"user": {"login": "author"}, "body": f"review-attested: {head}"}]
    assert not review.evaluate([], author_checkbox, owners, head)[0]
    attested = [{"user": {"login": "maint"}, "body": f"review-attested: {head}"}]
    assert review.evaluate([], attested, owners, head)[0]


def test_local_template_source_in_answers_is_flagged(tmp_path: Path) -> None:
    mount = "/run/" + "media"
    _w(tmp_path, ".copier-answers.yml", f"_src_path: {mount}/x/agent-repo-template\n")
    assert "STD-030.local-path" in {f.rule for f in check_data(tmp_path, CFG)}


def test_ls_remote_prefers_the_peeled_commit() -> None:
    out = "aaa\trefs/tags/v1.0.0rc3\nbbb\trefs/tags/v1.0.0rc3^{}\nccc\trefs/tags/v1.0.0rc30\n"
    assert parse_ls_remote(out, "1.0.0rc3") == "bbb"
    assert parse_ls_remote(out, "9.9.9") is None


def test_semantic_pins_follow_the_update(tmp_path: Path) -> None:
    old, new = "a" * 40, "b" * 40
    _w(
        tmp_path,
        ".repo-standard.toml",
        "schema_version = 'repo-standard-config/1'\nprofile = 'python'\n"
        "standard_version = '1.0.0rc1' # release\n[checks]\n",
    )
    _w(tmp_path, "AGENTS.md", "Standard: **repo-standard/1.0.0rc1**. Uses repo-standard/1.\n")
    _w(
        tmp_path,
        "pyproject.toml",
        f"[tool.uv.sources]\nrepo-standard = {{rev='{old}', git='https://example.org/tpl.git'}}\n",
    )
    answers = {"standard_version": "1.0.0rc2", "standard_sha": new}
    assert {f.rule for f in check_version_sync(tmp_path, CFG_V1, answers)} == {
        "STD-001.version-mismatch",
        "STD-001.agents-version-mismatch",
        "STD-001.pin-mismatch",
    }
    assert sorted(sync_semantic_pins(tmp_path, "1.0.0rc2", new)) == [
        ".repo-standard.toml",
        "AGENTS.md",
        "pyproject.toml",
    ]
    synced = RepoConfig(
        "1.0.0rc2", "python", (), "3.12", "python/src", "public", "MIT", "DEMO", "", 120, "b", "e"
    )
    assert check_version_sync(tmp_path, synced, answers) == []
    assert "Uses repo-standard/1." in (tmp_path / "AGENTS.md").read_text()
    assert "# release\n" in (tmp_path / ".repo-standard.toml").read_text()


def test_env_example_is_not_a_secret_file(tmp_path: Path) -> None:
    _w(tmp_path, ".env.example", "KEY=\n")
    _w(tmp_path, "sub/.env.production", "KEY=x\n")
    rules = {(f.rule, f.path) for f in check_data(tmp_path, CFG)}
    assert ("STD-030.secret-file", "sub/.env.production") in rules
    assert ("STD-030.secret-file", ".env.example") not in rules


def test_agent_noreply_trailers_are_allowed_but_other_addresses_are_not(tmp_path: Path) -> None:
    _w(tmp_path, "a.md", "Co-Authored-By: Agent <noreply@vendor.example.com>\n")
    assert check_data(tmp_path, CFG) == []
    _w(tmp_path, "b.md", "contact person" + "@corp.invalid\n")
    assert [f.rule for f in check_data(tmp_path, CFG)] == ["STD-030.email"]


@pytest.mark.parametrize(
    "remote",
    [
        "ssh://git@forge.invalid/owner/repo.git",
        "git@forge.invalid:owner/repo.git",
        "git+ssh://git@forge.invalid:2222/owner/repo.git",
        "https://git@forge.invalid",
    ],
)
def test_git_transport_user_does_not_match_email(tmp_path: Path, remote: str) -> None:
    _w(tmp_path, "notes.md", remote)
    assert check_data(tmp_path, CFG) == []
    _w(tmp_path, "notes.md", f"{remote}\nContact git" + "@forge.invalid: help\n")
    assert [f.rule for f in check_data(tmp_path, CFG)] == ["STD-030.email"]


def test_plain_closing_delimiter_is_not_a_placeholder(tmp_path: Path) -> None:
    _w(tmp_path, "snippet.yml", 'value: "literal }@"\n')
    assert check_placeholders(tmp_path) == []
    for token in ("@{ project_slug }@", "@% if profile %@", "<PROJECT>", "TODO(owner)"):
        _w(tmp_path, "snippet.yml", f'value: "{token}"\n')
        assert [f.rule for f in check_placeholders(tmp_path)] == ["STD-010.placeholder"]


def test_fixture_waivers_are_exact_paths_and_rule_ids(tmp_path: Path) -> None:
    sample = "tests/fixtures/sample.txt"
    sibling = "tests/fixtures/other.txt"
    address = "person" + "@corp.invalid"
    contents = "/home/" + f"someone/sample and {address}"
    _w(tmp_path, sample, contents)
    _w(tmp_path, sibling, contents)
    _w(tmp_path, "large.csv", address + "\n" + "x" * MAX_BYTES)
    _w(tmp_path, "private/sample.txt", "synthetic")
    registry = (
        'paths = ["large.csv", "private/sample.txt"]\n[rules_by_path]\n'
        f'"{sample}" = ["STD-030.local-path"]\n'
        '"tests/fixtures/*.txt" = ["STD-030.email"]\n'
    )
    _w(tmp_path, ".standard/fixtures.toml", registry)
    assert {(f.path, f.rule) for f in check_data(tmp_path, CFG)} == {
        (sample, "STD-030.email"),
        (sibling, "STD-030.local-path"),
        (sibling, "STD-030.email"),
        ("large.csv", "STD-030.data-file"),
        ("large.csv", "STD-030.large-file"),
        ("large.csv", "STD-030.email"),
        ("private/sample.txt", "STD-030.private-asset"),
    }
    _w(
        tmp_path,
        ".standard/fixtures.toml",
        registry.replace('["STD-030.local-path"]', '["STD-030.local-path", "STD-030.email"]'),
    )
    assert all(f.path != sample for f in check_data(tmp_path, CFG))


def test_staged_fixtures_use_the_index_registry(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    sample = "id\n1\n"
    _w(tmp_path, "sample.csv", sample)
    git(tmp_path, "add", "sample.csv")
    _w(
        tmp_path,
        ".standard/fixtures.toml",
        '[[fixtures]]\npath = "sample.csv"\nkind = "synthetic"\n'
        'generator = "Inline test bytes"\npurpose = "Exercise index registry selection"\n'
        f'sha256 = "{hashlib.sha256(sample.encode()).hexdigest()}"\nmax_bytes = {len(sample)}\n'
        'rules = ["STD-030.data-file"]\n',
    )
    assert [f.rule for f in check_data(tmp_path, CFG)] == ["STD-030.data-file"]
    assert [f.rule for f in check_data(tmp_path, CFG, staged=True)] == ["STD-030.data-file"]
    git(tmp_path, "add", ".standard/fixtures.toml")
    (tmp_path / ".standard/fixtures.toml").unlink()
    assert check_data(tmp_path, CFG, staged=True) == []


def test_registered_language_fixture_is_exempt(tmp_path: Path) -> None:
    _w(tmp_path, "src/unicode.py", "TEXT = 'zażółć gęślą jaźń'\n")
    assert [f.rule for f in check_hygiene(tmp_path)] == ["STD-090.language"]
    _w(tmp_path, ".standard/fixtures.toml", 'language_paths = ["src/unicode.py"]\n')
    assert check_hygiene(tmp_path) == []
