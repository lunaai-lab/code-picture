from __future__ import annotations

import os
import subprocess
import sys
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


def test_git_comes_from_path_on_windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "bin").mkdir()
    for folder in (tmp_path, tmp_path / "bin"):
        (folder / "git.exe").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", str(tmp_path / "bin")]))
    assert git._git_command(windows=True) == str(tmp_path / "bin" / "git.exe")
    monkeypatch.setenv("PATH", ".")
    with pytest.raises(git.GitError, match="not installed"):
        git._git_command(windows=True)
    assert git._git_command(windows=False) == "git"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows looks in the current folder")
def test_git_in_the_current_folder_is_not_run(
    repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = Path(os.environ["SYSTEMROOT"]) / "System32" / "where.exe"
    (repo.root / "git.exe").write_bytes(other.read_bytes())
    monkeypatch.chdir(repo.root)
    assert git.open_repo(Path()).prefix == ""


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


def test_file_contents_that_look_like_headers_are_not_headers() -> None:
    output = b"""diff --git a/x.py b/x.py
--- a/x.py
+++ b/x.py
@@ -1 +1,2 @@
--- a/other.py
+++ b/other.py
+a\r+++ b/third.py
@@ -9,0 +11 @@
+b
\\ No newline at end of file
"""
    result = git.parse_unified_diff(output)
    assert set(result) == {"x.py"}
    assert result["x.py"].old == {1}
    assert result["x.py"].new == {1, 2, 11}


def test_blobs_are_read_by_id_not_by_path(repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    repo.write("a.py", "a = 1\n")
    repo.write("b.py", "b = 1\n")
    commit = repo.commit()
    project = git.open_repo(repo.root)
    real, requests = git._run, []

    def spy(cwd: Path, args: list[str], stdin: bytes | None = None) -> bytes:
        requests.append(stdin)
        return real(cwd, args, stdin)

    monkeypatch.setattr(git, "_run", spy)
    assert git.read_commit(project, commit).files == {"a.py": b"a = 1\n", "b.py": b"b = 1\n"}
    ids = repo.git("rev-parse", "HEAD:a.py", "HEAD:b.py").split()
    assert requests[-1] == "".join(f"{oid}\n" for oid in ids).encode()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no line breaks in file names")
def test_line_break_in_a_path_does_not_shift_contents(repo: GitRepo) -> None:
    repo.write("a\nb.py", "a = 1\n")
    repo.write("c.py", "c = 1\n")
    commit = repo.commit()
    snapshot = git.read_commit(git.open_repo(repo.root), commit)
    assert snapshot.files == {"a\nb.py": b"a = 1\n", "c.py": b"c = 1\n"}


def test_read_file_from_commit(repo: GitRepo) -> None:
    repo.write("pkg/pyproject.toml", "x = 1\n")
    commit = repo.commit()
    project = git.open_repo(repo.root / "pkg")
    assert git.read_file(project, commit, "pyproject.toml") == b"x = 1\n"
    assert git.read_file(project, commit, "missing.toml") is None


def test_worktree_reads_only_regular_files_inside(repo: GitRepo, tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"
    outside.write_text("SECRET = 1\n")
    repo.write("real.py", "a = 1\n")
    try:
        (repo.root / "inside.py").symlink_to("real.py")
        (repo.root / "leak.py").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks need extra rights on this system")
    wanted = ["leak.py"]
    if hasattr(os, "mkfifo"):  # reading one would wait forever
        (repo.root / "zero.py").symlink_to("/dev/zero")
        os.mkfifo(repo.root / "pipe.py")
        wanted.append("zero.py")  # git itself does not list the pipe
    snapshot, _ = git.read_worktree(git.open_repo(repo.root), untracked=True)
    assert snapshot.files == {"inside.py": b"a = 1\n", "real.py": b"a = 1\n"}
    assert snapshot.unreadable == wanted


def test_large_files_are_skipped(repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(git, "MAX_FILE_BYTES", 10)
    repo.write("big.py", "a = 12345678\n")
    repo.write("ok.py", "a = 1\n")
    commit = repo.commit()
    project = git.open_repo(repo.root)
    for snapshot in (git.read_commit(project, commit), git.read_worktree(project, True)[0]):
        assert snapshot.files == {"ok.py": b"a = 1\n"} and snapshot.unreadable == ["big.py"]
