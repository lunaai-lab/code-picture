"""Synthetic git fixture repositories for end-to-end tests."""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

import pytest


class GitRepo:
    def __init__(self, root: Path) -> None:
        self.root = root

    def git(self, *args: str) -> str:
        proc = subprocess.run(
            ["git", *args], cwd=self.root, check=True, capture_output=True, text=True
        )
        return proc.stdout.strip()

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(textwrap.dedent(text).lstrip("\n").encode("utf-8"))
        return path

    def remove(self, rel: str) -> None:
        (self.root / rel).unlink()

    def commit(self, message: str = "commit") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")


@pytest.fixture(autouse=True)
def _isolate_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop git from finding a repository above the test folder."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))


@pytest.fixture
def repo(tmp_path: Path) -> GitRepo:
    root = tmp_path / "repo"
    root.mkdir()
    fixture = GitRepo(root)
    fixture.git("init", "-q")
    fixture.git("symbolic-ref", "HEAD", "refs/heads/main")
    for key, value in (
        ("user.name", "Test"),
        ("user.email", "test@example.invalid"),
        ("commit.gpgsign", "false"),
        ("core.autocrlf", "false"),
    ):
        fixture.git("config", key, value)
    return fixture


SHOP_BASE = {
    "src/shop/__init__.py": "",
    "src/shop/billing.py": """
        from shop.tax import tax_rate


        def apply_discount(total):
            return total * 0.9


        def calc_total(items):
            total = sum(items)
            return apply_discount(total)


        def legacy_total(items):
            return calc_total(items)
        """,
    "src/shop/tax.py": """
        def tax_rate():
            return 0.2
        """,
    "src/shop/checkout.py": """
        from shop import billing
        from shop.repo import Repo


        class Service:
            def __init__(self):
                self.repo = Repo()

            def submit_order(self, items):
                total = billing.calc_total(items)
                self.repo.persist(total)
                return self.validate(total)

            def validate(self, total):
                return total > 0


        def old_entry(items):
            return billing.legacy_total(items)
        """,
    "src/shop/repo.py": """
        class Repo:
            def persist(self, value):
                self.rows = [value]
        """,
}

SHOP_FEATURE = {
    "src/shop/billing.py": """
        from shop.tax import tax_rate


        def apply_discount(total):
            return total * 0.9


        def calc_total(items):
            total = sum(items)
            return apply_discount(total) * (1 + tax_rate())
        """,
    "src/shop/checkout.py": """
        from shop import billing
        from shop.repo import Repo


        class Service:
            def __init__(self):
                self.repo = Repo()

            def submit_order(self, items):
                total = billing.calc_total(items)
                self.repo.persist(total)
                return self.validate(total)

            def validate(self, total):
                return total > 0
        """,
}


@pytest.fixture
def shop(repo: GitRepo) -> GitRepo:
    """`main` has the base shop; `feature` changes calc_total and deletes two functions."""
    for path, text in SHOP_BASE.items():
        repo.write(path, text)
    repo.commit("base")
    repo.git("checkout", "-q", "-b", "feature")
    for path, text in SHOP_FEATURE.items():
        repo.write(path, text)
    repo.commit("feature")
    return repo
