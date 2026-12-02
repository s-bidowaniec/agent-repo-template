"""STD-080: structured, expiring exceptions."""

from __future__ import annotations

import fnmatch
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from repo_standard.findings import UNWAIVABLE, Finding

REQUIRED = (
    "id",
    "rules",
    "paths",
    "rationale",
    "adr",
    "issue",
    "owner",
    "approval",
    "start",
    "expiry",
    "compensating_check",
    "removal_criteria",
)
MAX_DAYS = 90
SECURITY_MAX_DAYS = 30


@dataclass(frozen=True)
class Exception_:
    """One approved exception."""

    id: str
    rules: tuple[str, ...]
    paths: tuple[str, ...]
    expiry: date


def _to_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def load_exceptions(root: Path, rel: str, today: date) -> tuple[list[Exception_], list[Finding]]:
    """Parse and validate the exceptions file; return usable exceptions and STD-080 findings."""
    path = root / rel
    if not path.is_file():
        return [], []
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    usable: list[Exception_] = []
    findings: list[Finding] = []
    for raw in data.get("exceptions", []):
        ident = str(raw.get("id", "?"))
        missing = [k for k in REQUIRED if k not in raw]
        if missing:
            findings.append(
                Finding(
                    "STD-080.malformed",
                    rel,
                    f"exception {ident} lacks fields: {missing}",
                    detail=ident,
                )
            )
            continue
        start, expiry = _to_date(raw["start"]), _to_date(raw["expiry"])
        if start is None or expiry is None:
            findings.append(
                Finding(
                    "STD-080.malformed", rel, f"exception {ident} has invalid dates", detail=ident
                )
            )
            continue
        security = any(str(r).startswith("STD-030") for r in raw["rules"])
        limit = SECURITY_MAX_DAYS if security else MAX_DAYS
        if any(str(r).split(".")[0] in UNWAIVABLE for r in raw["rules"]):
            findings.append(
                Finding(
                    "STD-080.unwaivable",
                    rel,
                    f"exception {ident} targets an unwaivable family",
                    detail=ident,
                )
            )
            continue
        if any(str(p) == "**" or str(p) in ("*", "") for p in raw["paths"]):
            findings.append(
                Finding(
                    "STD-080.too-broad", rel, f"exception {ident} has a blanket path", detail=ident
                )
            )
            continue
        if expiry < today:
            findings.append(
                Finding(
                    "STD-080.expired", rel, f"exception {ident} expired on {expiry}", detail=ident
                )
            )
            continue
        if (expiry - start).days > limit:
            findings.append(
                Finding(
                    "STD-080.too-long",
                    rel,
                    f"exception {ident} lasts longer than {limit} days",
                    detail=ident,
                )
            )
            continue
        usable.append(
            Exception_(ident, tuple(map(str, raw["rules"])), tuple(map(str, raw["paths"])), expiry)
        )
    return usable, findings


def is_waived(finding: Finding, exceptions: list[Exception_]) -> str | None:
    """Return the id of an exception that waives ``finding``, if any."""
    if finding.family in UNWAIVABLE:
        return None
    for exc in exceptions:
        if any(
            finding.rule == r or finding.rule.startswith(r + ".") or finding.family == r
            for r in exc.rules
        ) and any(fnmatch.fnmatch(finding.path, p) for p in exc.paths):
            return exc.id
    return None
