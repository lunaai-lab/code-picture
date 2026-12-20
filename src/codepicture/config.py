"""`[tool.codepicture]` in pyproject.toml, merged with CLI overrides."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

FORMATS = ("mermaid", "html", "comment")
STYLES = ("clean", "sketch")


class ConfigError(ValueError):
    """Invalid configuration or flag value. The CLI exits with status 2."""


@dataclass(frozen=True)
class Config:
    formats: tuple[str, ...] = ("mermaid", "html")
    style: str = "clean"
    max_nodes: int = 40
    depth: int = 1
    exclude: tuple[str, ...] = ()
    denylist_extra: tuple[str, ...] = ()
    src_roots: tuple[str, ...] = ()
    base: str = ""
    untracked: bool = True
    edge_labels: bool = True
    external: bool = True
    formats_from_cli: bool = field(default=False, compare=False)

    def with_overrides(self, **overrides: Any) -> Config:
        """Apply CLI values; `None` means "flag not given"."""
        given = {key: value for key, value in overrides.items() if value is not None}
        if "formats" in given:
            given["formats"] = _dedupe(given["formats"])
            given["formats_from_cli"] = True
        merged = replace(self, **given)
        _validate(merged)
        return merged


def _dedupe(values: Any) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def _expect_str_list(key: str, value: Any) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"[tool.codepicture] {key} must be a list of strings")
    return tuple(value)


def _expect_int(key: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"[tool.codepicture] {key} must be an integer")
    return value


def _expect_str(key: str, value: Any) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"[tool.codepicture] {key} must be a string")
    return value


def _validate(config: Config) -> None:
    for fmt in config.formats:
        if fmt not in FORMATS:
            raise ConfigError(f"unknown format {fmt!r}; choose from {', '.join(FORMATS)}")
    if not config.formats:
        raise ConfigError("at least one format is required")
    if config.style not in STYLES:
        raise ConfigError(f"unknown style {config.style!r}; choose from {', '.join(STYLES)}")
    if config.max_nodes < 1:
        raise ConfigError("max_nodes must be at least 1")
    if config.depth < 0:
        raise ConfigError("depth must be 0 or more")


def load_config(project_root: Path) -> Config:
    """Read `[tool.codepicture]` from `project_root/pyproject.toml`; defaults if absent."""
    pyproject = project_root / "pyproject.toml"
    if not pyproject.is_file():
        return Config()
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {pyproject}: {exc}") from exc
    tool = data.get("tool", {})
    section = tool.get("codepicture", {}) if isinstance(tool, dict) else {}
    if not isinstance(section, dict):
        raise ConfigError("[tool.codepicture] must be a table")
    return config_from_mapping(section)


def config_from_mapping(section: dict[str, Any]) -> Config:
    known = {
        "formats",
        "style",
        "max_nodes",
        "depth",
        "exclude",
        "denylist_extra",
        "src_roots",
        "base",
        "untracked",
        "edge_labels",
        "external",
    }
    unknown = sorted(set(section) - known)
    if unknown:
        raise ConfigError(f"unknown [tool.codepicture] key(s): {', '.join(unknown)}")
    values: dict[str, Any] = {}
    for key in ("formats", "exclude", "denylist_extra", "src_roots"):
        if key in section:
            values[key] = _expect_str_list(key, section[key])
    if "formats" in values:
        values["formats"] = _dedupe(values["formats"])
    for key in ("max_nodes", "depth"):
        if key in section:
            values[key] = _expect_int(key, section[key])
    for key in ("style", "base"):
        if key in section:
            values[key] = _expect_str(key, section[key])
    for key in ("untracked", "edge_labels", "external"):
        if key in section:
            if not isinstance(section[key], bool):
                raise ConfigError(f"[tool.codepicture] {key} must be true or false")
            values[key] = section[key]
    if "src_roots" in values:
        values["src_roots"] = tuple(root.strip("/") for root in values["src_roots"])
    config = Config(**values)
    _validate(config)
    return config


@lru_cache(maxsize=256)
def _glob_regex(pattern: str) -> re.Pattern[str]:
    out: list[str] = []
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif char == "*":
            out.append("[^/]*")
            i += 1
        elif char == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(char))
            i += 1
    return re.compile("".join(out) + r"\Z")


def is_excluded(path: str, patterns: tuple[str, ...]) -> bool:
    """Glob match on a POSIX repo-relative path.

    `**` spans directories. A pattern without `/` matches the file name at any depth,
    as in `.gitignore`.
    """
    name = path.rsplit("/", 1)[-1]
    for pattern in patterns:
        pattern = pattern.strip()
        if not pattern:
            continue
        if pattern.endswith("/"):
            pattern += "**"
        if "/" not in pattern:
            if _glob_regex(pattern).match(name):
                return True
        elif _glob_regex(pattern.lstrip("/")).match(path):
            return True
    return False
