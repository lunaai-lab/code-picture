"""Map changed lines to functions and merge base and head into one diff graph.

Added and changed code comes from head; deleted code comes from base, together with the
base edges that touch it, so callers of a deleted function stay visible.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from codepicture.git import FileHunks
from codepicture.models import (
    ChangeStatus,
    Edge,
    Graph,
    ModuleInfo,
    ReceiverKind,
    SymbolKind,
    Unresolved,
    UnresolvedStats,
)

_MAX_EXAMPLES = 50


@dataclass
class DiffGraph:
    graph: Graph
    status: dict[str, ChangeStatus] = field(default_factory=dict)
    unresolved: UnresolvedStats = field(default_factory=UnresolvedStats)
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _by_path(graph: Graph) -> dict[str, ModuleInfo]:
    return {info.path: info for info in graph.modules.values()}


def change_status(
    base: Graph,
    head: Graph,
    changed_paths: set[str],
    hunks: dict[str, FileHunks],
    whole_file_added: set[str],
) -> dict[str, ChangeStatus]:
    """Status of every symbol touched by the diff. Untouched symbols are left out."""
    base_files = _by_path(base)
    head_files = _by_path(head)
    skipped = set(base.skipped) | set(head.skipped)
    touched_head: set[str] = set()
    touched_base: set[str] = set()
    for path in sorted(changed_paths | whole_file_added):
        if path in skipped:
            continue  # reported in the footer; never guess what changed inside
        old = base_files.get(path)
        new = head_files.get(path)
        file_hunks = hunks.get(path, FileHunks())
        if new is not None:
            if path in whole_file_added or old is None:
                touched_head.update(new.symbols)
            touched_head.update(new.owner_of(line) for line in file_hunks.new)
            touched_head.update(sid for sid in new.symbols if sid not in base.symbols)
        if old is not None:
            if new is None:
                touched_base.update(old.symbols)
            touched_base.update(old.owner_of(line) for line in file_hunks.old)
            touched_base.update(sid for sid in old.symbols if sid not in head.symbols)
    status: dict[str, ChangeStatus] = {}
    for sid in sorted(touched_head - {""}):
        status[sid] = ChangeStatus.CHANGED if sid in base.symbols else ChangeStatus.ADDED
    for sid in sorted(touched_base - {""}):
        if sid not in head.symbols:
            status[sid] = ChangeStatus.DELETED
        else:
            status.setdefault(sid, ChangeStatus.CHANGED)
    return status


def _unresolved_stats(
    base: Graph, head: Graph, status: dict[str, ChangeStatus], denylist: frozenset[str]
) -> UnresolvedStats:
    outgoing: list[Unresolved] = []
    for item in head.unresolved:
        if status.get(item.call.caller) in (ChangeStatus.ADDED, ChangeStatus.CHANGED):
            outgoing.append(item)
    for item in base.unresolved:
        if status.get(item.call.caller) is ChangeStatus.DELETED:
            outgoing.append(item)
    merged = {**head.symbols, **base.symbols}
    changed_methods = {
        merged[sid].name
        for sid in status
        if merged[sid].kind is SymbolKind.METHOD
        and not merged[sid].name.startswith("__")
        and merged[sid].name not in denylist
    }
    name_matched = (ReceiverKind.DOTTED, ReceiverKind.SELF, ReceiverKind.CHAIN)
    potential = [
        item
        for item in head.unresolved
        if item.call.caller not in status
        and item.call.receiver in name_matched
        and item.call.method in changed_methods
    ]
    examples = tuple((outgoing + potential)[:_MAX_EXAMPLES])
    return UnresolvedStats(len(outgoing), len(potential), examples)


def build_diff_graph(
    base: Graph,
    head: Graph,
    changed_paths: set[str],
    hunks: dict[str, FileHunks],
    whole_file_added: set[str],
    denylist: frozenset[str],
) -> DiffGraph:
    status = change_status(base, head, changed_paths, hunks, whole_file_added)
    deleted = {sid for sid, value in status.items() if value is ChangeStatus.DELETED}
    merged = Graph(
        modules=dict(head.modules),
        symbols=dict(head.symbols),
        edges=dict(head.edges),
        edge_args=dict(head.edge_args),
    )
    for sid in deleted:
        merged.symbols[sid] = base.symbols[sid]
    merged.external = list(head.external) + [use for use in base.external if use.caller in deleted]
    for edge, count in base.edges.items():
        if (edge.source in deleted or edge.target in deleted) and (
            edge.source in merged.symbols and edge.target in merged.symbols
        ):
            key = Edge(edge.source, edge.target, edge.kind)
            merged.edges[key] = max(merged.edges.get(key, 0), count)
            merged.edge_args.setdefault(key, base.edge_args.get(edge, []))
    skipped = sorted(set(head.skipped) | (set(base.skipped) & changed_paths))
    return DiffGraph(
        graph=merged,
        status=status,
        unresolved=_unresolved_stats(base, head, status, denylist),
        skipped=skipped,
        notes=list(head.notes),
    )
