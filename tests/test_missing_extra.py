"""A language whose extra is not installed is skipped with a footer hint (ADR 0005, Decision 5).

These tests never import tree-sitter, so they also run in the core-only CI job.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from codepicture.cli import main
from codepicture.graph import build_graph
from codepicture.languages.java import JavaLanguage
from tests.conftest import GitRepo

FIXTURE = Path(__file__).parent / "fixtures" / "java"


def _files() -> dict[str, bytes]:
    return {
        path.relative_to(FIXTURE).as_posix(): path.read_bytes()
        for path in sorted(FIXTURE.rglob("*.java"))
    }


def test_missing_extra_skips_files_with_a_hint() -> None:
    def missing() -> object:
        raise ImportError("no tree_sitter")

    lang = JavaLanguage(loader=missing)
    graph = build_graph(_files(), exclude=(), src_roots=(), denylist=frozenset(), languages=(lang,))
    assert graph.modules == {}
    assert graph.notes == ["13 Java files skipped: install `codepicture[java]`"]
    assert lang.parse("A.java", b"class A {}", "A", False) is None


def test_map_hint_when_java_extra_missing(
    repo: GitRepo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from codepicture import languages

    def missing() -> object:
        raise ImportError

    monkeypatch.setattr(languages, "LANGUAGES", (languages.LANGUAGES[0], JavaLanguage(missing)))
    repo.write("A.java", "class A { void a() { } }\n")
    repo.write("app.py", "def f():\n    return 1\n")
    repo.commit()
    assert main(["map", str(repo.root)]) == 0
    assert "%% 1 Java file skipped: install `codepicture[java]`" in capsys.readouterr().out


def test_csharp_missing_extra_hint() -> None:
    from codepicture.languages.csharp import CSharpLanguage

    def missing() -> object:
        raise ImportError

    files = {"src/A.cs": b"class A { }\n", "src/B.cs": b"class B { }\n"}
    lang = CSharpLanguage(loader=missing)
    graph = build_graph(files, exclude=(), src_roots=(), denylist=frozenset(), languages=(lang,))
    assert graph.notes == ["2 C# files skipped: install `codepicture[csharp]`"]


def test_rust_missing_extra_hint() -> None:
    from codepicture.languages.rust import RustLanguage

    def missing() -> object:
        raise ImportError

    lang = RustLanguage(loader=missing)
    graph = build_graph(
        {"src/main.rs": b"fn main() {}\n"},
        exclude=(),
        src_roots=(),
        denylist=frozenset(),
        languages=(lang,),
    )
    assert graph.notes == ["1 Rust file skipped: install `codepicture[rust]`"]
