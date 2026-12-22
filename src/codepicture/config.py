"""`[tool.codepicture]` in pyproject.toml (or a root `.codepicture.toml`), plus CLI overrides."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from codepicture.languages import NAMES as LANGUAGE_NAMES
from codepicture.textsafe import clean_name

FORMATS = ("mermaid", "html", "comment")
STYLES = ("clean", "sketch")
PYPROJECT = "pyproject.toml"
STANDALONE = ".codepicture.toml"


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
    languages: tuple[str, ...] = ()
    exclude_defaults: bool = True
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
    for name in config.languages:
        if name not in LANGUAGE_NAMES:
            choices = ", ".join(LANGUAGE_NAMES)
            raise ConfigError(f"unknown language {name!r}; choose from {choices}")


def _parse_toml(name: str, data: bytes) -> dict[str, Any]:
    try:
        return tomllib.loads(data.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {name}: {exc}") from exc


def read_config(read: Callable[[str], bytes | None]) -> Config:
    """`[tool.codepicture]` from pyproject.toml, or `.codepicture.toml`; defaults if neither.

    `read` returns a file of the project root, or None if it is missing. Settings in both
    files are an error, so the two can never disagree (ADR 0005).
    """
    section: Any = None
    pyproject = read(PYPROJECT)
    if pyproject is not None:
        tool = _parse_toml(PYPROJECT, pyproject).get("tool", {})
        section = tool.get("codepicture") if isinstance(tool, dict) else None
    standalone = read(STANDALONE)
    if standalone is not None:
        if section is not None:
            raise ConfigError(
                "settings in both pyproject.toml [tool.codepicture] and .codepicture.toml; keep one"
            )
        section = _parse_toml(STANDALONE, standalone)
    if section is None:
        return Config()
    if not isinstance(section, dict):
        raise ConfigError("[tool.codepicture] must be a table")
    return config_from_mapping(section)


def load_config(project_root: Path) -> Config:
    """The settings on disk."""

    def read(name: str) -> bytes | None:
        path = project_root / name
        return path.read_bytes() if path.is_file() else None

    return read_config(read)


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
        "languages",
        "exclude_defaults",
    }
    unknown = sorted(set(section) - known)
    if unknown:
        names = ", ".join(clean_name(key) for key in unknown[:5])
        raise ConfigError(f"unknown [tool.codepicture] key(s): {names}")
    values: dict[str, Any] = {}
    for key in ("formats", "exclude", "denylist_extra", "src_roots", "languages"):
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
    for key in ("untracked", "edge_labels", "external", "exclude_defaults"):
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
