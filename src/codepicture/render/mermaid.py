"""Deterministic Mermaid flowchart text for a `View`."""

from __future__ import annotations

from codepicture.models import ChangeStatus, EdgeKind, View, ViewEdge

CLASS_DEFS = {
    "added": "fill:#d9f7be,stroke:#389e0d,color:#135200",
    "changed": "fill:#fff1b8,stroke:#d48806,color:#613400",
    "deleted": "fill:#ffccc7,stroke:#cf1322,color:#820014,stroke-dasharray:4 3",
    "collapsed": "fill:#f0f0f0,stroke:#8c8c8c,color:#262626,stroke-dasharray:2 2",
}
_ARROWS = {
    EdgeKind.SOLID: "-->",
    EdgeKind.LIKELY: "-. likely .->",
    EdgeKind.IMPORT: "-. import .->",
}


def escape_label(text: str) -> str:
    """Make text safe inside a quoted Mermaid label."""
    return (
        text.replace("#", "#35;")
        .replace('"', "#quot;")
        .replace("<", "#lt;")
        .replace(">", "#gt;")
        .replace("\n", " ")
    )


def _comment(text: str) -> str:
    return "%% " + text.replace("\n", " ")


LABEL_WIDTH = 40
_LABELLED = {EdgeKind.SOLID: ("-->", ""), EdgeKind.LIKELY: ("-.->", "likely")}


def _clip(text: str) -> str:
    return text if len(text) <= LABEL_WIDTH else text[: LABEL_WIDTH - 3] + "..."


def _edge(source: str, target: str, edge: ViewEdge, labels: bool) -> str:
    if labels and edge.label and edge.kind in _LABELLED:
        arrow, prefix = _LABELLED[edge.kind]
        lines = [prefix] if prefix else []
        lines += [escape_label(_clip(line)) for line in edge.label]
        return f'  {source} {arrow}|"{"<br>".join(lines)}"| {target}'
    return f"  {source} {_ARROWS[edge.kind]} {target}"


def render_mermaid(
    view: View, style: str = "clean", *, comments: bool = True, labels: bool = True
) -> str:
    lines: list[str] = []
    if style == "sketch":
        lines += ["---", "config:", "  look: handDrawn", "---"]
    if comments:
        lines.append(_comment(f"codepicture {view.kind}: {view.title}"))
        lines += [_comment(line) for line in view.footer_lines()]
    lines.append("flowchart LR")
    if not view.nodes:
        lines.append(f'  empty["{escape_label(view.empty_message or "Nothing to draw.")}"]')
        return "\n".join(lines) + "\n"

    ids = {node.id: f"n{index}" for index, node in enumerate(view.nodes)}
    groups: dict[str, list[str]] = {}
    for node in view.nodes:
        label = escape_label(node.label)
        if node.collapsed:
            shape = f'(["{label}"]):::collapsed'
        elif node.status is ChangeStatus.UNCHANGED:
            shape = f'["{label}"]'
        else:
            shape = f'["{label}"]:::{node.status.value}'
        groups.setdefault(node.group, []).append(f"{ids[node.id]}{shape}")
    for index, (group, members) in enumerate(sorted(groups.items())):
        if group:
            lines.append(f'  subgraph g{index}["{escape_label(group)}"]')
            lines += [f"    {member}" for member in members]
            lines.append("  end")
        else:
            lines += [f"  {member}" for member in members]
    for edge in view.edges:
        lines.append(_edge(ids[edge.source], ids[edge.target], edge, labels))
    used = {node.status.value for node in view.nodes if not node.collapsed}
    if any(node.collapsed for node in view.nodes):
        used.add("collapsed")
    for name, css in CLASS_DEFS.items():
        if name in used:
            lines.append(f"  classDef {name} {css}")
    return "\n".join(lines) + "\n"
