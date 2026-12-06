"""Command line entry point: ``repo-standard``. Machine output is one JSON envelope on stdout."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from repo_standard import __version__
from repo_standard import data as data_mod
from repo_standard.aggregates import render_docs
from repo_standard.changelog import (
    assemble,
    check_changelog,
    read_fragments,
    read_history,
    write_release,
)
from repo_standard.check import CheckOptions, run_check
from repo_standard.config import (
    DEFAULT_REVIEW_POLICY,
    FORGES,
    REVIEW_POLICIES,
    ConfigError,
    load_config,
)
from repo_standard.docs import check_agents, check_links
from repo_standard.drift import write_lock
from repo_standard.findings import Finding
from repo_standard.names import (
    check_registry_consistency,
    load_registry,
    namespaces_markdown,
    overlay_path,
)
from repo_standard.paths import confined_path
from repo_standard.review import (
    run_forgejo_owner_review,
    run_forgejo_review,
    run_github_record,
    run_review,
)
from repo_standard.tasks import dispatch


def _envelope(
    ok: bool, data: dict[str, object] | None, code: str, message: str, start: float
) -> str:
    error = None if ok else {"code": code, "message": message, "retryable": False, "hint": ""}
    meta = {"duration_ms": int((time.monotonic() - start) * 1000), "truncated": False}
    return json.dumps({"ok": ok, "data": data, "error": error, "meta": meta}, sort_keys=True)


def _emit(findings: Sequence[Finding]) -> None:
    for f in findings:
        sys.stderr.write(f"{f.level.upper():8} {f.rule} {f.path}: {f.message}\n")


def _check_arguments(check: argparse.ArgumentParser) -> None:
    check.add_argument("--root", type=Path, default=Path())
    check.add_argument("--repo", help="repository name for the namespace registry")
    check.add_argument("--format", choices=("json", "text"), default="json")
    check.add_argument(
        "--baseline", help="accepted for compatibility; the path comes from .repo-standard.toml"
    )
    check.add_argument("--merge-base", help="git ref used to detect baseline expansion")
    check.add_argument("--registry", type=Path, help="private namespace overlay (TOML)")
    check.add_argument("--expect-standard-sha")
    check.add_argument("--report-dir", type=Path)
    check.add_argument("--github-summary", action="store_true")
    check.add_argument(
        "--no-drift", action="store_true", help="skip the template render (tests only)"
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    parser = argparse.ArgumentParser(prog="repo-standard", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    _check_arguments(sub.add_parser("check", help="read-only conformance check"))
    docs = sub.add_parser("docs", help="docs links, AGENTS.md sections and size")
    docs.add_argument("--root", type=Path, default=Path())
    generate = sub.add_parser("generate-docs", help="materialize generated documentation")
    generate.add_argument("--root", type=Path, default=Path())
    generate.add_argument("--output-dir", type=Path, help="write the views to a separate directory")
    generate.add_argument("--if-enabled", action="store_true", help="skip legacy repositories")
    changelog = sub.add_parser("changelog", help="validate or assemble changelog fragments")
    changelog.add_argument("--root", type=Path, default=Path())
    changelog.add_argument("--base", help="Git ref to compare for pull request protection")
    changelog.add_argument("--release", nargs=2, metavar=("VERSION", "DATE"))
    changelog.add_argument(
        "--write", action="store_true", help="write the release and consume fragments"
    )
    data = sub.add_parser("data", help="data, secrets and local-path policy")
    data.add_argument("--root", type=Path, default=Path())
    data.add_argument("--staged", action="store_true")
    lock = sub.add_parser("lock", help="write .standard/lock.json")
    lock.add_argument("--root", type=Path, default=Path())
    review = sub.add_parser("review", help="review gate for a pull request")
    review.add_argument("--forge", choices=FORGES, default="github")
    review.add_argument("--review-policy", choices=REVIEW_POLICIES, default=DEFAULT_REVIEW_POLICY)
    review.add_argument("--repo", required=True)
    review.add_argument("--pr", type=int, required=True)
    review.add_argument("--head-sha", required=True)
    review.add_argument(
        "--base-sha", help="protected base commit for owner approval; CODEOWNERS is read there"
    )
    review.add_argument(
        "--bootstrap-maintainers",
        default="",
        help="comma-separated logins, used only when the base has no CODEOWNERS",
    )
    ns = sub.add_parser("namespaces", help="print docs/NAMESPACES.md generated from the registry")
    ns.add_argument("--root", type=Path, default=Path())
    ns.add_argument("--registry", type=Path, help="private namespace overlay (TOML)")
    ns.add_argument("--write", type=Path)
    task = sub.add_parser("task", help="named task used by the justfile")
    task.add_argument("name")
    task.add_argument("--root", type=Path, default=Path())
    task.add_argument("extra", nargs="*")
    return parser


def _cmd_check(args: argparse.Namespace) -> int:
    start = time.monotonic()
    options = CheckOptions(
        repo=args.repo,
        expect_sha=args.expect_standard_sha,
        merge_base=args.merge_base,
        with_drift=not args.no_drift,
        registry=args.registry,
    )
    report = run_check(args.root, options)
    body = report.as_dict()
    _emit(report.findings)
    if args.report_dir:
        args.report_dir.mkdir(parents=True, exist_ok=True)
        (args.report_dir / "conformance.json").write_text(
            json.dumps(body, indent=2) + "\n", encoding="utf-8"
        )
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if args.github_summary and summary:
        with open(summary, "a", encoding="utf-8") as handle:  # noqa: PTH123
            handle.write(f"### Conformance\n\n{body['counts']} baselined={report.baselined}\n")
    code = report.exit_code()
    if args.format == "json":
        ok = code == 0
        sys.stdout.write(
            _envelope(
                ok,
                body,
                "E_POLICY" if code == EXIT_POLICY else "E_EXECUTION",
                "conformance findings" if not ok else "",
                start,
            )
            + "\n"
        )
    return code


EXIT_POLICY = 4
EXIT_INCOMPLETE = 5


def _cmd_docs(args: argparse.Namespace) -> int:
    cfg = load_config(args.root)
    found = check_agents(args.root, cfg) + check_links(args.root, cfg)
    _emit(found)
    return EXIT_POLICY if found else 0


def _cmd_data(args: argparse.Namespace) -> int:
    try:
        cfg_opt = load_config(args.root)
    except ConfigError:
        cfg_opt = None
    found = data_mod.check_data(args.root, cfg_opt, staged=args.staged)
    _emit(found)
    return EXIT_POLICY if found else 0


def _cmd_generate_docs(args: argparse.Namespace) -> int:
    cfg = load_config(args.root)
    if not cfg.generated_aggregates:
        if args.if_enabled:
            return 0
        raise ConfigError("enable aggregates.generated before generating documentation")
    try:
        outputs = render_docs(args.root, cfg)
        paths = {
            confined_path(args.output_dir or args.root, name, allow_missing=True): body
            for name, body in outputs.items()
        }
        for path, body in paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8", newline="\n")
    except (OSError, UnicodeError) as exc:
        raise ConfigError(str(exc)) from exc
    return 0


def _cmd_changelog(args: argparse.Namespace) -> int:
    if not args.release:
        if args.write:
            raise ConfigError("--write requires --release VERSION DATE")
        found = check_changelog(args.root, args.base)
        _emit(found)
        return EXIT_POLICY if found else 0
    if args.base:
        raise ConfigError("--base is for pull request validation")
    try:
        fragments = read_fragments(args.root)
        release = assemble(read_history(args.root), fragments, *args.release)
        if args.write:
            write_release(args.root, release, fragments)
        else:
            sys.stdout.write(release)
    except (OSError, UnicodeError) as exc:
        raise ConfigError(str(exc)) from exc
    return 0


def _cmd_lock(args: argparse.Namespace) -> int:
    sys.stdout.write(f"{write_lock(args.root)}\n")
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    if args.review_policy == "model-record":
        fetch_record = run_forgejo_review if args.forge == "forgejo" else run_github_record
        code, message = fetch_record(args.repo, args.pr, args.head_sha)
    else:
        bootstrap = {m.strip().lower() for m in args.bootstrap_maintainers.split(",") if m.strip()}
        if args.forge == "github":
            return run_review(args.repo, args.pr, args.head_sha, args.base_sha, bootstrap)
        code, message = run_forgejo_owner_review(
            args.repo, args.pr, args.head_sha, args.base_sha, bootstrap
        )
    sys.stderr.write(f"{message}\n")
    return code


def _cmd_namespaces(args: argparse.Namespace) -> int:
    cfg = load_config(args.root) if (args.root / ".repo-standard.toml").exists() else None
    registry = load_registry(overlay_path(args.root, cfg, args.registry))
    collisions = check_registry_consistency(registry)
    if collisions:
        _emit(collisions)
        return EXIT_POLICY
    text = namespaces_markdown(registry)
    if args.write:
        args.write.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


def _cmd_task(args: argparse.Namespace) -> int:
    return dispatch(args.name, args.root, args.extra)


COMMANDS = {
    "check": _cmd_check,
    "docs": _cmd_docs,
    "generate-docs": _cmd_generate_docs,
    "changelog": _cmd_changelog,
    "data": _cmd_data,
    "lock": _cmd_lock,
    "review": _cmd_review,
    "namespaces": _cmd_namespaces,
    "task": _cmd_task,
}


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the exit code (0 clean, 4 policy refusal, 5 incomplete, 2 usage)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if (
        args.command == "review"
        and args.review_policy == "owner-approval"
        and args.base_sha is None
    ):
        parser.error("review requires --base-sha for owner-approval")
    start = time.monotonic()
    try:
        return COMMANDS[args.command](args)
    except ConfigError as exc:
        sys.stdout.write(_envelope(False, None, "E_CONFIG", str(exc), start) + "\n")
        return EXIT_INCOMPLETE


def console() -> None:
    """Console-script wrapper."""
    sys.exit(main())
