from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from codepicture import git
from tests.conftest import GitRepo


def test_open_repo_rejects_missing_folder(tmp_path: Path) -> None:
    with pytest.raises(git.GitError, match="not a directory"):
        git.open_repo(tmp_path / "missing")


def test_open_repo_rejects_non_repo(tmp_path: Path) -> None:
    with pytest.raises(git.GitError, match="rev-parse"):
        git.open_repo(tmp_path)


def test_git_not_installed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", boom)
    with pytest.raises(git.GitError, match="not installed"):
        git.open_repo(tmp_path)


def test_subfolder_prefix(repo: GitRepo) -> None:
    repo.write("sub/pkg/a.py", "x = 1\n")
    repo.write("other/b.py", "y = 1\n")
    repo.write("sub/notes.txt", "hi\n")
    commit = repo.commit()
    project = git.open_repo(repo.root / "sub")
    assert project.prefix == "sub/"
    assert project.project_root == project.root / "sub/"
    assert git.list_files(project, commit) == ["pkg/a.py"]
    snapshot, untracked = git.read_worktree(project, untracked=True)
    assert list(snapshot.files) == ["pkg/a.py"]
    assert untracked == []
    repo.write("sub/pkg/a.py", "x = 2\n")
    repo.write("other/b.py", "y = 2\n")
    changed, hunks = git.diff(project, commit, None)
    assert changed == {"pkg/a.py"}
    assert set(hunks) == {"pkg/a.py"}


def test_resolve_and_short_sha(repo: GitRepo) -> None:
    commit = repo.commit()
    project = git.open_repo(repo.root)
    assert git.resolve_commit(project, "HEAD") == commit
    assert commit.startswith(git.short_sha(project, commit))
    with pytest.raises(git.GitError, match="unknown git ref 'nope'"):
        git.resolve_commit(project, "nope")


def test_default_base_order(repo: GitRepo) -> None:
    repo.commit()
    project = git.open_repo(repo.root)
    assert git.default_base(project, "") == "main"
    assert git.default_base(project, "HEAD") == "HEAD"
    with pytest.raises(git.GitError, match="from \\[tool.codepicture\\]"):
        git.default_base(project, "nope")
    repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
    assert git.default_base(project, "") == "origin/main"  # remote before a stale local main
    repo.git("update-ref", "refs/remotes/origin/trunk", "HEAD")
    repo.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    assert git.default_base(project, "") == "origin/trunk"


def test_default_base_master_then_error(repo: GitRepo) -> None:
    repo.commit()
    repo.git("branch", "-m", "main", "master")
    project = git.open_repo(repo.root)
    assert git.default_base(project, "") == "master"
    repo.git("update-ref", "refs/remotes/origin/master", "HEAD")
    assert git.default_base(project, "") == "origin/master"
    repo.git("update-ref", "-d", "refs/remotes/origin/master")
    repo.git("branch", "-m", "master", "trunk")
    with pytest.raises(git.GitError, match="pass --base"):
        git.default_base(project, "")


def test_merge_base_without_common_history(repo: GitRepo) -> None:
    first = repo.commit()
    repo.git("checkout", "-q", "--orphan", "other")
    second = repo.commit("orphan")
    with pytest.raises(git.GitError, match="no common ancestor"):
        git.merge_base(git.open_repo(repo.root), first, second)


def test_read_blobs(repo: GitRepo) -> None:
    repo.write("a.py", "a = 1\n")
    repo.write("b.py", "")
    commit = repo.commit()
    project = git.open_repo(repo.root)
    assert git.read_blobs(project, commit, []).files == {}
    snapshot = git.read_blobs(project, commit, ["a.py", "missing.py", "b.py"])
    assert snapshot.files == {"a.py": b"a = 1\n", "b.py": b""}
    assert snapshot.unreadable == ["missing.py"]
    assert git.read_commit(project, commit).files == snapshot.files


def test_read_worktree(repo: GitRepo) -> None:
    repo.write(".gitignore", "ignored.py\n")
    repo.write("kept.py", "a = 1\n")
    repo.write("gone.py", "b = 1\n")
    repo.write("folder.py", "c = 1\n")
    repo.commit()
    repo.write("kept.py", "a = 2\n")
    repo.remove("gone.py")
    repo.remove("folder.py")
    (repo.root / "folder.py").mkdir()
    repo.write("new.py", "n = 1\n")
    repo.write("ignored.py", "i = 1\n")
    project = git.open_repo(repo.root)
    snapshot, untracked = git.read_worktree(project, untracked=True)
    assert snapshot.files == {"kept.py": b"a = 2\n", "new.py": b"n = 1\n"}
    assert snapshot.unreadable == ["folder.py"]
    assert untracked == ["new.py"]
    snapshot, untracked = git.read_worktree(project, untracked=False)
    assert "new.py" not in snapshot.files
    assert untracked == []


def test_diff_between_refs_and_worktree(repo: GitRepo) -> None:
    repo.write("a.py", "one\ntwo\nthree\n")
    repo.write("b.py", "b\n")
    repo.write("readme.txt", "x\n")
    base = repo.commit()
    repo.write("a.py", "one\nTWO\nthree\nfour\n")
    repo.remove("b.py")
    repo.write("c.py", "c\n")
    repo.write("readme.txt", "y\n")
    head = repo.commit()
    project = git.open_repo(repo.root)
    changed, hunks = git.diff(project, base, head)
    assert changed == {"a.py", "b.py", "c.py"}
    assert hunks["a.py"].old == {2}
    assert hunks["a.py"].new == {2, 4}
    assert hunks["b.py"].old == {1} and hunks["b.py"].new == set()
    assert hunks["c.py"].new == {1} and hunks["c.py"].old == set()
    repo.write("a.py", "zero\none\nTWO\nthree\nfour\n")
    changed, hunks = git.diff(project, head, None)
    assert changed == {"a.py"}
    assert hunks["a.py"].new == {1}


def test_parse_unified_diff_edge_cases() -> None:
    output = b"\n".join(
        [
            b"diff --git a/x b/x",
            b'--- "a/sp\\303\\251cial\\tname.py"',
            b'+++ "b/sp\\303\\251cial\\tname.py"',
            b"@@ -3 +3 @@",
            b"diff --git a/with space.py b/with space.py",
            b"--- a/with space.py\t",
            b"+++ b/with space.py\t",
            b"@@ -1,0 +2,2 @@ def f():",
            b"+added",
            b"diff --git a/q b/q",
            b'--- "a/quote\\"d.py"',
            b"+++ /dev/null",
            b"@@ -1,2 +0,0 @@",
            b"-x",
            b"not a hunk line",
        ]
    )
    result = git.parse_unified_diff(output)
    assert result["spécial\tname.py"].old == {3}
    assert result["spécial\tname.py"].new == {3}
    assert result["with space.py"].old == set()
    assert result["with space.py"].new == {2, 3}
    assert result['quote"d.py'].old == {1, 2}


def test_run_reports_git_errors(repo: GitRepo) -> None:
    with pytest.raises(git.GitError, match="git log"):
        git._run(repo.root, ["log", "--not-a-flag"])


def test_run_without_stderr(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def fake(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(args, 3, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(git.GitError, match="exit 3"):
        git._run(tmp_path, ["status"])
