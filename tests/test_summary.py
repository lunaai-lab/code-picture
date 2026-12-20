"""Plain-text impact summary used by the CLI report and /code-picture."""

from __future__ import annotations

from codepicture.models import ChangeStatus, EdgeKind, OverflowRow, View, ViewEdge, ViewNode
from codepicture.render.summary import impact_lines


def test_map_has_no_impact_lines() -> None:
    assert impact_lines(View(kind="map", title="t")) == []


def test_empty_diff_says_so() -> None:
    view = View(kind="diff", title="t", empty_message="No Python functions changed.")
    assert impact_lines(view) == ["No Python functions changed."]


def test_groups_by_status_and_role_including_overflow() -> None:
    view = View(
        kind="diff",
        title="t",
        nodes=[
            ViewNode("a.f", "f()", "a", ChangeStatus.ADDED, role="changed"),
            ViewNode("a.<module>", "module-level code", "a", ChangeStatus.CHANGED, role="changed"),
            ViewNode("b.g", "g()", "b", role="callee"),
            ViewNode("box:c", "+12 more", "c", collapsed=12),
        ],
        overflow=[
            OverflowRow(f"c.caller{i}()", "c", ChangeStatus.UNCHANGED, "caller") for i in range(10)
        ]
        + [OverflowRow("c.gone()", "c", ChangeStatus.DELETED, "changed")],
    )
    lines = impact_lines(view)
    assert lines[0] == "Changed (1): a (module-level code)"
    assert lines[1] == "Added (1): a.f()"
    assert lines[2] == "Deleted (1): c.gone()"
    assert lines[3].startswith("Affected callers (10): c.caller0(), c.caller1(),")
    assert lines[3].endswith(", and 2 more")
    assert lines[4] == "Calls into (1): b.g()"
    assert len(lines) == 5


def test_unchanged_callers_of_deleted_code_are_flagged() -> None:
    view = View(
        kind="diff",
        title="t",
        nodes=[
            ViewNode("a.old", "old()", "a", ChangeStatus.DELETED, role="changed"),
            ViewNode("b.keep", "keep()", "b", role="caller"),
            ViewNode("b.fixed", "fixed()", "b", ChangeStatus.CHANGED, role="changed"),
            ViewNode("box:c", "+1 more", "c", collapsed=1),
        ],
        edges=[
            ViewEdge("b.keep", "a.old", EdgeKind.SOLID),
            ViewEdge("b.fixed", "a.old", EdgeKind.SOLID),
            ViewEdge("box:c", "a.old", EdgeKind.SOLID),
        ],
    )
    assert impact_lines(view)[-1] == "Unchanged callers of deleted code (1): b.keep() -> a.old()"
