"""Pick what to draw: hop expansion, the node cap, and collapsing into boxes."""

from __future__ import annotations

import posixpath
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from codepicture.diff_mapper import DiffGraph
from codepicture.external import ORDER
from codepicture.models import (
    MODULE_LEVEL_NAME,
    ChangeStatus,
    Edge,
    EdgeKind,
    ExternalRow,
    Graph,
    OverflowRow,
    UnresolvedStats,
    View,
    ViewEdge,
    ViewNode,
)

_ROLE_ORDER = {"changed": 0, "caller": 1, "callee": 2}
_EDGE_RANK = {EdgeKind.SOLID: 0, EdgeKind.LIKELY: 1, EdgeKind.IMPORT: 2}


@dataclass
class _Reach:
    role: str
    hops: int
    likely: bool


def _strongest(a: EdgeKind, b: EdgeKind) -> EdgeKind:
    return a if _EDGE_RANK[a] <= _EDGE_RANK[b] else b


def _expand(dg: DiffGraph, depth: int) -> dict[str, _Reach]:
    incoming: dict[str, list[tuple[str, EdgeKind]]] = {}
    outgoing: dict[str, list[tuple[str, EdgeKind]]] = {}
    for edge in sorted(dg.graph.edges, key=lambda e: (e.source, e.target, e.kind)):
        incoming.setdefault(edge.target, []).append((edge.source, edge.kind))
        outgoing.setdefault(edge.source, []).append((edge.target, edge.kind))
    reach = {sid: _Reach("changed", 0, False) for sid in sorted(dg.status)}
    queue = deque(reach)
    while queue:
        node = queue.popleft()
        current = reach[node]
        if current.hops >= depth:
            continue
        for neighbours, role in ((incoming, "caller"), (outgoing, "callee")):
            for other, kind in neighbours.get(node, []):
                if other in reach:
                    continue
                reach[other] = _Reach(role, current.hops + 1, kind is EdgeKind.LIKELY)
                queue.append(other)
    return reach


def _attach_external(view: View, graph: Graph, unit_of: Callable[[str], str | None]) -> None:
    """Mark view nodes with the external interactions of the symbols they stand for."""
    per_unit: dict[str, dict[str, list[str]]] = {}
    for use in sorted(
        graph.external, key=lambda u: (ORDER[u.category], u.caller, u.line, u.detail)
    ):
        symbol = graph.symbols.get(use.caller)
        unit = unit_of(use.caller) if symbol is not None else None
        if symbol is None or unit is None:
            continue
        details = per_unit.setdefault(unit, {}).setdefault(use.category, [])
        if use.detail not in details:
            details.append(use.detail)
        node = (
            f"{symbol.module} (module-level code)"
            if symbol.qualname == MODULE_LEVEL_NAME
            else f"{symbol.module}.{symbol.label}"
        )
        view.external.append(
            ExternalRow(use.category, node, use.detail, use.text, f"{symbol.path}:{use.line}")
        )
    view.nodes = [
        replace(
            node,
            external=tuple(
                (category, tuple(details))
                for category, details in sorted(
                    per_unit[node.id].items(), key=lambda item: ORDER[item[0]]
                )
            ),
        )
        if node.id in per_unit
        else node
        for node in view.nodes
    ]


def select_diff(
    dg: DiffGraph, *, max_nodes: int, depth: int, title: str, external: bool = True
) -> View:
    graph = dg.graph
    view = View(
        kind="diff",
        title=title,
        unresolved=dg.unresolved,
        skipped=list(dg.skipped),
        notes=list(dg.notes),
    )
    if not dg.status:
        view.empty_message = "No functions changed."
        return view
    reach = _expand(dg, depth)
    degree = dict.fromkeys(reach, 0)
    for edge in graph.edges:
        if edge.source in reach and edge.target in reach:
            degree[edge.source] += 1
            degree[edge.target] += 1
    ranked = sorted(
        reach,
        key=lambda sid: (
            _ROLE_ORDER[reach[sid].role],
            reach[sid].hops,
            reach[sid].likely,
            -degree[sid],
            sid,
        ),
    )
    kept = set(ranked[:max_nodes])
    unit: dict[str, str] = {}
    hidden: dict[str, int] = {}
    for sid in ranked:
        module = graph.symbols[sid].module
        if sid in kept:
            unit[sid] = sid
        else:
            unit[sid] = f"box:{module}"
            hidden[module] = hidden.get(module, 0) + 1
            symbol = graph.symbols[sid]
            view.overflow.append(
                OverflowRow(
                    symbol.label,
                    module,
                    dg.status.get(sid, ChangeStatus.UNCHANGED),
                    reach[sid].role,
                    sid,
                )
            )
    for sid in sorted(kept):
        symbol = graph.symbols[sid]
        view.nodes.append(
            ViewNode(
                id=sid,
                label=symbol.label.removeprefix(f"{symbol.module}."),
                group=symbol.module,
                status=dg.status.get(sid, ChangeStatus.UNCHANGED),
                title=f"{symbol.path}:{symbol.start_line}",
                role=reach[sid].role,
            )
        )
    for module, count in sorted(hidden.items()):
        view.nodes.append(
            ViewNode(id=f"box:{module}", label=f"+{count} more", group=module, collapsed=count)
        )
    view.edges = [
        replace(edge, label=_edge_label(graph, edge.source, edge.target))
        if edge.source in kept and edge.target in kept
        else edge
        for edge in _aggregate(
            (unit[edge.source], unit[edge.target], edge.kind)
            for edge in graph.edges
            if edge.source in unit and edge.target in unit
        )
    ]
    if external:
        _attach_external(view, graph, unit.get)
    return view


def _edge_label(graph: Graph, source: str, target: str) -> tuple[str, ...]:
    """Call-site arguments (first call, plus a count of the others) and the callee signature."""
    calls = sorted(
        call for kind in EdgeKind for call in graph.edge_args.get(Edge(source, target, kind), [])
    )
    if not calls:
        return ()
    first = calls[0][1] or "no args"
    if len(calls) > 1:
        extra = len(calls) - 1
        first += f" (+{extra} more {'call' if extra == 1 else 'calls'})"
    signature = graph.symbols[target].signature
    return (first, signature) if signature else (first,)


def _aggregate(edges: Iterable[tuple[str, str, EdgeKind]]) -> list[ViewEdge]:
    best: dict[tuple[str, str], EdgeKind] = {}
    for source, target, kind in edges:
        if source == target:
            continue
        key = (source, target)
        best[key] = _strongest(best[key], kind) if key in best else kind
    return [ViewEdge(s, t, k) for (s, t), k in sorted(best.items())]


def _parent(module: str) -> str:
    return module.rsplit(".", 1)[0] if "." in module else ""


def select_map(graph: Graph, *, max_nodes: int, title: str, external: bool = True) -> View:
    modules = sorted(graph.modules)
    view = View(
        kind="map",
        title=title,
        unresolved=UnresolvedStats(outgoing=len(graph.unresolved)),
        skipped=list(graph.skipped),
        notes=list(graph.notes),
    )
    count = len(graph.unresolved)
    view.unresolved_label = f"{count} {'call' if count == 1 else 'calls'} unresolved repo-wide"
    if not modules:
        view.empty_message = "No source files found."
        return view
    unit = {module: module for module in modules}
    candidates: set[str] = set()
    for module in modules:
        parts = module.split(".")
        candidates.update(".".join(parts[:cut]) for cut in range(1, len(parts)))
    boxes: dict[str, int] = {}

    def members(prefix: str) -> list[str]:
        return [m for m in modules if m == prefix or m.startswith(prefix + ".")]

    while len(set(unit.values())) > max_nodes:
        options = [p for p in candidates if len({unit[m] for m in members(p)}) > 1]
        if not options:
            break
        prefix = max(options, key=lambda p: (p.count("."), len(members(p)), p))
        candidates.discard(prefix)
        box = f"pkg:{prefix}"
        for module in members(prefix):
            old = unit[module]
            if old.startswith("pkg:"):
                boxes.pop(old[4:], None)
            unit[module] = box
        boxes[prefix] = len(members(prefix))
    for prefix, size in sorted(boxes.items()):
        folders = [posixpath.dirname(graph.modules[m].path) for m in members(prefix)]
        label = f"{posixpath.commonpath(folders) or '.'}/* ({size} modules)"
        view.nodes.append(
            ViewNode(id=f"pkg:{prefix}", label=label, group=_parent(prefix), collapsed=size)
        )
        for module in members(prefix):
            view.overflow.append(OverflowRow(module, label, ChangeStatus.UNCHANGED, "module"))
    for module in modules:
        if unit[module] == module:
            info = graph.modules[module]
            group = _parent(module)
            label = module.removeprefix(f"{group}.") if group else module
            view.nodes.append(ViewNode(id=module, label=label, group=group, title=info.path))
    call_pairs: dict[tuple[str, str], EdgeKind] = {}
    for edge in graph.edges:
        src = graph.symbols[edge.source].module
        dst = graph.symbols[edge.target].module
        if src != dst:
            key = (src, dst)
            call_pairs[key] = (
                _strongest(call_pairs[key], edge.kind) if key in call_pairs else edge.kind
            )
    pairs = [(unit[s], unit[t], kind) for (s, t), kind in call_pairs.items()]
    pairs += [
        (unit[s], unit[t], EdgeKind.IMPORT)
        for s, t in graph.module_imports
        if (s, t) not in call_pairs and s in unit and t in unit
    ]
    view.edges = _aggregate(pairs)
    if external:
        _attach_external(view, graph, lambda sid: unit.get(graph.symbols[sid].module))
    return view
