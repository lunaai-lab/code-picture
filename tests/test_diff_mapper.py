from __future__ import annotations

import textwrap

from codepicture.denylist import build_denylist
from codepicture.diff_mapper import DiffGraph, build_diff_graph, change_status
from codepicture.git import FileHunks
from codepicture.models import ChangeStatus, Edge, EdgeKind, Graph
from codepicture.resolver import build_graph

DENY = build_denylist()

BASE_SOURCE = """
import os

LIMIT = 3


@cached
def decorated():
    return 1


def outer():
    def inner():
        return 2
    return inner()


class Shape:
    sides = 0

    def area(self):
        return 0


def caller():
    return removed()


def removed():
    return 1
"""


def graph_of(files: dict[str, str]) -> Graph:
    return build_graph(
        {path: textwrap.dedent(text).lstrip("\n").encode() for path, text in files.items()},
        exclude=(),
        src_roots=(),
        denylist=DENY,
    )


def _status(
    base: dict[str, str],
    head: dict[str, str],
    hunks: dict[str, FileHunks],
    added: set[str] | None = None,
) -> dict[str, ChangeStatus]:
    changed = set(hunks)
    return change_status(graph_of(base), graph_of(head), changed, hunks, added or set())


def test_line_mapping_rules() -> None:
    files = {"m.py": BASE_SOURCE}
    # Lines (1-based, after dedent): 1 import, 3 LIMIT, 6 decorator, 13 nested function,
    # 18 class body, 21 method, 23 blank between defs.
    hunks = {"m.py": FileHunks(old={6, 13}, new={1, 3, 18, 21, 23})}
    status = _status(files, files, hunks)
    assert status == {
        "m.<module>": ChangeStatus.CHANGED,
        "m.decorated": ChangeStatus.CHANGED,
        "m.outer": ChangeStatus.CHANGED,
        "m.Shape": ChangeStatus.CHANGED,
        "m.Shape.area": ChangeStatus.CHANGED,
    }


def test_added_and_deleted_functions() -> None:
    head_source = BASE_SOURCE.replace(
        "def removed():\n    return 1\n", "def fresh():\n    return 1\n"
    ).replace("return removed()", "return fresh()")
    hunks = {"m.py": FileHunks(old={25, 28, 29}, new={25, 28, 29})}
    status = _status({"m.py": BASE_SOURCE}, {"m.py": head_source}, hunks)
    assert status["m.removed"] is ChangeStatus.DELETED
    assert status["m.fresh"] is ChangeStatus.ADDED
    assert status["m.caller"] is ChangeStatus.CHANGED


def test_new_deleted_untracked_and_skipped_files() -> None:
    base = {"old.py": "def gone():\n    return 1\n", "bad.py": "def ok():\n    return 1\n"}
    head = {
        "new.py": "import os\n\ndef born():\n    return 1\n",
        "loose.py": "def draft():\n    return 1\n",
        "bad.py": "def ok(:\n",
    }
    hunks = {
        "old.py": FileHunks(old={1, 2}),
        "new.py": FileHunks(new={1, 2, 3, 4}),
        "bad.py": FileHunks(old={1}, new={1}),
    }
    status = _status(base, head, hunks, added={"loose.py"})
    assert status == {
        "old.gone": ChangeStatus.DELETED,
        "new.<module>": ChangeStatus.ADDED,
        "new.born": ChangeStatus.ADDED,
        "loose.draft": ChangeStatus.ADDED,
    }


def _diff(base: dict[str, str], head: dict[str, str], hunks: dict[str, FileHunks]) -> DiffGraph:
    return build_diff_graph(graph_of(base), graph_of(head), set(hunks), hunks, set(), DENY)


def test_deleted_function_keeps_its_callers() -> None:
    base = {
        "a.py": "def helper():\n    return 1\n\ndef user():\n    return helper()\n",
        "b.py": "from a import helper\n\ndef other():\n    return helper()\n",
    }
    head = {
        "a.py": "def user():\n    return 2\n",
        "b.py": base["b.py"],
    }
    result = _diff(base, head, {"a.py": FileHunks(old={1, 2, 3, 5}, new={2})})
    assert result.status["a.helper"] is ChangeStatus.DELETED
    assert Edge("b.other", "a.helper", EdgeKind.SOLID) in result.graph.edges
    assert Edge("a.user", "a.helper", EdgeKind.SOLID) in result.graph.edges
    assert result.graph.symbols["a.helper"].path == "a.py"


def test_unresolved_scoping_and_skipped() -> None:
    base = {
        "store.py": """
            class Store:
                def save(self):
                    return 1

            class Cache:
                def save(self):
                    return 2

                def get(self):
                    return 3
            """,
        "old.py": "def legacy(x):\n    return x.save()\n",
        "use.py": "def far(x):\n    x.save()\n    x.get()\n    return 1\n",
        "broken.py": "x = 1\n",
    }
    head = {
        "store.py": base["store.py"]
        .replace("return 1", "return 10")
        .replace("return 3", "return 30"),
        "use.py": base["use.py"],
        "new.py": "def fresh(x):\n    return x.save()\n",
        "broken.py": "x = (\n",
    }
    hunks = {
        "store.py": FileHunks(old={3, 10}, new={3, 10}),
        "old.py": FileHunks(old={1, 2}),
        "new.py": FileHunks(new={1, 2}),
        "broken.py": FileHunks(old={1}, new={1}),
    }
    result = _diff(base, head, hunks)
    assert result.status["store.Store.save"] is ChangeStatus.CHANGED
    assert result.status["store.Cache.get"] is ChangeStatus.CHANGED
    assert result.unresolved.outgoing == 2  # fresh (head) and legacy (base)
    assert result.unresolved.potential_callers == 1  # far's x.save(); x.get() is denylisted
    assert result.unresolved.describe() == "3 calls unresolved (2 outgoing, 1 potential callers)"
    assert len(result.unresolved.examples) == 3
    assert result.skipped == ["broken.py"]
