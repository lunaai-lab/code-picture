"""Java support (ADR 0005): fixture repo in tests/fixtures/java, graph snapshot per rule."""

from __future__ import annotations

from pathlib import Path

import pytest

from codepicture.cli import main
from codepicture.graph import build_graph
from codepicture.languages.java import JavaLanguage
from codepicture.models import EdgeKind, Graph, SymbolKind
from tests.conftest import GitRepo

pytest.importorskip("tree_sitter_java")

FIXTURE = Path(__file__).parent / "fixtures" / "java"
P = "com.acme"


def _files() -> dict[str, bytes]:
    return {
        path.relative_to(FIXTURE).as_posix(): path.read_bytes()
        for path in sorted(FIXTURE.rglob("*.java"))
    }


@pytest.fixture(scope="module")
def graph() -> Graph:
    files = _files()
    files["target/generated/Gen.java"] = b"class Gen { void g() { } }\n"
    return build_graph(
        files, exclude=(), src_roots=(), denylist=frozenset(), languages=(JavaLanguage(),)
    )


def _solid(graph: Graph) -> set[tuple[str, str]]:
    return {(e.source, e.target) for e in graph.edges if e.kind is EdgeKind.SOLID}


def test_modules_are_files_named_by_package(graph: Graph) -> None:
    assert f"{P}.billing.Invoice" in graph.modules
    assert graph.modules[f"{P}.billing.Invoice"].path.endswith("billing/Invoice.java")
    assert not any("Gen" in module for module in graph.modules), "target/ excluded by default"
    assert graph.skipped == ["src/main/java/com/acme/app/Broken.java"]


def test_symbols_use_native_qualified_names(graph: Graph) -> None:
    total = graph.symbols[f"{P}.billing.Invoice.total"]
    assert total.kind is SymbolKind.METHOD
    assert total.label == "Invoice.total()"
    assert total.signature == "() → double (+1 overloads)", "overloads merge into one node"
    assert graph.symbols[f"{P}.billing.Invoice.Line.amount"].label == "Invoice.Line.amount()"
    assert graph.symbols[f"{P}.billing.Invoice.Invoice"].signature == (
        "(List<Line> lines) → Invoice"
    )
    assert graph.symbols[f"{P}.billing.Invoice"].kind is SymbolKind.CLASS
    module_level = graph.symbols[f"{P}.billing.Invoice.<module>"]
    assert (module_level.start_line, module_level.end_line) == (1, 4)


def test_resolution_tiers(graph: Graph) -> None:
    edges = _solid(graph)
    expected = {
        # new T(): constructor, or the class when it has none; var x = new T() gives x a type
        ("app.Main.main", "billing.Invoice.Invoice"),
        ("app.Main.main", "billing.Account"),
        ("app.Main.main", "billing.Invoice.pay"),
        ("app.Main.main", "app.Main"),
        # static import and static call on a same-package class
        ("app.Main.main", "app.Util.shout"),
        ("app.Main.main", "app.Util.helper"),
        ("app.Main.main", "app.Main.find"),
        # super(...) constructor call, and a field initialiser maps to its class
        ("billing.Invoice.Invoice", "billing.Document.Document"),
        ("billing.Invoice", "tax.TaxTable"),
        # declared types: enhanced-for local, field, parameter
        ("billing.Invoice.total", "billing.Invoice.Line.amount"),
        ("billing.Invoice.total", "tax.TaxTable.rate"),
        ("billing.Invoice.pay", "billing.Account.debit"),
        # bare and this. calls along repo base classes
        ("billing.Invoice.total", "billing.Document.round"),
        ("billing.Invoice.pay", "billing.Invoice.total"),
        ("billing.Invoice.pay", "billing.Document.log"),
        ("billing.Invoice.pay", "billing.Document.archive"),
        ("billing.Document.archive", "billing.Archive.store"),
        ("billing.Account.debit", "billing.Account.audit"),
        ("app.Main.find", "app.Ledger"),
    }
    assert {(f"{P}.{s}", f"{P}.{t}") for s, t in expected} == edges


def test_likely_and_unresolved(graph: Graph) -> None:
    likely = {(e.source, e.target) for e in graph.edges if e.kind is EdgeKind.LIKELY}
    assert likely == {
        (f"{P}.app.Main.main", f"{P}.app.Ledger.reconcile"),  # find().reconcile(): chain
        (f"{P}.app.Main.main", f"{P}.app.Main.mystery"),  # new Main().mystery(): chain
    }
    reasons = sorted(item.reason for item in graph.unresolved)
    assert reasons == ["ambiguous method name go"]


def test_import_edges_for_the_map(graph: Graph) -> None:
    assert (f"{P}.billing.Invoice", f"{P}.tax.TaxTable") in graph.module_imports


def test_missing_extra_skips_files_with_a_hint() -> None:
    def missing() -> object:
        raise ImportError("no tree_sitter")

    lang = JavaLanguage(loader=missing)
    graph = build_graph(_files(), exclude=(), src_roots=(), denylist=frozenset(), languages=(lang,))
    assert graph.modules == {}
    assert graph.notes == ["10 Java files skipped: install `codepicture[java]`"]
    assert lang.parse("A.java", b"class A {}", "A", False) is None


def test_exclude_defaults_off_keeps_target() -> None:
    files = {"target/Gen.java": b"class Gen { void g() { } }\n"}
    graph = build_graph(
        files,
        exclude=(),
        src_roots=(),
        denylist=frozenset(),
        languages=(JavaLanguage(),),
        exclude_defaults=False,
    )
    assert "Gen.g" in graph.symbols


def test_java_diff_end_to_end(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    for rel, data in _files().items():
        if not rel.endswith("Broken.java"):
            target = repo.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    repo.commit("base")
    account = repo.root / "src/main/java/com/acme/billing/Account.java"
    account.write_bytes(
        account.read_bytes()
        .replace(b"audit(amount);", b"amount += 1;")
        .replace(
            b"    private void audit(double amount) {\n"
            b"        String text = String.valueOf(amount);\n"
            b"        text.trim();\n"
            b"    }\n",
            b"",
        )
    )
    assert main(["diff", str(repo.root), "--head", "WORKTREE", "--base", "HEAD"]) == 0
    out = capsys.readouterr().out
    assert 'subgraph g0["com.acme.app.Main"]' not in out
    assert '["Account.debit()"]:::changed' in out
    assert '["Account.audit()"]:::deleted' in out
    assert '["Invoice.pay()"]' in out, "caller of the changed method"


def test_comment_hint_when_java_extra_missing(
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
