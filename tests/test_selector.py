from __future__ import annotations

import textwrap

from codepicture.denylist import build_denylist
from codepicture.diff_mapper import DiffGraph
from codepicture.models import ChangeStatus, EdgeKind, Graph, ViewEdge
from codepicture.resolver import build_graph
from codepicture.selector import select_diff, select_map

DENY = build_denylist()


def graph_of(files: dict[str, str]) -> Graph:
    return build_graph(
        {path: textwrap.dedent(text).lstrip("\n").encode() for path, text in files.items()},
        exclude=(),
        src_roots=(),
        denylist=DENY,
    )


CHAIN = {
    "core.py": """
        def target():
            return leaf()

        def leaf():
            return deeper()

        def deeper():
            return 1
        """,
    "api.py": """
        from core import target

        def view():
            return target()

        def outer_view():
            return view()
        """,
    "jobs.py": """
        from core import target

        class Worker:
            def run(self):
                return target()

            def ping(self):
                return 1

        def schedule(w):
            w.ping()
            return target()
        """,
}


def _diff(status: dict[str, ChangeStatus]) -> DiffGraph:
    return DiffGraph(graph=graph_of(CHAIN), status=status)


def test_empty_diff() -> None:
    view = select_diff(DiffGraph(graph=Graph()), max_nodes=40, depth=1, title="t")
    assert view.nodes == []
    assert view.empty_message == "No Python functions changed."


def test_depth_controls_hops() -> None:
    changed = {"core.target": ChangeStatus.CHANGED}
    zero = select_diff(_diff(changed), max_nodes=40, depth=0, title="t")
    assert [node.id for node in zero.nodes] == ["core.target"]
    one = select_diff(_diff(changed), max_nodes=40, depth=1, title="t")
    assert {node.id for node in one.nodes} == {
        "core.target",
        "core.leaf",
        "api.view",
        "jobs.Worker.run",
        "jobs.schedule",
    }
    two = select_diff(_diff(changed), max_nodes=40, depth=2, title="t")
    assert {"api.outer_view", "core.deeper"} <= {node.id for node in two.nodes}
    target = next(node for node in one.nodes if node.id == "core.target")
    assert target.label == "target()"
    assert target.group == "core"
    assert target.status is ChangeStatus.CHANGED
    assert target.title == "core.py:1"
    edge = next(e for e in one.edges if (e.source, e.target) == ("api.view", "core.target"))
    assert edge.kind is EdgeKind.SOLID
    assert edge.label == ("no args", "() → ~leaf()")


def test_cap_keeps_changed_then_callers_then_callees() -> None:
    changed = {"core.target": ChangeStatus.CHANGED}
    view = select_diff(_diff(changed), max_nodes=3, depth=1, title="t")
    kept = [node.id for node in view.nodes if not node.collapsed]
    assert kept == ["api.view", "core.target", "jobs.Worker.run"]
    boxes = {node.id: node for node in view.nodes if node.collapsed}
    assert boxes["box:core"].label == "+1 more"
    assert boxes["box:jobs"].collapsed == 1
    assert sorted((row.label, row.role) for row in view.overflow) == [
        ("leaf()", "callee"),
        ("schedule()", "caller"),
    ]
    assert ViewEdge("core.target", "box:core", EdgeKind.SOLID) in view.edges  # no label
    assert ViewEdge("box:jobs", "core.target", EdgeKind.SOLID) in view.edges
    assert "1" not in view.footer_lines()[0]
    assert view.footer_lines()[-1] == "2 nodes collapsed past the node cap"


def test_solid_edge_wins_when_collapsing() -> None:
    changed = {"jobs.Worker.ping": ChangeStatus.CHANGED, "core.target": ChangeStatus.CHANGED}
    view = select_diff(_diff(changed), max_nodes=2, depth=1, title="t")
    assert ViewEdge("box:jobs", "core.target", EdgeKind.SOLID) in view.edges
    assert any(row.role == "caller" for row in view.overflow)


def test_map_edges_and_labels() -> None:
    graph = graph_of(
        {
            "pkg/__init__.py": "",
            "pkg/a.py": "from pkg.b import f, CONST\n\ndef g(x):\n    x.unique_m()\n    return f()\n",
            "pkg/b.py": "CONST = 1\n\ndef f():\n    return 1\n",
            "pkg/c.py": "from pkg.b import CONST\n\nclass C:\n    def unique_m(self):\n        return CONST\n",
            "main.py": "from pkg.a import g\n\ng(1)\n",
        }
    )
    view = select_map(graph, max_nodes=40, title="map")
    labels = {node.id: (node.label, node.group) for node in view.nodes}
    assert labels["pkg.a"] == ("a", "pkg")
    assert labels["main"] == ("main", "")
    assert ViewEdge("pkg.a", "pkg.b", EdgeKind.SOLID) in view.edges
    assert ViewEdge("pkg.a", "pkg.c", EdgeKind.LIKELY) in view.edges
    assert ViewEdge("pkg.c", "pkg.b", EdgeKind.IMPORT) in view.edges
    assert ViewEdge("main", "pkg.a", EdgeKind.SOLID) in view.edges
    assert view.footer_lines()[0] == "0 calls unresolved repo-wide"


def test_map_collapses_packages() -> None:
    files = {f"big/sub/m{i}.py": f"def f{i}():\n    return {i}\n" for i in range(4)}
    files.update({f"big/n{i}.py": "x = 1\n" for i in range(3)})
    files.update({"top.py": "def t():\n    return 1\n", "big/__init__.py": ""})
    view = select_map(graph_of(files), max_nodes=6, title="map")
    ids = {node.id for node in view.nodes}
    assert "pkg:big.sub" in ids
    box = next(node for node in view.nodes if node.id == "pkg:big.sub")
    assert box.label == "big/sub/* (4 modules)"
    assert box.group == "big"
    assert len(ids) == 6
    tighter = select_map(graph_of(files), max_nodes=2, title="map")
    assert {node.id for node in tighter.nodes} == {"pkg:big", "top"}
    assert len(tighter.overflow) == 8
    assert tighter.overflow[0].group == "big/* (8 modules)"


def test_map_cannot_collapse_flat_modules() -> None:
    files = {f"m{i}.py": "x = 1\n" for i in range(4)}
    view = select_map(graph_of(files), max_nodes=2, title="map")
    assert len(view.nodes) == 4


def test_map_empty_and_unresolved_label() -> None:
    view = select_map(Graph(), max_nodes=5, title="map")
    assert view.empty_message == "No Python modules found."
    one = select_map(graph_of({"a.py": "def f(cb):\n    return cb()\n"}), max_nodes=5, title="m")
    assert one.footer_lines()[0] == "1 call unresolved repo-wide"


def test_edge_label_counts_extra_calls() -> None:
    graph = graph_of(
        {
            "m.py": """
                def callee(a):
                    return a

                def one(x):
                    return callee(x)

                def two(x):
                    callee(x)
                    callee(x + 1)
                    return callee(x + 2)
                """
        }
    )
    view = select_diff(
        DiffGraph(graph=graph, status={"m.callee": ChangeStatus.CHANGED}),
        max_nodes=40,
        depth=1,
        title="t",
    )
    labels = {(e.source, e.target): e.label for e in view.edges}
    assert labels[("m.one", "m.callee")] == ("x", "(a) → ~a")
    assert labels[("m.two", "m.callee")] == ("x (+2 more calls)", "(a) → ~a")
