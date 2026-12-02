"""Finding model, severities and fingerprints."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

SEVERITY_ORDER = {"info": 0, "warning": 1, "error": 2, "blocker": 3}
FAMILY_SEVERITY = {
    "STD-001": "error",
    "STD-010": "error",
    "STD-020": "error",
    "STD-030": "blocker",
    "STD-040": "error",
    "STD-050": "error",
    "STD-080": "error",
    "STD-090": "warning",
    "STD-100": "info",
}
# Families that no baseline or exception may waive.
UNWAIVABLE = frozenset({"STD-030"})


@dataclass(frozen=True)
class Finding:
    """One rule violation. ``detail`` never contains matched private values."""

    rule: str
    path: str
    message: str
    severity: str = ""
    detail: str = ""

    @property
    def family(self) -> str:
        """Return the rule family, for example ``STD-030``."""
        return self.rule.split(".")[0]

    @property
    def level(self) -> str:
        """Return the effective severity."""
        return self.severity or FAMILY_SEVERITY.get(self.family, "error")

    @property
    def fingerprint(self) -> str:
        """Return a stable hash of rule, path and detail (not of the message text)."""
        raw = f"{self.rule}|{self.path}|{self.detail}".encode()
        return hashlib.sha256(raw).hexdigest()[:16]

    def as_dict(self) -> dict[str, str]:
        """Return the JSON form of the finding."""
        return {
            "rule": self.rule,
            "severity": self.level,
            "path": self.path,
            "message": self.message,
            "fingerprint": self.fingerprint,
        }
