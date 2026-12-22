"""Deterministic Mermaid flowchart text for a `View`."""

from __future__ import annotations

from codepicture.external import CATEGORIES
from codepicture.models import ChangeStatus, EdgeKind, View, ViewEdge, ViewNode
from codepicture.textsafe import clean, clean_name

CLASS_DEFS = {
    "added": "fill:#d9f7be,stroke:#389e0d,color:#135200",
    "changed": "fill:#fff1b8,stroke:#d48806,color:#613400",
    "deleted": "fill:#ffccc7,stroke:#cf1322,color:#820014,stroke-dasharray:4 3",
    "collapsed": "fill:#f0f0f0,stroke:#8c8c8c,color:#262626,stroke-dasharray:2 2",
}
EXTERNAL_CLASS_DEFS = {f"ext_{name}": style.class_def for name, style in CATEGORIES.items()}
_MAX_DETAILS = 3
_ARROWS = {
    EdgeKind.SOLID: "-->",
    EdgeKind.LIKELY: "-. likely .->",
    EdgeKind.IMPORT: "-. import .->",
}


_ENTITIES = str.maketrans(
    {
        "#": "#35;",
        '"': "#quot;",
        "<": "#lt;",
        ">": "#gt;",
        "&": "#amp;",
        "%": "#37;",
        "`": "#96;",
        "\\": "#92;",
    }
)


def escape_label(text: str) -> str:
    """Make text safe inside a quoted Mermaid label: it is only ever shown as text.

    Mermaid gives meaning to directives, Markdown strings, `\\n`, formulas and entities even
    inside quotes, so the characters that start them are written as entity codes.
    """
    return clean(text).translate(_ENTITIES).replace("$$", "#36;#36;")


def _comment(text: str) -> str:
    # A directive works inside a comment too, so `%%` never comes from the text.
    return "%% " + clean(text).replace("%%", "% %")


LABEL_WIDTH = 40
_LABELLED = {EdgeKind.SOLID: ("-->", ""), EdgeKind.LIKELY: ("-.->", "likely")}


def _clip(text: str) -> str:
    text = clean(text)
    return text if len(text) <= LABEL_WIDTH else text[: LABEL_WIDTH - 3] + "..."


def _edge(source: str, target: str, edge: ViewEdge, labels: bool) -> str:
    if labels and edge.label and edge.kind in _LABELLED:
        arrow, prefix = _LABELLED[edge.kind]
        lines = [prefix] if prefix else []
        lines += [escape_label(_clip(line)) for line in edge.label]
        return f'  {source} {arrow}|"{"<br>".join(lines)}"| {target}'
    return f"  {source} {_ARROWS[edge.kind]} {target}"


def node_text(node: ViewNode) -> str:
    """The node label with its external-interaction icons in front."""
    icons = " ".join(CATEGORIES[category].icon for category in node.categories)
    return f"{icons} {node.label}" if icons else node.label


def _details_label(details: tuple[str, ...]) -> str:
    shown = [escape_label(_clip(detail)) for detail in details[:_MAX_DETAILS]]
    if len(details) > _MAX_DETAILS:
        shown.append(f"+{len(details) - _MAX_DETAILS} more")
    return "<br>".join(shown)


def _external_lines(view: View, ids: dict[str, str], labels: bool) -> tuple[list[str], list[str]]:
    """Category nodes (one subgraph) and the links into them, plus their linkStyle lines."""
    used = [name for name in CATEGORIES if any(name in n.categories for n in view.nodes)]
    if not used:
        return [], []
    lines = ['  subgraph ext["External interactions"]']
    for name in used:
        style = CATEGORIES[name]
        lines.append(f'    x_{name}{{{{"{style.icon} {style.title}"}}}}:::ext_{name}')
    lines.append("  end")
    styles: list[str] = []
    index = len(view.edges)
    by_category: dict[str, list[int]] = {}
    for node in view.nodes:
        for category, details in node.external:
            text = _details_label(details) if labels else ""
            arrow = f'==>|"{text}"|' if text else "==>"
            lines.append(f"  {ids[node.id]} {arrow} x_{category}")
            by_category.setdefault(category, []).append(index)
            index += 1
    for name in used:
        stroke = CATEGORIES[name].stroke
        links = ",".join(str(i) for i in by_category[name])
        styles.append(f"  linkStyle {links} stroke:{stroke},stroke-width:2px,color:{stroke}")
    return lines, styles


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
        label = escape_label(clean_name(node_text(node)))
        if node.collapsed:
            shape = f'(["{label}"]):::collapsed'
        elif node.status is ChangeStatus.UNCHANGED:
            shape = f'["{label}"]'
        else:
            shape = f'["{label}"]:::{node.status.value}'
        groups.setdefault(node.group, []).append(f"{ids[node.id]}{shape}")
    for index, (group, members) in enumerate(sorted(groups.items())):
        if group:
            lines.append(f'  subgraph g{index}["{escape_label(clean_name(group))}"]')
            lines += [f"    {member}" for member in members]
            lines.append("  end")
        else:
            lines += [f"  {member}" for member in members]
    for edge in view.edges:
        lines.append(_edge(ids[edge.source], ids[edge.target], edge, labels))
    external, link_styles = _external_lines(view, ids, labels)
    lines += external
    used = {node.status.value for node in view.nodes if not node.collapsed}
    if any(node.collapsed for node in view.nodes):
        used.add("collapsed")
    used.update(f"ext_{category}" for node in view.nodes for category in node.categories)
    for name, css in {**CLASS_DEFS, **EXTERNAL_CLASS_DEFS}.items():
        if name in used:
            lines.append(f"  classDef {name} {css}")
    lines += link_styles
    return "\n".join(lines) + "\n"
