"""Tests for the Pages site check (stdlib unittest).

Run: python3 -I -m unittest discover -s .github/scripts -p 'test_*.py'
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_site


class CheckSiteTests(unittest.TestCase):
    def test_clean_page_passes(self) -> None:
        page = '<a href="#a">A</a><section id="a"></section><a href="#top">Top</a>'
        self.assertEqual(check_site.check_html("p.html", page), [])

    def test_missing_anchor_is_flagged(self) -> None:
        problems = check_site.check_html("p.html", '<a href="#nowhere">x</a>')
        self.assertEqual(len(problems), 1)
        self.assertIn("#nowhere", problems[0])

    def test_remote_resources_are_flagged(self) -> None:
        for page in (
            '<script src="https://cdn.example/x.js"></script>',
            '<link rel="stylesheet" href="//cdn.example/x.css">',
            '<img src="http://example/x.png">',
        ):
            with self.subTest(page=page):
                self.assertTrue(check_site.check_html("p.html", page))

    def test_local_files_must_be_published(self) -> None:
        for page in ('<img src="screenshots/new.png">', '<link rel="icon" href="other.svg">'):
            with self.subTest(page=page):
                problems = check_site.check_html("p.html", page)
                self.assertEqual(len(problems), 1)
                self.assertIn("not in SITE_FILES", problems[0])
        page = '<img src="logo.svg"><svg><use href="#icon"/></svg>'
        self.assertEqual(check_site.check_html("p.html", page), [])

    def test_external_navigation_links_are_allowed(self) -> None:
        page = '<a href="https://github.com/lunacloud-ai-dev/code-picture">repo</a>'
        self.assertEqual(check_site.check_html("p.html", page), [])

    def test_unknown_placeholder_is_flagged(self) -> None:
        self.assertTrue(check_site.check_html("p.html", "<p>{{TYPO}}</p>"))

    def test_template_placeholders_are_allowed_in_source_only(self) -> None:
        page = "<p>{{VERSION}} {{RELEASE_DATE}} {{SITE_UPDATED}}</p>\n{{WHATS_NEW}}"
        self.assertEqual(check_site.check_html("p.html", page), [])
        self.assertEqual(len(check_site.check_html("p.html", page, rendered=True)), 4)

    def test_rendered_mode_from_command_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for name in check_site.SITE_FILES:
                (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / name).write_text("<svg/>", encoding="utf-8")
            (Path(tmp) / "index.html").write_text("<p>{{VERSION}}</p>", encoding="utf-8")
            self.assertEqual(check_site.main(["check_site.py", tmp]), 0)
            self.assertEqual(check_site.main(["check_site.py", "--rendered", tmp]), 1)

    def test_main_reports_missing_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(check_site.main(["check_site.py", tmp]), 1)

    def test_repository_site_passes(self) -> None:
        docs = Path(__file__).resolve().parents[2] / "docs"
        self.assertEqual(check_site.main(["check_site.py", str(docs)]), 0)


if __name__ == "__main__":
    unittest.main()
