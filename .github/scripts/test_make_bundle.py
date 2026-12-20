"""Tests for the release archive builder (stdlib unittest).

Run: python3 -I -m unittest discover -s .github/scripts -p 'test_*.py'
"""

from __future__ import annotations

import hashlib
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_bundle

FOLDER = "codepicture-9.8.7"
EXPECTED = {
    "LICENSE",
    "README.md",
    "SHA256SUMS",
    "codepicture-9.8.7-py3-none-any.whl",
    "codepicture-9.8.7.tar.gz",
    "install.ps1",
    "install.py",
    "install.sh",
    "requirements-extras.txt",
}


class MakeBundleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pkg = self.root / "pkg"
        self.pkg.mkdir()
        (self.pkg / "codepicture-9.8.7-py3-none-any.whl").write_bytes(b"wheel")
        (self.pkg / "codepicture-9.8.7.tar.gz").write_bytes(b"sdist")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_known_issues_block(self) -> None:
        text = f"x\n{make_bundle.START}\n- one\n{make_bundle.END}\ny"
        self.assertEqual(make_bundle.known_issues(text), "- one")
        with self.assertRaises(SystemExit):
            make_bundle.known_issues("no markers")

    def test_render_readme_fills_every_placeholder(self) -> None:
        out = make_bundle.render_readme("v{{VERSION}}\n{{KNOWN_ISSUES}}", "1.2.3", "- a")
        self.assertIn("v1.2.3", out)
        self.assertIn(f"{make_bundle.START}\n- a\n{make_bundle.END}", out)
        with self.assertRaises(SystemExit):
            make_bundle.render_readme("{{OTHER}}", "1.2.3", "")

    def test_archives_hold_the_same_folder(self) -> None:
        zip_path, tar_path = make_bundle.make("9.8.7", self.pkg, self.root / "out")
        with zipfile.ZipFile(zip_path) as zf:
            zip_names = {n.split("/", 1)[1] for n in zf.namelist()}
            self.assertTrue(all(n.startswith(f"{FOLDER}/") for n in zf.namelist()))
            readme = zf.read(f"{FOLDER}/README.md").decode()
            sums = zf.read(f"{FOLDER}/SHA256SUMS").decode()
            wheel = zf.read(f"{FOLDER}/codepicture-9.8.7-py3-none-any.whl")
        with tarfile.open(tar_path) as tf:
            members = [m for m in tf.getmembers() if m.isfile()]
            tar_names = {m.name.split("/", 1)[1] for m in members}
            modes = {m.name.rsplit("/", 1)[1]: m.mode for m in members}
        self.assertEqual(zip_names, EXPECTED)
        self.assertEqual(tar_names, EXPECTED)
        self.assertEqual(modes["install.sh"], 0o755)
        self.assertEqual(modes["README.md"], 0o644)
        self.assertIn("# CodePicture 9.8.7", readme)
        self.assertIn("## Known issues and limitations", readme)
        self.assertNotIn("{{", readme)
        self.assertIn(
            f"{hashlib.sha256(wheel).hexdigest()}  codepicture-9.8.7-py3-none-any.whl", sums
        )
        self.assertNotIn("SHA256SUMS", sums)

    def test_archives_are_reproducible(self) -> None:
        first = make_bundle.make("9.8.7", self.pkg, self.root / "a")
        second = make_bundle.make("9.8.7", self.pkg, self.root / "b")
        for one, two in zip(first, second, strict=True):
            self.assertEqual(one.read_bytes(), two.read_bytes())

    def test_missing_wheel_and_bad_arguments(self) -> None:
        (self.pkg / "codepicture-9.8.7-py3-none-any.whl").unlink()
        with self.assertRaises(SystemExit):
            make_bundle.make("9.8.7", self.pkg, self.root / "out")
        self.assertEqual(make_bundle.main(["make_bundle.py"]), 2)
        self.assertEqual(make_bundle.main(["make_bundle.py", "x", "p", "o"]), 2)

    def test_no_sdist_and_main(self) -> None:
        (self.pkg / "codepicture-9.8.7.tar.gz").unlink()
        out = self.root / "out"
        self.assertEqual(make_bundle.main(["m", "9.8.7", str(self.pkg), str(out), "--no-sdist"]), 0)
        with zipfile.ZipFile(out / f"{FOLDER}.zip") as zf:
            self.assertNotIn(f"{FOLDER}/codepicture-9.8.7.tar.gz", zf.namelist())

    def test_repository_readme_has_known_issues(self) -> None:
        readme = (make_bundle.ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue(make_bundle.known_issues(readme).startswith("- "))


if __name__ == "__main__":
    unittest.main()
