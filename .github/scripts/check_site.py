"""Stdlib check for the GitHub Pages site in docs/ (no network, no third-party packages).

Fails (exit 1) when a page in SITE_FILES:
  - links to an in-page anchor (`href="#x"`) that has no matching `id`;
  - loads a script, stylesheet, image or frame from another origin (the site is self-contained);
  - still contains an unfilled `{{PLACEHOLDER}}`.

The pages job in ci.yml publishes exactly SITE_FILES, so keep the two lists in step.
Run: python3 -I .github/scripts/check_site.py [docs_dir]
"""

from __future__ import annotations

import sys
from html.parser import HTMLParser
from pathlib import Path

SITE_FILES = ("index.html", "logo.svg")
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

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line = self.getpos()[0]
        for name, value in attrs:
            if value is None:
                continue
            if name == "id":
                self.ids.add(value)
            if tag == "a" and name == "href" and value.startswith("#") and len(value) > 1:
                self.anchors.append((line, value[1:]))
            if (tag, name) in LOADING_ATTRS and _is_remote(value):
                self.external.append((line, f"<{tag} {name}={value}>"))

    handle_startendtag = handle_starttag


def _is_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return lowered.startswith(("http:", "https:", "//", "data:text/html"))


def check_html(name: str, text: str) -> list[str]:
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
    for number, line_text in enumerate(text.splitlines(), start=1):
        if "{{" in line_text and "}}" in line_text:
            problems.append(f"{name}:{number}: unfilled placeholder")
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path("docs")
    problems: list[str] = []
    for name in SITE_FILES:
        path = root / name
        if not path.is_file():
            problems.append(f"{path.as_posix()}: missing")
            continue
        if name.endswith(".html"):
            problems.extend(check_html(path.as_posix(), path.read_text(encoding="utf-8")))
    for problem in problems:
        print(problem)
    print(f"checked {len(SITE_FILES)} site file(s): {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
