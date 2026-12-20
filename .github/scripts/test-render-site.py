#!/usr/bin/env python3
"""Tests for render-site.py. Run: python3 -I .github/scripts/test-render-site.py"""

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("render_site", here / "render-site.py")
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)

assert rs.classify(
    [
        "feat(cli): add --info",
        "feat(installer): add guard",
        "fix: stop crash",
        "Merge pull request #1",
    ]
) == {"Added": ["CLI: add --info", "Installer: add guard"], "Fixed": ["Stop crash"]}
# Unprefixed titles are typed by wording, as in next-bump.sh; merges and the rest stay hidden.
assert rs.classify(
    [
        "Add help command: version, commands and usage (#15)",
        "Fix crash on empty diff",
        "Merge main into help-command branch",
        "Spec: Java support (ADR 0005) (#10)",
        "Edge labels: call arguments (#9)",
        "Update badges",
    ]
) == {
    "Added": ["Add help command: version, commands and usage"],
    "Fixed": ["Fix crash on empty diff"],
}
assert (
    rs.classify(["ci: pin actions", "chore: x", "test: y", "refactor: z", "docs: w", "build: v"])
    == {}
)

assert rs.inline("**Bold** `a<b`") == "<strong>Bold</strong> <code>a&lt;b</code>"

readme = (
    "x\n<!-- known-issues:start -->\n- **A.** one\n  more `x`\n- two\n<!-- known-issues:end -->\n"
)
assert (
    rs.known_issues_html(readme)
    == "<ul><li><strong>A.</strong> one more <code>x</code></li><li>two</li></ul>"
)
assert (
    rs.known_issues_html("<!-- known-issues:start --><!-- known-issues:end -->")
    == "<p>No known issues.</p>"
)
try:
    rs.known_issues_html("no block")
except ValueError:
    pass
else:
    raise AssertionError("a README without the block must fail")

rels = [{"v": "1.2.0", "date": "d", "sec": {"Added": ["Curated"]}}]
released = [
    {"v": "1.2.1", "date": "d", "subjects": ["ci: x"]},
    {"v": "1.2.0", "date": "d", "subjects": ["feat: ignored"]},
    {"v": "1.1.0", "date": "d", "subjects": ["fix: a bug"]},
]
html = rs.render(rs.merge(rels, released, "1.2.1"), "1.2.1", 5)
assert "Under-the-hood" in html and "Curated" in html and "ignored" not in html and "A bug" in html
assert html.index("1.2.1") < html.index("1.2.0") < html.index("1.1.0")
assert '<div class="release-latest">' in html
assert '<div class="accordion" id="whats-new-accordion">' in html
assert "<h3>Earlier releases</h3>" in html and 'commandfor="whats-new-accordion"' in html
assert (
    html.index('<div class="release-latest">')
    < html.index("1.2.1")
    < html.index('id="whats-new-accordion"')
    < html.index("<details>")
    < html.index("1.2.0")
)
assert "1.2.1" not in rs.render(rs.merge(rels, released, "1.2.0"), "1.2.0", 5)
single = rs.render(rels, "1.2.0", 5)
assert (
    '<div class="release-latest">' in single
    and "whats-new-accordion" not in single
    and "<details>" not in single
)
assert rs.render([], "1.2.0", 5) == "<p>No release notes yet.</p>"
first, release = rs.site_metadata(
    "page {{SITE_UPDATED}}", "2026-12-13T10:19:59Z", "2026-12-14T01:00:00Z"
)
assert release == "2026-12-13" and first["site_updated"] == "2026-12-14"
same, _ = rs.site_metadata(
    "page {{SITE_UPDATED}}", "2026-12-13T10:19:59Z", "2026-12-15T01:00:00Z", first
)
assert same == first
changed, _ = rs.site_metadata(
    "changed {{SITE_UPDATED}}", "2026-12-13T10:19:59Z", "2026-12-15T01:00:00Z", first
)
assert changed["site_updated"] == "2026-12-15"
new_release, _ = rs.site_metadata(
    "{{RELEASE_DATE}} {{SITE_UPDATED}}", "2026-12-16T10:00:00Z", "2026-12-16T11:00:00Z"
)
assert new_release["site_updated"] == "2026-12-16"
try:
    rs.site_metadata(
        "page", "2026-12-13T10:19:59Z", "2026-12-15T01:00:00Z", {"content_sha256": "bad"}
    )
except ValueError:
    pass
else:
    raise AssertionError("invalid metadata must fail")
with tempfile.TemporaryDirectory() as temp:
    site = Path(temp)
    template = (
        "Release {{VERSION}} on {{RELEASE_DATE}}. Site updated: {{SITE_UPDATED}}. {{WHATS_NEW}}"
    )
    notes = site / "notes.md"
    notes.write_text("", encoding="utf-8")
    page = site / "index.html"
    previous = site / "previous.json"

    def build(version, published, updated, use_previous=False):
        page.write_text(template, encoding="utf-8")
        command = [
            sys.executable,
            str(here / "render-site.py"),
            version,
            str(site),
            str(notes),
            "--release-published-at",
            published,
            "--updated-at",
            updated,
        ]
        if use_previous:
            command += ["--previous-metadata", str(previous)]
        subprocess.run(command, check=True)
        metadata = json.loads((site / "site-metadata.json").read_text(encoding="utf-8"))
        previous.write_text(json.dumps(metadata), encoding="utf-8")
        return page.read_text(encoding="utf-8"), metadata

    page1, metadata1 = build("1.2.0", "2026-12-13T10:00:00Z", "2026-12-13T11:00:00Z")
    page2, metadata2 = build("1.2.0", "2026-12-13T10:00:00Z", "2026-12-14T10:00:00Z", True)
    page3, metadata3 = build("1.2.1", "2026-12-15T10:00:00Z", "2026-12-15T11:00:00Z", True)
    assert "Release 1.2.0 on 2026-12-13. Site updated: 2026-12-13." in page1
    assert metadata2 == metadata1 and "Site updated: 2026-12-13." in page2
    assert metadata3["site_updated"] == "2026-12-15" and "Release 1.2.1 on 2026-12-15." in page3
print("render-site tests passed")
