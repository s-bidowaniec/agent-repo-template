"""Verify exact-path, content-bound fixture registrations."""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit

from repo_standard.findings import Finding

FIXTURE_REGISTRY = ".standard/fixtures.toml"
LEGACY_RULES = {"STD-030.data-file", "STD-030.local-path", "STD-030.email"}
VERIFIED_RULES = LEGACY_RULES | {"STD-030.large-file"}


@dataclass(frozen=True)
class Fixture:
    """Rules a reviewed fixture can waive for the specified bytes."""

    sha256: str
    max_bytes: int
    rules: frozenset[str]

    def matches(self, blob: bytes) -> bool:
        """Check the byte limit and recorded digest before applying waivers."""
        return len(blob) <= self.max_bytes and hashlib.sha256(blob).hexdigest() == self.sha256


@dataclass
class Registry:
    """Parsed fixture entries, legacy exact-path waivers and any configuration findings."""

    legacy: dict[str, set[str]] = field(default_factory=dict)
    verified: dict[str, Fixture] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)


def _exact_path(value: object) -> bool:
    if not isinstance(value, str) or not value or any(char in value for char in "\\*?[]\0"):
        return False
    parts = value.split("/")
    return all(part not in ("", ".", "..") for part in parts) and not (
        PurePosixPath(value).is_absolute() or PureWindowsPath(value).drive
    )


def _public_source(source: object) -> bool:
    if not isinstance(source, str):
        return False
    try:
        url = urlsplit(source)
        return url.scheme == "https" and bool(url.hostname) and url.username is None
    except ValueError:
        return False


def _provenance(entry: dict[str, object]) -> bool:
    purpose = entry.get("purpose")
    if not isinstance(purpose, str) or not purpose.strip():
        return False
    if entry.get("kind") == "synthetic":
        generator = entry.get("generator")
        return isinstance(generator, str) and bool(generator.strip())
    license_name = entry.get("license")
    return (
        entry.get("kind") == "public-test-asset"
        and _public_source(entry.get("source"))
        and isinstance(license_name, str)
        and bool(license_name.strip())
    )


def _fixture(entry: object) -> tuple[str, Fixture] | None:
    if not isinstance(entry, dict):
        return None
    path, digest, cap, rules = (
        entry.get("path"),
        entry.get("sha256"),
        entry.get("max_bytes"),
        entry.get("rules"),
    )
    if (
        not isinstance(path, str)
        or not _exact_path(path)
        or not isinstance(digest, str)
        or not re.fullmatch(r"[a-f0-9]{64}", digest)
        or type(cap) is not int
        or cap <= 0
        or not isinstance(rules, list)
        or not rules
        or any(not isinstance(rule, str) or rule not in VERIFIED_RULES for rule in rules)
        or not _provenance(entry)
    ):
        return None
    return path, Fixture(digest, cap, frozenset(rules))


def _legacy_registry(data: dict[str, object]) -> dict[str, set[str]]:
    legacy: dict[str, set[str]] = {}
    rules_by_path = data.get("rules_by_path", {})
    if isinstance(rules_by_path, dict):
        for path, rules in rules_by_path.items():
            if _exact_path(path) and isinstance(rules, list):
                legacy[path] = {rule for rule in rules if isinstance(rule, str)} & LEGACY_RULES
    paths = data.get("paths", [])
    if isinstance(paths, list):
        for path in paths:
            if isinstance(path, str) and _exact_path(path):
                legacy.setdefault(path, set()).add("STD-030.data-file")
    return legacy


def load_registry(content: bytes) -> Registry:
    """Read the registry from whichever Git view is under inspection."""
    registry = Registry()
    try:
        data = tomllib.loads(content.decode("utf-8"))
    except (UnicodeError, tomllib.TOMLDecodeError):
        registry.findings.append(
            Finding(
                "STD-030.fixture-registry", FIXTURE_REGISTRY, "fixture registry is not valid TOML"
            )
        )
        return registry
    registry.legacy = _legacy_registry(data)
    entries = data.get("fixtures", [])
    if not isinstance(entries, list):
        entries = [None]
    for index, value in enumerate(entries, start=1):
        parsed = _fixture(value)
        if parsed is None or parsed[0] in registry.verified:
            registry.findings.append(
                Finding(
                    "STD-030.fixture-registry",
                    FIXTURE_REGISTRY,
                    f"invalid fixture registration {index}",
                    detail=str(index),
                )
            )
        else:
            registry.verified[parsed[0]] = parsed[1]
    return registry
