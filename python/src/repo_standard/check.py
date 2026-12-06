"""Run all conformance checks and assemble the report."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from repo_standard import (
    changelog,
    dependencies,
    docs,
    drift,
    error_codes,
    exceptions,
    hygiene,
    names,
    ratchet,
    test_tiers,
)
from repo_standard import data as data_mod
from repo_standard.config import ConfigError, RepoConfig, load_answers, load_config
from repo_standard.findings import SEVERITY_ORDER, Finding


@dataclass
class Report:
    """Result of a conformance run."""

    findings: list[Finding] = field(default_factory=list)
    baselined: int = 0
    waived: dict[str, int] = field(default_factory=dict)
    incomplete: str = ""

    @property
    def blocking(self) -> list[Finding]:
        """Findings of severity error or blocker."""
        return [f for f in self.findings if SEVERITY_ORDER[f.level] >= SEVERITY_ORDER["error"]]

    def as_dict(self) -> dict[str, object]:
        """Return the JSON report body (no matched private values)."""
        counts: dict[str, int] = {}
        for f in self.findings:
            counts[f.level] = counts.get(f.level, 0) + 1
        return {
            "findings": [f.as_dict() for f in self.findings],
            "counts": counts,
            "baselined": self.baselined,
            "waived_by_exception": self.waived,
            "incomplete": self.incomplete,
        }

    def exit_code(self) -> int:
        """0 clean, 4 policy refusal, 5 checker could not complete."""
        if self.incomplete:
            return 5
        return 4 if self.blocking else 0


@dataclass(frozen=True)
class CheckOptions:
    """Optional inputs of a conformance run."""

    repo: str | None = None
    expect_sha: str | None = None
    merge_base: str | None = None
    with_drift: bool = True
    registry: Path | None = None
    today: date | None = None


def _check_baseline(
    root: Path, cfg: RepoConfig, merge_base: str | None, found: list[Finding], report: Report
) -> set[str]:
    if merge_base:
        change = ratchet.compare_baseline(root, cfg.baseline_path, merge_base, cfg=cfg)
        for finding in change.findings:
            if finding.rule == "STD-020.baseline-init-invalid":
                report.findings.append(finding)
            else:
                found.append(finding)
        if change.initialization is not None:
            report.findings.append(
                Finding(
                    "STD-020.baseline-init",
                    cfg.baseline_path,
                    "PR performs Python baseline initialization; quality must verify the "
                    "fingerprints and the review gate must pass for the PR head",
                    severity="info",
                )
            )
            return set()
    return ratchet.load_baseline(root, cfg.baseline_path)


def run_check(root: Path, options: CheckOptions | None = None) -> Report:
    """Run every applicable check under ``root``."""
    opts = options or CheckOptions()
    report = Report()
    today = opts.today or date.today()
    try:
        cfg: RepoConfig = load_config(root)
    except ConfigError as exc:
        report.findings.append(Finding("STD-001.config", ".repo-standard.toml", str(exc)))
        report.findings.extend(data_mod.check_data(root, None))
        return report
    answers = load_answers(root)
    found: list[Finding] = []
    found += docs.check_required_files(root, cfg)
    found += docs.check_agents(root, cfg)
    found += docs.check_placeholders(root)
    found += docs.check_links(root, cfg)
    found += changelog.check_configured_changelog(root, cfg.generated_aggregates, opts.merge_base)
    found += test_tiers.check_test_tiers(root, cfg)
    found += error_codes.check_error_catalog(root)
    found += data_mod.check_data(root, cfg)
    found += dependencies.check_workflow_pins(root, opts.expect_sha or answers.get("standard_sha"))
    found += dependencies.check_tool_pins(root)
    found += dependencies.check_uv_sources(root)
    found += dependencies.check_copied_platform(root)
    found += names.check_names(
        root, cfg, opts.repo or answers.get("project_slug") or root.resolve().name, opts.registry
    )
    found += hygiene.check_hygiene(root)
    found += drift.check_version_sync(root, cfg, answers)
    if opts.with_drift:
        found += drift.check_drift(root)
    baseline = _check_baseline(root, cfg, opts.merge_base, found, report)
    usable, exc_findings = exceptions.load_exceptions(root, cfg.exceptions_path, today)
    found += exc_findings
    remaining: list[Finding] = []
    for finding in found:
        waiver = exceptions.is_waived(finding, usable)
        if waiver:
            report.waived[waiver] = report.waived.get(waiver, 0) + 1
        else:
            remaining.append(finding)
    new, report.baselined = ratchet.apply_baseline(remaining, baseline)
    report.findings = sorted(
        [*report.findings, *new], key=lambda f: (-SEVERITY_ORDER[f.level], f.rule, f.path)
    )
    return report
