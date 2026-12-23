"""Tests for the red-flag scanner and the workflow guard (stdlib unittest).

Run: python3 -I -m unittest discover -s .github/scripts -p 'test_*.py'
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_workflows
import redflag_scan

SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


def rules(source: str) -> set[str]:
    return {finding.rule for finding in redflag_scan.scan_source("x.py", source)}


class RedFlagScanTests(unittest.TestCase):
    def test_clean_code_has_no_findings(self) -> None:
        self.assertEqual(rules("import json\nprint(json.dumps({'a': 1}))\n"), set())

    def test_eval_and_exec_are_flagged(self) -> None:
        self.assertIn("eval-exec", rules("eval('1+1')\n"))
        self.assertIn("eval-exec", rules("exec('x=1')\n"))

    def test_attribute_eval_is_not_a_builtin_call(self) -> None:
        self.assertNotIn("eval-exec", rules("model.eval()\n"))

    def test_unsafe_loaders_and_os_calls_are_flagged(self) -> None:
        self.assertIn("unsafe-call", rules("import pickle\npickle.loads(b'')\n"))
        self.assertIn("unsafe-call", rules("import os\nos.system('ls')\n"))
        self.assertIn("unsafe-call", rules("import os\nos.popen('ls')\n"))

    def test_shell_true_is_flagged_but_list_form_is_not(self) -> None:
        self.assertIn("shell-true", rules("import subprocess\nsubprocess.run('ls', shell=True)\n"))
        self.assertEqual(rules("import subprocess\nsubprocess.run(['ls'], shell=False)\n"), set())

    def test_subprocess_with_string_is_flagged(self) -> None:
        self.assertIn("subprocess-string", rules("import subprocess\nsubprocess.Popen('ls -l')\n"))
        self.assertEqual(rules("import subprocess\nsubprocess.Popen(['ls', '-l'])\n"), set())

    def test_ctypes_import_is_flagged(self) -> None:
        self.assertIn("ctypes", rules("import ctypes\n"))
        self.assertIn("ctypes", rules("from ctypes import cdll\n"))

    def test_base64_blob_is_flagged_but_plain_text_is_not(self) -> None:
        blob = "QUJD" * 40  # 160 chars, decodes as base64
        self.assertIn("base64-blob", rules(f"X = '{blob}'\n"))
        self.assertEqual(rules("X = 'not-a-blob ' * 20\n"), set())

    def test_unlisted_host_is_flagged_and_listed_host_is_not(self) -> None:
        self.assertIn("host", rules("U = 'https://evil.example.net/x'\n"))
        self.assertEqual(rules("U = 'https://api.github.com/repos'\n"), set())

    def test_credential_paths_are_flagged(self) -> None:
        self.assertIn("credential-path", rules("P = '~/.ssh/id_ed25519'\n"))
        self.assertIn("credential-path", rules("P = '.env'\n"))
        self.assertNotIn("credential-path", rules("P = '.env.example'\n"))

    def test_syntax_error_is_reported(self) -> None:
        self.assertIn("parse", rules("def broken(:\n"))

    def test_scan_tree_skips_tests_and_honours_allowlist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src" / "x").mkdir(parents=True)
            (root / "src" / "x" / "tests").mkdir()
            (root / "src" / "x" / "a.py").write_text("eval('1')\n", encoding="utf-8")
            (root / "src" / "x" / "tests" / "b.py").write_text("eval('1')\n", encoding="utf-8")
            found = [f.path for f in redflag_scan.scan_tree(root)]
            self.assertEqual(found, ["src/x/a.py"])

            key = ("src/x/a.py", "eval-exec")
            redflag_scan.ALLOWLIST[key] = "test fixture"
            try:
                self.assertEqual(redflag_scan.scan_tree(root), [])
            finally:
                del redflag_scan.ALLOWLIST[key]

    def test_repository_is_clean(self) -> None:
        root = Path(__file__).resolve().parents[2]
        self.assertEqual([f.render() for f in redflag_scan.scan_tree(root)], [])


class WorkflowGuardTests(unittest.TestCase):
    def _check(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "w.yml"
            path.write_text(text, encoding="utf-8")
            return check_workflows.check_file(path)

    def test_compliant_workflow_passes(self) -> None:
        text = (
            "on: push\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  a:\n"
            "    steps:\n"
            f"      - uses: actions/checkout@{SHA} # v7\n"
            "        with:\n"
            "          persist-credentials: false\n"
            "      - run: echo hi\n"
        )
        self.assertEqual(self._check(text), [])

    def test_unpinned_action_is_flagged(self) -> None:
        text = "permissions: {}\njobs:\n  a:\n    steps:\n      - uses: actions/setup-python@v5\n"
        self.assertTrue(any("not pinned" in p for p in self._check(text)))

    def test_local_action_is_allowed(self) -> None:
        text = "permissions: {}\njobs:\n  a:\n    uses: ./.github/workflows/x.yml\n"
        self.assertEqual(self._check(text), [])

    def test_pull_request_target_is_flagged(self) -> None:
        for trigger in (
            "on:\n  pull_request_target:\n",
            "on:\n  - pull_request_target\n",
            "on: pull_request_target\n",
            "on: [push, pull_request_target]\n",
            "on: {pull_request_target: {types: [opened]}}\n",
            '"on":\n  "pull_request_target":\n',
        ):
            with self.subTest(trigger):
                problems = self._check(trigger + "permissions: {}\n")
                self.assertTrue(any("pull_request_target" in p for p in problems))

    def test_pull_request_target_in_a_comment_is_allowed(self) -> None:
        text = "# never pull_request_target\non: push # not pull_request_target\npermissions: {}\n"
        self.assertEqual(self._check(text), [])

    def test_write_all_is_flagged(self) -> None:
        for text in (
            "on: push\npermissions: write-all\n",
            'on: push\npermissions: "write-all"\n',
            "on: push\npermissions: {}\njobs:\n  a:\n    permissions: write-all\n",
        ):
            with self.subTest(text):
                self.assertTrue(any("write-all" in p for p in self._check(text)))

    def test_missing_top_level_permissions_is_flagged(self) -> None:
        self.assertTrue(any("permissions" in p for p in self._check("on: push\njobs: {}\n")))

    def test_reusable_only_workflow_may_omit_top_level_permissions(self) -> None:
        text = "on:\n  workflow_call:\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        self.assertEqual(self._check(text), [])

    def test_checkout_without_persist_off_is_flagged(self) -> None:
        text = (
            "permissions: {}\n"
            "jobs:\n"
            "  a:\n"
            "    steps:\n"
            f"      - uses: actions/checkout@{SHA}\n"
            "        with:\n"
            "          fetch-depth: 0\n"
            "      - run: echo hi\n"
        )
        self.assertTrue(any("persist-credentials" in p for p in self._check(text)))

    def test_repository_workflows_pass(self) -> None:
        root = Path(__file__).resolve().parents[2] / ".github" / "workflows"
        self.assertEqual(check_workflows.main(["x", str(root)]), 0)


if __name__ == "__main__":
    unittest.main()
