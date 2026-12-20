"""Rust support (ADR 0005): fixture crate in tests/fixtures/rust, graph snapshot per rule."""

from __future__ import annotations

from pathlib import Path

import pytest

from codepicture.cli import main
from codepicture.graph import build_graph
from codepicture.languages.rust import RustLanguage, module_path
from codepicture.models import EdgeKind, Graph, SymbolKind
from tests.conftest import GitRepo

pytest.importorskip("tree_sitter_rust")

FIXTURE = Path(__file__).parent / "fixtures" / "rust"
C = "crate::"


def _files() -> dict[str, bytes]:
    return {
        path.relative_to(FIXTURE).as_posix(): path.read_bytes()
        for path in sorted(FIXTURE.rglob("*.rs"))
    }


def _build(files: dict[str, bytes]) -> Graph:
    return build_graph(
        files, exclude=(), src_roots=(), denylist=frozenset(), languages=(RustLanguage(),)
    )


@pytest.fixture(scope="module")
def graph() -> Graph:
    files = _files()
    files["target/debug/build/gen.rs"] = b"fn gen() {}\n"
    return _build(files)


def _edges(graph: Graph, kind: EdgeKind) -> set[tuple[str, str]]:
    return {
        (e.source.removeprefix(C), e.target.removeprefix(C)) for e in graph.edges if e.kind is kind
    }


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("src/main.rs", "crate"),
        ("src/lib.rs", "crate"),
        ("src/billing/mod.rs", "crate::billing"),
        ("src/billing/invoice.rs", "crate::billing::invoice"),
        ("src/bin/main.rs", "crate::bin::main"),
        ("tools/my-report/src/lib.rs", "my_report"),
        ("tools/my-report/src/fmt/mod.rs", "my_report::fmt"),
        ("examples/demo.rs", "examples::demo"),
        ("benches/mod.rs", "benches"),
    ],
)
def test_module_paths(path: str, module: str) -> None:
    assert module_path(path) == module


def test_files_and_modules(graph: Graph) -> None:
    assert sorted(graph.modules) == [
        "crate",
        "crate::billing",
        "crate::billing::invoice",
        "crate::tax",
        "crate::util",
        "report",
    ]
    assert graph.skipped == ["src/broken.rs"]
    assert not any("gen" in sid for sid in graph.symbols), "target/ is a default exclude"
    assert ("crate::billing::invoice", "crate::tax") in graph.module_imports
    assert ("crate", "crate::billing::invoice") in graph.module_imports


def test_symbols_and_signatures(graph: Graph) -> None:
    debit = graph.symbols[f"{C}billing::Account::debit"]
    assert debit.kind is SymbolKind.METHOD
    assert debit.label == "Account::debit()"
    assert debit.signature == "(amount: f64) → ()"
    assert debit.class_id == f"{C}billing::Account"
    assert graph.symbols[f"{C}billing::Account"].kind is SymbolKind.CLASS
    assert graph.symbols[f"{C}util::helpers::shout"].label == "helpers::shout()"
    assert graph.symbols[f"{C}tax::Shape::area"].signature == "() → f64"
    assert graph.symbols[f"{C}draw"].signature == "(shape: &dyn Shape) → f64"
    assert f"{C}billing.<module>" in graph.symbols
    assert "report::render" in graph.symbols


def test_resolution_tiers(graph: Graph) -> None:
    assert _edges(graph, EdgeKind.SOLID) == {
        # struct literals (alias `Line as Item`), Type::fn, use trees, glob use, mod paths
        ("main", "billing::Account"),
        ("main", "billing::invoice::Line"),
        ("main", "billing::invoice::Invoice::new"),
        ("main", "tax::TaxTable::default_table"),
        ("main", "util::helpers::shout"),
        ("main", "helper"),
        ("main", "draw"),
        # locals typed by struct literal, Type::new() and `let x: T`
        ("main", "billing::Account::debit"),
        ("main", "billing::invoice::Invoice::total"),
        ("main", "tax::TaxTable::rate"),
        # self., Self::, Self { }, self.field typed by the struct, super:: use, parameter type
        ("billing::Account::debit", "billing::Account::audit"),
        ("billing::Account::debit", "util::helpers::shout"),
        ("billing::invoice::Invoice::new", "billing::invoice::Invoice"),
        ("billing::invoice::Invoice::new", "tax::TaxTable::default_table"),
        ("billing::invoice::Invoice::total", "billing::invoice::Invoice::fee"),
        ("billing::invoice::Invoice::total", "tax::TaxTable::rate"),
        ("billing::invoice::Invoice::fee", "billing::invoice::Invoice::round"),
        ("billing::invoice::Invoice::pay", "billing::Account::debit"),
        ("billing::invoice::Invoice::pay", "billing::invoice::Invoice::total"),
        ("tax::TaxTable::default_table", "tax::TaxTable"),
        # trait default method through `impl Shape for Square`
        ("tax::summary", "tax::Shape::describe"),
        ("util::helpers::shout", "util::helpers::loud"),
        ("report::render", "report::format_line"),
    }
    assert _edges(graph, EdgeKind.LIKELY) == {
        # trait calls with more than one impl: one likely edge per impl
        ("draw", "tax::Square::area"),
        ("draw", "tax::Circle::area"),
        ("tax::Shape::describe", "tax::Square::area"),
        ("tax::Shape::describe", "tax::Circle::area"),
        ("main", "tax::Square::area"),  # untyped loop variable, name shared by impls
        ("main", "tax::Circle::area"),
    }
    assert sorted(item.reason for item in graph.unresolved) == [
        "unknown function mystery()",
        "unknown receiver for Some(1).unwrap()",
        "unknown receiver for make_widget!().spin()",
        "unknown receiver for self.lines.iter().map(|l| l.amount)",
        "unknown receiver for self.lines.iter().map(|l| l.amount).sum()",
        "unknown receiver for shape.as_ref()",
    ]


SNIPPETS = {
    "src/lib.rs": b"""
pub mod shapes {
    pub struct Dot;
    impl Dot {
        pub fn new() -> Self { Dot }
        pub fn ping(&self) {}
    }
    pub fn only_here() {}
}
use self::shapes::Dot as D;
use crate::shapes::{self};
pub use shapes::only_here;
extern crate core;

fn run(input: Option<u8>) {
    let d = D::new();
    d.ping();
    let e = D::default();
    e.missing();
    let unknown = make();
    unknown.ping();
    shapes::only_here();
    shapes::nothing();
    crate::shapes::Dot::new();
    std::mem::drop(1);
    "x".len();
    let f = |x: u8| x;
    f(1);
    (f)(2);
    Some(1);
    input.unwrap_or(0).pong();
    super::up();
    only_here::<u8>();
}

fn make() -> u8 { 0 }
fn make() -> u8 { 1 }
""",
}


def test_paths_aliases_and_fallbacks() -> None:
    graph = _build(SNIPPETS)
    edges = {(e.source, e.target, e.kind) for e in graph.edges}
    assert ("crate::run", "crate::shapes::Dot::new", EdgeKind.SOLID) in edges
    assert ("crate::run", "crate::shapes::Dot::ping", EdgeKind.SOLID) in edges
    assert ("crate::run", "crate::shapes::only_here", EdgeKind.SOLID) in edges
    assert ("crate::run", "crate::make", EdgeKind.SOLID) in edges
    assert ("crate::run", "crate::shapes::Dot::ping", EdgeKind.LIKELY) in edges
    assert graph.symbols["crate::make"].signature == "() → u8 (+1 overloads)"
    reasons = sorted(item.reason for item in graph.unresolved)
    assert "no method missing on crate::shapes::Dot" in reasons
    assert "unknown function shapes::nothing()" in reasons
    assert "unknown function f(1)" in reasons
    assert "unknown receiver for input.unwrap_or(0).pong()" in reasons
    assert not any("only_here" in reason or "up()" in reason for reason in reasons)


def test_rust_diff_end_to_end(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    for rel, data in _files().items():
        if not rel.endswith("broken.rs"):
            target = repo.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    repo.commit("base")
    table = repo.root / "src/tax/mod.rs"
    table.write_bytes(
        table.read_bytes().replace(b"        self.base\n", b"        self.base * 2.0\n")
    )
    assert main(["diff", str(repo.root), "--head", "WORKTREE", "--base", "HEAD"]) == 0
    out = capsys.readouterr().out
    assert '["TaxTable::rate()"]:::changed' in out
    assert '["main()"]' in out
