from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from codepicture.config import (
    Config,
    ConfigError,
    _Glob,
    config_from_mapping,
    is_excluded,
    load_config,
)


def _write(tmp_path: Path, text: str) -> Path:
    (tmp_path / "pyproject.toml").write_text(text, encoding="utf-8")
    return tmp_path


def test_defaults_without_pyproject(tmp_path: Path) -> None:
    assert load_config(tmp_path) == Config()


def test_defaults_without_section(tmp_path: Path) -> None:
    assert load_config(_write(tmp_path, "[project]\nname = 'x'\n")) == Config()


def test_tool_that_is_not_a_table(tmp_path: Path) -> None:
    assert load_config(_write(tmp_path, "tool = 'x'\n")) == Config()


def test_full_section(tmp_path: Path) -> None:
    config = load_config(
        _write(
            tmp_path,
            """
[tool.codepicture]
formats = ["html", "html", "mermaid"]
style = "sketch"
max_nodes = 12
depth = 2
exclude = ["tests/**"]
denylist_extra = ["handle"]
src_roots = ["lib/"]
base = "develop"
untracked = false
edge_labels = false
""",
        )
    )
    assert config.formats == ("html", "mermaid")
    assert config.style == "sketch"
    assert config.max_nodes == 12
    assert config.depth == 2
    assert config.exclude == ("tests/**",)
    assert config.denylist_extra == ("handle",)
    assert config.src_roots == ("lib",)
    assert config.base == "develop"
    assert config.untracked is False
    assert config.edge_labels is False
    assert config.formats_from_cli is False


def test_section_must_be_a_table(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="must be a table"):
        load_config(_write(tmp_path, "[tool]\ncodepicture = 1\n"))


def test_invalid_toml(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(_write(tmp_path, "[tool.codepicture\n"))


@pytest.mark.parametrize(
    ("section", "message"),
    [
        ({"colour": "red"}, "unknown"),
        ({"formats": "mermaid"}, "list of strings"),
        ({"exclude": [1]}, "list of strings"),
        ({"max_nodes": "40"}, "integer"),
        ({"depth": True}, "integer"),
        ({"style": 1}, "string"),
        ({"untracked": "yes"}, "true or false"),
        ({"edge_labels": 1}, "edge_labels must be true or false"),
        ({"formats": ["svg"]}, "unknown format"),
        ({"formats": []}, "at least one format"),
        ({"style": "fancy"}, "unknown style"),
        ({"max_nodes": 0}, "max_nodes"),
        ({"depth": -1}, "depth"),
    ],
)
def test_invalid_values(section: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        config_from_mapping(section)


def test_cli_overrides() -> None:
    config = Config().with_overrides(
        formats=["html", "html"], style=None, max_nodes=5, depth=None, untracked=False
    )
    assert config.formats == ("html",)
    assert config.formats_from_cli is True
    assert config.style == "clean"
    assert config.max_nodes == 5
    assert config.untracked is False


def test_cli_override_without_formats_keeps_flag_false() -> None:
    assert Config().with_overrides(style="sketch").formats_from_cli is False


def test_cli_override_is_validated() -> None:
    with pytest.raises(ConfigError):
        Config().with_overrides(max_nodes=0)


@pytest.mark.parametrize(
    ("path", "patterns", "expected"),
    [
        ("tests/test_a.py", ("tests/**",), True),
        ("tests/deep/test_a.py", ("tests/**",), True),
        ("src/tests/test_a.py", ("tests/**",), False),
        ("src/tests/test_a.py", ("**/tests/**",), True),
        ("pkg/conftest.py", ("conftest.py",), True),
        ("conftest.py", ("**/conftest.py",), True),
        ("vendor/lib/x.py", ("vendor/",), True),
        ("vendor/x.py", ("/vendor/*.py",), True),
        ("a1.py", ("a?.py",), True),
        ("a10.py", ("a?.py",), False),
        ("a+b.py", ("a+b.py",), True),
        ("src/a.py", ("", "  "), False),
        ("src/a.py", (), False),
    ],
)
def test_is_excluded(path: str, patterns: tuple[str, ...], expected: bool) -> None:
    assert is_excluded(path, patterns) is expected


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("**/a/*/**/b?.py", "x/a/y/b1.py", True),
        ("**/a/*/**/b?.py", "x/a/b1.py", False),
        ("a/***/b", "a/x/y/b", True),
        ("**/**/x.py", "x.py", True),
        ("**/x.py", "ax.py", False),
        ("a**b", "a/1/b", True),
        ("*a*", "b/a", False),
        ("a*", "a\nb", True),
        ("a?b", "a/b", False),
        ("a[1].py", "a[1].py", True),
        ("a.py", "a*py", False),
    ],
)
def test_both_glob_matchers_agree(pattern: str, path: str, expected: bool) -> None:
    glob = _Glob(pattern)
    assert (glob._regex.fullmatch(path) is not None) is expected
    assert glob._match_steps(path) is expected


def test_a_crafted_pattern_cannot_hang() -> None:
    pattern = "**/" + "*a" * 40 + "/x"
    start = time.monotonic()
    assert is_excluded("a" * 3000 + ".py", (pattern,)) is False
    assert is_excluded("a" * 3000 + "/x", (pattern,)) is True
    assert time.monotonic() - start < 5


def test_codepicture_toml_alone(tmp_path: Path) -> None:
    (tmp_path / ".codepicture.toml").write_text(
        'languages = ["java"]\nexclude_defaults = false\nmax_nodes = 12\n', encoding="utf-8"
    )
    config = load_config(tmp_path)
    assert config.languages == ("java",)
    assert config.exclude_defaults is False
    assert config.max_nodes == 12


def test_codepicture_toml_next_to_pyproject_without_section(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    (tmp_path / ".codepicture.toml").write_text("depth = 2\n", encoding="utf-8")
    assert load_config(tmp_path).depth == 2


def test_settings_in_both_files_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.codepicture]\ndepth = 1\n", encoding="utf-8")
    (tmp_path / ".codepicture.toml").write_text("depth = 2\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="keep one"):
        load_config(tmp_path)


def test_bad_codepicture_toml(tmp_path: Path) -> None:
    (tmp_path / ".codepicture.toml").write_text("depth = \n", encoding="utf-8")
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path)


def test_unknown_language(tmp_path: Path) -> None:
    (tmp_path / ".codepicture.toml").write_text('languages = ["cobol"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown language 'cobol'"):
        load_config(tmp_path)
