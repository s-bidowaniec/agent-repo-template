"""Read small, declarative Markdown headers."""

from __future__ import annotations

from pathlib import Path

import yaml

from repo_standard.config import ConfigError


def read_front_matter(path: Path) -> dict[str, str]:
    """Read UTF-8 YAML front matter as scalar fields."""
    lines = path.read_text(encoding="utf-8").splitlines()
    message = f"{path.name}: expected YAML front matter with unique scalar fields"
    if not lines or lines[0] != "---":
        raise ConfigError(message)
    try:
        end = lines.index("---", 1)
        fields = yaml.compose("\n".join(lines[1:end]), Loader=yaml.SafeLoader)
    except (ValueError, yaml.YAMLError) as exc:
        raise ConfigError(message) from exc
    if not isinstance(fields, yaml.MappingNode):
        raise ConfigError(message)
    result: dict[str, str] = {}
    for key, value in fields.value:
        if (
            not isinstance(key, yaml.ScalarNode)
            or not isinstance(value, yaml.ScalarNode)
            or key.value in result
            or len(value.value.splitlines()) != 1
            or not value.value.strip()
        ):
            raise ConfigError(message)
        result[key.value] = value.value.strip()
    return result


def required_field(fields: dict[str, str], key: str, path: str) -> str:
    """Require one metadata field."""
    if key not in fields:
        raise ConfigError(f"{path}: front matter requires {key}")
    return fields[key]
