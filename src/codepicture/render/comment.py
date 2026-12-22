"""Sticky PR comment Markdown for a diff `View` (`--format comment`, ADR 0002 Decision 1).

The workflow finds the comment by `MARKER` and edits it on every push, so the Markdown here
is the whole comment. The inline diagram is always `clean`: GitHub renders it the same way
everywhere.
"""

from __future__ import annotations

from codepicture.models import View
from codepicture.render.mermaid import render_mermaid
from codepicture.render.summary import impact_lines
from codepicture.textsafe import code_span

MARKER = "<!-- codepicture -->"
MAX_COMMENT = 65_536  # GitHub's limit for a comment body, in characters
FEEDBACK = (
    "**Was this picture useful?** React 👍 or 👎 on this comment, and reply with what was missing."
)
_STATUS_ORDER = {"changed": 0, "added": 1, "deleted": 2, "unchanged": 3}


def _cell(text: str) -> str:
    """A code span for a table cell. A pipe would end the cell, so it is spelled out."""
    return code_span(text.replace("|", "\\u007c"))


def _overflow_table(view: View) -> list[str]:
    if not view.overflow:
        return []
    rows = sorted(
        view.overflow, key=lambda row: (_STATUS_ORDER[row.status.value], row.group, row.label)
    )
    noun = "node" if len(rows) == 1 else "nodes"
    lines = [
        "<details>",
        f"<summary>{len(rows)} more {noun} past the node cap</summary>",
        "",
        "| Function | Module | Status | Role |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {_cell(row.label)} | {_cell(row.group)} | {row.status.value} | {row.role} |"
        for row in rows
    ]
    lines += ["", "</details>"]
    return lines


def _artifact(url: str) -> list[str]:
    if not url:
        return []
    return [
        f"[Download the interactive HTML diagram]({url}) "
        "(open it locally; GitHub's preview does not run its zoom and search)."
    ]


def render_comment(view: View, *, artifact_url: str = "", labels: bool = True) -> str:
    """Full comment body; falls back to a summary only when over GitHub's size limit."""
    head = [MARKER, "### CodePicture", "", view.title, ""]
    summary = [f"- {line}" for line in impact_lines(view, code_span)]
    footer = [f"_{' · '.join(view.footer_lines(code_span))}_"]
    tail = ["", *_artifact(artifact_url), "", FEEDBACK]
    diagram: list[str] = []
    if not view.empty_message:
        mermaid = render_mermaid(view, "clean", comments=False, labels=labels).rstrip()
        diagram = ["```mermaid", mermaid, "```", ""]
    full = [*head, *diagram, *summary, "", *_overflow_table(view), "", *footer, *tail]
    text = _join(full)
    if len(text) <= MAX_COMMENT:
        return text
    note = [
        "_The diagram is too large for a PR comment, so this is a summary only._",
        "",
    ]
    short = _join([*head, *note, *summary, "", *footer, *tail])
    if len(short) <= MAX_COMMENT:
        return short
    return _join([*head, *note, *footer, *tail])


def _join(lines: list[str]) -> str:
    text = "\n".join(lines)
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip("\n") + "\n"
