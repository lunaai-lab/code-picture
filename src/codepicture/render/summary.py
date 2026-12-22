"""Plain-text impact summary of a diff `View`: what changed and what it touches.

The `/code-picture` command and the CLI's stderr report use it, so an agent or a person can
say "what changed and what it affects" without reading the Mermaid.
"""

from __future__ import annotations

from collections.abc import Callable

from codepicture.models import ChangeStatus, View
from codepicture.textsafe import clean_name

_LIMIT = 8


def _name(label: str, group: str, sid: str = "") -> str:
    """Fully qualified name: the symbol id when known (`com.acme.Invoice.total()`)."""
    if label == "module-level code":
        return f"{group} (module-level code)"
    if sid:
        return f"{sid}()" if label.endswith("()") else sid
    if label.startswith(f"{group}."):
        return label
    return f"{group}.{label}"


def _join(quote: Callable[[str], str], names: list[str]) -> str:
    shown = ", ".join(quote(name) for name in names[:_LIMIT])
    extra = len(names) - _LIMIT
    return f"{shown}, and {extra} more" if extra > 0 else shown


def impact_lines(view: View, quote: Callable[[str], str] = clean_name) -> list[str]:
    """Changed, affected-caller and callee lines for a diff view; empty for a map.

    `quote` makes repository text safe for the output format.
    """
    if view.kind != "diff":
        return []
    if view.empty_message:
        return [view.empty_message]
    entries = [
        (_name(node.label, node.group, node.id), node.status, node.role)
        for node in view.nodes
        if not node.collapsed
    ]
    entries += [
        (_name(row.label, row.group, row.id), row.status, row.role) for row in view.overflow
    ]
    by_status: dict[ChangeStatus, list[str]] = {}
    callers: list[str] = []
    callees: list[str] = []
    for name, status, role in sorted(entries):
        if role == "changed":
            by_status.setdefault(status, []).append(name)
        elif role == "caller":
            callers.append(name)
        elif role == "callee":
            callees.append(name)
    lines = [
        f"{status.value.capitalize()} ({len(names)}): {_join(quote, names)}"
        for status in (ChangeStatus.CHANGED, ChangeStatus.ADDED, ChangeStatus.DELETED)
        if (names := by_status.get(status))
    ]
    if callers:
        lines.append(f"Affected callers ({len(callers)}): {_join(quote, callers)}")
    if callees:
        lines.append(f"Calls into ({len(callees)}): {_join(quote, callees)}")
    broken = _unchanged_callers_of_deleted(view)
    if broken:
        lines.append(f"Unchanged callers of deleted code ({len(broken)}): {_join(quote, broken)}")
    return lines


def _unchanged_callers_of_deleted(view: View) -> list[str]:
    """`caller() -> deleted()` pairs where the caller's code did not change.

    Edges to deleted code come from base, so a changed caller may already have dropped the
    call. An unchanged caller has not: it is likely to break.
    """
    nodes = {node.id: node for node in view.nodes if not node.collapsed}
    pairs: set[str] = set()
    for edge in view.edges:
        source, target = nodes.get(edge.source), nodes.get(edge.target)
        if (
            source is not None
            and target is not None
            and source.status is ChangeStatus.UNCHANGED
            and target.status is ChangeStatus.DELETED
        ):
            pairs.add(
                f"{_name(source.label, source.group, source.id)} -> "
                f"{_name(target.label, target.group, target.id)}"
            )
    return sorted(pairs)
