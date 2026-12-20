"""C# support (ADR 0005): fixture repo in tests/fixtures/csharp, graph snapshot per rule."""

from __future__ import annotations

from pathlib import Path

import pytest

from codepicture.cli import main
from codepicture.graph import build_graph
from codepicture.languages.csharp import CSharpLanguage
from codepicture.models import EdgeKind, Graph, SymbolKind
from tests.conftest import GitRepo

pytest.importorskip("tree_sitter_c_sharp")

FIXTURE = Path(__file__).parent / "fixtures" / "csharp"
A = "Acme"


def _files() -> dict[str, bytes]:
    return {
        path.relative_to(FIXTURE).as_posix(): path.read_bytes()
        for path in sorted(FIXTURE.rglob("*.cs"))
    }


@pytest.fixture(scope="module")
def graph() -> Graph:
    files = _files()
    files["obj/Debug/Gen.cs"] = b"class Gen { void G() { } }\n"
    files["src/Form1.Designer.cs"] = b"class Form1 { void Init() { } }\n"
    return build_graph(
        files, exclude=(), src_roots=(), denylist=frozenset(), languages=(CSharpLanguage(),)
    )


def _edges(graph: Graph, kind: EdgeKind) -> set[tuple[str, str]]:
    return {
        (e.source.removeprefix(f"{A}."), e.target.removeprefix(f"{A}."))
        for e in graph.edges
        if e.kind is kind
    }


def test_files_namespaces_and_partial_classes(graph: Graph) -> None:
    assert f"{A}.Billing.Invoice" in graph.modules
    assert f"{A}.Billing.Invoice.Pay" in graph.modules, "second partial file is its own box"
    assert graph.symbols[f"{A}.Billing.Invoice"].kind is SymbolKind.CLASS
    assert graph.symbols[f"{A}.Billing.Invoice.Pay"].class_id == f"{A}.Billing.Invoice"
    assert not any("Gen" in m or "Form1" in m for m in graph.modules), "default excludes"
    assert graph.skipped == ["src/Acme/App/Broken.cs"]


def test_symbols_and_signatures(graph: Graph) -> None:
    total = graph.symbols[f"{A}.Billing.Invoice.Total"]
    assert total.label == "Invoice.Total()"
    assert total.signature == "() → double (+1 overloads)"
    assert graph.symbols[f"{A}.App.Counter.Tick"].signature == "(params int[] steps) → void"
    assert graph.symbols[f"{A}.Billing.Document.Document"].signature == ("(string kind) → Document")
    assert f"{A}.App.Program.<module>" in graph.symbols


def test_resolution_tiers(graph: Graph) -> None:
    assert _edges(graph, EdgeKind.SOLID) == {
        # new T(), var x = new T(), alias using, struct without constructor
        ("App.Program.Main", "Billing.Invoice.Invoice"),
        ("App.Program.Main", "Billing.Account"),
        ("App.Program.Main", "Billing.Invoice.Pay"),
        ("App.Program.Main", "Tax.TaxTable"),
        ("App.Program.Main", "App.Counter"),
        # using static, static call, generic method, bare call
        ("App.Program.Main", "App.Util.Shout"),
        ("App.Program.Main", "App.Util.Helper"),
        ("App.Program.Main", "App.Ledger.Make"),
        ("App.Program.Main", "App.Program.Find"),
        ("App.Program.Find", "App.Ledger"),
        ("App.Ledger.Make", "App.Ledger"),
        # record primary-constructor field
        ("App.Point.Touch", "App.Ledger.Reconcile"),
        # : base(...) and a field initialiser; property initialiser in a parent namespace
        ("Billing.Invoice.Invoice", "Billing.Document.Document"),
        ("Billing.Invoice", "Tax.TaxTable"),
        ("Billing.Account", "Names.Default"),
        # declared types: foreach, field, parameter; partial class across files
        ("Billing.Invoice.Total", "Billing.Invoice.Line.Amount"),
        ("Billing.Invoice.Total", "Billing.Document.Round"),
        ("Billing.Invoice.Pay", "Billing.Account.Debit"),
        ("Billing.Invoice.Pay", "Billing.Invoice.Total"),
        ("Billing.Invoice.Pay", "Billing.Document.Log"),
        ("Billing.Invoice.Pay", "Billing.Document.Archive"),
        ("Billing.Document.Archive", "Billing.Archiver.Store"),
        ("Billing.Account.Debit", "Billing.Account.Audit"),
    }
    assert _edges(graph, EdgeKind.LIKELY) == {
        ("App.Program.Main", "App.Ledger.Reconcile"),  # Find().Reconcile()
        ("App.Program.Main", "Tax.TaxTable.Rate"),  # new Table().Rate()
        ("App.Program.Main", "App.Counter.Tick"),  # new Counter().Tick()
    }
    assert sorted(item.reason for item in graph.unresolved) == [
        "ambiguous method name Go",
        "unknown function Mystery()",
        "unknown receiver for text.Trim()",
    ]


def test_csharp_diff_end_to_end(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    for rel, data in _files().items():
        if not rel.endswith("Broken.cs"):
            target = repo.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    repo.commit("base")
    table = repo.root / "src/Acme/Tax/TaxTable.cs"
    table.write_bytes(table.read_bytes().replace(b"=> 0.2;", b"=> 0.25;"))
    assert main(["diff", str(repo.root), "--head", "WORKTREE", "--base", "HEAD"]) == 0
    out = capsys.readouterr().out
    assert '["TaxTable.Rate()"]:::changed' in out
    assert '["Program.Main()"]' in out


def test_file_scoped_namespace_line_is_module_level(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write("src/A.cs", "namespace Old.Name;\n\nclass A { void Go() { } }\n")
    repo.commit("base")
    repo.write("src/A.cs", "namespace New.Name;\n\nclass A { void Go() { } }\n")
    assert main(["diff", str(repo.root), "--head", "WORKTREE", "--base", "HEAD"]) == 0
    graph = build_graph(
        {"src/A.cs": b"namespace N;\nclass A { }\n"},
        exclude=(),
        src_roots=(),
        denylist=frozenset(),
        languages=(CSharpLanguage(),),
    )
    module_level = graph.symbols["N.A.<module>"]
    assert (module_level.start_line, module_level.end_line) == (1, 1)
    capsys.readouterr()
