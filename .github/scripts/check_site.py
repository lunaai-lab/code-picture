"""Stdlib check for the GitHub Pages site in docs/ (no network, no third-party packages).

Fails (exit 1) when a page in SITE_FILES:
  - links to an in-page anchor (`href="#x"`) that has no matching `id`;
  - loads a script, stylesheet, image or frame from another origin (the site is self-contained);
  - loads a local file that is not in SITE_FILES (it would be missing on the published site);
  - contains a `{{PLACEHOLDER}}` that render-site.py does not fill (source, docs/), or any
    `{{PLACEHOLDER}}` at all (`--rendered`, the built site in the pages job).

The pages job in ci.yml publishes SITE_FILES (plus the release downloads), so keep the two
lists in step.
Run: python3 -I .github/scripts/check_site.py [--rendered] [site_dir]
"""

from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path

SITE_FILES = (
    "index.html",
    "logo.svg",
    "screenshots/diff-overlay.png",
    "screenshots/diff-dark-search.png",
)
# Filled at deploy time by .github/scripts/render-site.py from the latest release.
TEMPLATE_PLACEHOLDERS = frozenset(
    {"VERSION", "RELEASE_DATE", "SITE_UPDATED", "WHATS_NEW", "KNOWN_ISSUES"}
)
PLACEHOLDER = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
# Attributes that make the browser fetch a resource (links in <a href> are only navigation).
LOADING_ATTRS = {
    ("script", "src"),
    ("link", "href"),
    ("img", "src"),
    ("iframe", "src"),
    ("source", "src"),
    ("source", "srcset"),
    ("img", "srcset"),
    ("use", "href"),
}


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = {"top"}
        self.anchors: list[tuple[int, str]] = []
        self.external: list[tuple[int, str]] = []
        self.local: list[tuple[int, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line = self.getpos()[0]
        for name, value in attrs:
            if value is None:
                continue
            if name == "id":
                self.ids.add(value)
            if tag == "a" and name == "href" and value.startswith("#") and len(value) > 1:
                self.anchors.append((line, value[1:]))
            if (tag, name) in LOADING_ATTRS:
                if _is_remote(value):
                    self.external.append((line, f"<{tag} {name}={value}>"))
                elif not value.startswith(("#", "data:")):
                    self.local.append((line, value))

    handle_startendtag = handle_starttag


def _is_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return lowered.startswith(("http:", "https:", "//", "data:text/html"))


def check_html(name: str, text: str, rendered: bool = False) -> list[str]:
    collector = _Collector()
    collector.feed(text)
    problems = [
        f"{name}:{line}: link to #{target} has no matching id"
        for line, target in collector.anchors
        if target not in collector.ids
    ]
    problems += [
        f"{name}:{line}: loads a remote resource: {what}" for line, what in collector.external
    ]
    problems += [
        f"{name}:{line}: loads {path}, which is not in SITE_FILES (not published)"
        for line, path in collector.local
        if path.split("#")[0].split("?")[0] not in SITE_FILES
    ]
    allowed = frozenset() if rendered else TEMPLATE_PLACEHOLDERS
    for number, line_text in enumerate(text.splitlines(), start=1):
        for match in PLACEHOLDER.finditer(line_text):
            if match.group(1) not in allowed:
                problems.append(f"{name}:{number}: unfilled placeholder {match.group(0)}")
    return problems


def main(argv: list[str]) -> int:
    args = argv[1:]
    rendered = "--rendered" in args
    args = [a for a in args if a != "--rendered"]
    root = Path(args[0]) if args else Path("docs")
    problems: list[str] = []
    for name in SITE_FILES:
        path = root / name
        if not path.is_file():
            problems.append(f"{path.as_posix()}: missing")
            continue
        if name.endswith(".html"):
            text = path.read_text(encoding="utf-8")
            problems.extend(check_html(path.as_posix(), text, rendered))
    for problem in problems:
        print(problem)
    print(f"checked {len(SITE_FILES)} site file(s): {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
