"""The language interface (ADR 0005, Decision 7): registry and multi-language graph build."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from codepicture.graph import build_graph
from codepicture.languages import EXTENSIONS, LANGUAGES, language_for, selected
from codepicture.languages.java import JavaLanguage
from codepicture.languages.python import PythonLanguage
from codepicture.models import (
    CallSite,
    Edge,
    EdgeKind,
    ExternalUse,
    ModuleInfo,
    ReceiverKind,
    Symbol,
    SymbolKind,
)


def test_registry() -> None:
    assert [lang.name for lang in LANGUAGES] == ["python", "java", "csharp", "rust"]
    assert EXTENSIONS == (".py", ".java", ".cs", ".rs")
    assert isinstance(language_for("src/a.py"), PythonLanguage)
    assert isinstance(language_for("src/A.java"), JavaLanguage)
    assert language_for("src/a.rb") is None
    assert [lang.name for lang in selected(())] == ["python", "java", "csharp", "rust"]
    assert [lang.name for lang in selected(("java",))] == ["java"]
    assert LANGUAGES[0].available()
    assert LANGUAGES[0].extra == ""
    assert "append" in LANGUAGES[0].base_denylist()


@dataclass(frozen=True)
class _Outcome:
    kind: str
    target: str = ""
    edge: EdgeKind = EdgeKind.SOLID
    reason: str = ""


class _ToyResolver:
    """Calls `name()` resolve to `<module>.name` when it exists; `ext()` is external."""

    def __init__(self, modules: dict[str, ModuleInfo], denylist: frozenset[str]) -> None:
        self.modules = modules
        self.denylist = denylist

    def resolve_call(self, info: ModuleInfo, call: CallSite) -> _Outcome:
        target = f"{info.module}.{call.method}"
        if target in info.symbols:
            return _Outcome("edge", target)
        if call.method == "ext":
            return _Outcome("external")
        return _Outcome("unresolved", reason=f"unknown {call.text}")

    def module_of(self, dotted: str) -> str:
        return dotted if dotted in self.modules else ""

    def external_use(self, info: ModuleInfo, call: CallSite) -> ExternalUse | None:
        if call.method != "ext":
            return None
        return ExternalUse(call.caller, "network", "ext", call.line, call.text)


class _Toy:
    """A one-function-per-line language: `def NAME` defines, `call NAME` calls."""

    name = "toy"
    extensions: tuple[str, ...] = (".toy",)
    default_excludes: tuple[str, ...] = ("gen/",)
    extra = "toy"
    label = "Toy"

    def __init__(self) -> None:
        self.denylists: list[frozenset[str]] = []

    def available(self) -> bool:
        return True

    def base_denylist(self) -> frozenset[str]:
        return frozenset({"base"})

    def module_names(
        self, files: Mapping[str, bytes], src_roots: tuple[str, ...]
    ) -> dict[str, tuple[str, bool]]:
        return {path: (path.removesuffix(".toy").replace("/", "::"), False) for path in files}

    def parse(self, path: str, source: bytes, module: str, is_package: bool) -> ModuleInfo | None:
        if b"ERROR" in source:
            return None
        info = ModuleInfo(module=module, path=path, is_package=is_package)
        current = ""
        for line_no, line in enumerate(source.decode().splitlines(), 1):
            word, _, name = line.partition(" ")
            if word == "def":
                current = f"{module}.{name}"
                info.symbols[current] = Symbol(
                    current, name, current, module, path, SymbolKind.FUNCTION, line_no, line_no
                )
            elif word == "call":
                info.calls.append(CallSite(current, ReceiverKind.BARE, (name,), line_no, name))
            elif word == "use":
                info.imported_modules.add(name)
        return info

    def resolver(self, modules: dict[str, ModuleInfo], denylist: frozenset[str]) -> _ToyResolver:
        self.denylists.append(denylist)
        return _ToyResolver(modules, denylist)


def test_graph_merges_languages_and_applies_their_excludes() -> None:
    toy = _Toy()
    files = {
        "app.py": b"def f():\n    return g()\n\n\ndef g():\n    return 1\n",
        "lib/a.toy": b"def one\ncall two\ncall ext\ncall nope\nuse lib::b\ndef two\n",
        "lib/b.toy": b"def three\n",
        "lib/bad.toy": b"ERROR\n",
        "gen/skip.toy": b"def hidden\n",
        "notes.txt": b"ignored",
    }
    graph = build_graph(
        files,
        exclude=(),
        src_roots=(),
        denylist=frozenset({"extra"}),
        languages=(PythonLanguage(), toy),
    )
    assert Edge("app.f", "app.g", EdgeKind.SOLID) in graph.edges
    assert Edge("lib::a.one", "lib::a.two", EdgeKind.SOLID) in graph.edges
    assert "lib::b.three" in graph.symbols
    assert not any(sid.startswith("gen") for sid in graph.symbols)
    assert [item.reason for item in graph.unresolved] == ["unknown nope"]
    assert [(use.caller, use.category) for use in graph.external] == [("lib::a.one", "network")]
    assert graph.skipped == ["lib/bad.toy"]
    assert ("lib::a", "lib::b") in graph.module_imports
    assert toy.denylists == [frozenset({"base", "extra"})]
