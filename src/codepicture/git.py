"""Read snapshots and diffs from git. Code is read as bytes; nothing is executed.

Ref mode reads both sides from git objects only. `WORKTREE` mode reads the head side from
disk (tracked files plus untracked, non-ignored ones) and the base side from git objects.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from codepicture.languages import EXTENSIONS

WORKTREE = "WORKTREE"
MAX_FILE_BYTES = 10_000_000  # larger files are listed as skipped, not parsed
_HUNK_RE = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_ESCAPES = {
    ord("a"): 7,
    ord("b"): 8,
    ord("t"): 9,
    ord("n"): 10,
    ord("v"): 11,
    ord("f"): 12,
    ord("r"): 13,
    ord('"'): 34,
    ord("\\"): 92,
}


class GitError(RuntimeError):
    """A git command failed, or a ref does not exist."""


@dataclass(frozen=True)
class Repo:
    """A git work tree. `prefix` is the analysed folder relative to the top ("" or "pkg/")."""

    root: Path
    prefix: str = ""

    def to_project(self, repo_path: str) -> str:
        return repo_path[len(self.prefix) :]

    def to_repo(self, project_path: str) -> str:
        return self.prefix + project_path

    @property
    def pathspecs(self) -> list[str]:
        """One glob per source extension (`*.py`, ...) under the analysed folder."""
        return [f"{self.prefix}*{ext}" for ext in EXTENSIONS]

    @property
    def project_root(self) -> Path:
        return self.root / self.prefix if self.prefix else self.root


@dataclass
class FileHunks:
    """Changed 1-based line numbers: `old` in the base file, `new` in the head file."""

    old: set[int] = field(default_factory=set)
    new: set[int] = field(default_factory=set)


@dataclass
class Snapshot:
    """Project-relative path to file bytes, plus files that could not be read."""

    files: dict[str, bytes] = field(default_factory=dict)
    unreadable: list[str] = field(default_factory=list)


def _git_command(windows: bool = os.name == "nt") -> str:
    """The git to run. Windows also looks in the current folder, so there it is found on PATH."""
    if not windows:
        return "git"
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(entry.strip('"')) / "git.exe"
        if candidate.is_absolute() and candidate.is_file():
            return str(candidate)
    raise GitError("git is not installed or not on PATH")


def _run(cwd: Path, args: list[str], stdin: bytes | None = None) -> bytes:
    command = [_git_command(), "-c", "core.quotePath=false", *args]
    try:
        proc = subprocess.run(command, cwd=cwd, input=stdin, capture_output=True, check=False)
    except FileNotFoundError as exc:
        raise GitError("git is not installed or not on PATH") from exc
    if proc.returncode != 0:
        message = proc.stderr.decode("utf-8", "replace").strip() or f"exit {proc.returncode}"
        raise GitError(f"git {' '.join(args[:2])} failed: {message}")
    return proc.stdout


def _text(data: bytes) -> str:
    return data.decode("utf-8", "surrogateescape").strip()


def open_repo(path: Path) -> Repo:
    if not path.is_dir():
        raise GitError(f"{path} is not a directory")
    top = _text(_run(path, ["rev-parse", "--show-toplevel"]))
    prefix = _text(_run(path, ["rev-parse", "--show-prefix"]))
    return Repo(root=Path(top), prefix=prefix)


def resolve_commit(repo: Repo, ref: str) -> str:
    try:
        return _text(_run(repo.root, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"]))
    except GitError:
        raise GitError(f"unknown git ref {ref!r}") from None


def _ref_exists(repo: Repo, ref: str) -> bool:
    try:
        resolve_commit(repo, ref)
    except GitError:
        return False
    return True


def short_sha(repo: Repo, sha: str) -> str:
    return _text(_run(repo.root, ["rev-parse", "--short=7", sha]))


def default_base(repo: Repo, configured: str) -> str:
    """Config `base`, then origin/HEAD, origin/main, main, origin/master, master.

    Remote-tracking branches come before local ones because a local `main` is often stale,
    and a stale base pulls already-merged commits into the diagram.
    """
    if configured:
        if not _ref_exists(repo, configured):
            raise GitError(f"base {configured!r} from [tool.codepicture] is not a git ref")
        return configured
    candidates: list[str] = []
    try:
        remote_head = _text(
            _run(repo.root, ["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"])
        )
    except GitError:
        remote_head = ""
    if remote_head:
        candidates.append(remote_head)
    candidates += ["origin/main", "main", "origin/master", "master"]
    for candidate in candidates:
        if _ref_exists(repo, candidate):
            return candidate
    raise GitError(
        "cannot find a default branch (origin/HEAD, origin/main, main, origin/master, master); "
        "pass --base REF"
    )


def merge_base(repo: Repo, base: str, head: str) -> str:
    try:
        return _text(_run(repo.root, ["merge-base", base, head]))
    except GitError:
        raise GitError(f"{base!r} and {head!r} have no common ancestor") from None


def _blob_ids(repo: Repo, commit: str, *paths: str) -> dict[str, str]:
    """Project-relative path to blob id for the files in a commit (under `paths`, if given)."""
    args = ["ls-tree", "-r", "-z", commit]
    if paths or repo.prefix:
        args += ["--", *(repo.to_repo(path) for path in paths or ("",))]
    ids: dict[str, str] = {}
    for entry in _run(repo.root, args).decode("utf-8", "surrogateescape").split("\0"):
        meta, _, name = entry.partition("\t")
        if name:
            _mode, kind, oid = meta.split(" ")
            if kind == "blob":
                ids[repo.to_project(name)] = oid
    return ids


def list_files(repo: Repo, commit: str) -> list[str]:
    """Project-relative source paths (every language's extensions) in a commit."""
    return sorted(path for path in _blob_ids(repo, commit) if path.endswith(EXTENSIONS))


def read_blobs(repo: Repo, commit: str, paths: list[str]) -> Snapshot:
    """Read many files from one commit with a single `git cat-file --batch`.

    Files are requested by blob id, never by path: a path may contain a line break, which
    would read as a second request and shift every later answer.
    """
    ids = _blob_ids(repo, commit)
    snapshot = Snapshot(unreadable=[path for path in paths if path not in ids])
    wanted = [path for path in paths if path in ids]
    if not wanted:
        return snapshot
    request = "".join(f"{ids[path]}\n" for path in wanted)
    out = _run(repo.root, ["cat-file", "--batch"], request.encode("ascii"))
    pos = 0
    for path in wanted:
        end = out.index(b"\n", pos)
        header = out[pos:end].split(b" ")
        pos = end + 1
        if len(header) != 3 or header[1] != b"blob":
            snapshot.unreadable.append(path)
            continue
        size = int(header[2])
        if size > MAX_FILE_BYTES:
            snapshot.unreadable.append(path)
        else:
            snapshot.files[path] = out[pos : pos + size]
        pos += size + 1
    return snapshot


def read_file(repo: Repo, commit: str, path: str) -> bytes | None:
    """One project-relative file from a commit, or None if it is not there."""
    oid = _blob_ids(repo, commit, path).get(path)
    return None if oid is None else _run(repo.root, ["cat-file", "blob", oid])


def read_commit(repo: Repo, commit: str) -> Snapshot:
    return read_blobs(repo, commit, list_files(repo, commit))


def _ls_files(repo: Repo, *extra: str) -> list[str]:
    args = ["ls-files", "-z", *extra, "--", *repo.pathspecs]
    names = _run(repo.root, args).decode("utf-8", "surrogateescape").split("\0")
    return sorted({repo.to_project(name) for name in names if name.endswith(EXTENSIONS)})


def read_worktree(repo: Repo, untracked: bool) -> tuple[Snapshot, list[str]]:
    """Tracked source files from disk plus, optionally, untracked non-ignored ones.

    Returns the snapshot and the untracked paths. Tracked files missing on disk are left
    out, so they count as deleted. Only regular files inside the repository are read: a link
    can point anywhere, such as at a private file or an endless device.
    """
    root = repo.root.resolve()
    tracked = _ls_files(repo)
    extra = _ls_files(repo, "--others", "--exclude-standard") if untracked else []
    snapshot = Snapshot()
    for path in sorted(set(tracked) | set(extra)):
        full = repo.project_root / path
        if not full.exists():
            continue
        try:
            inside = full.resolve().is_relative_to(root)
            if inside and full.is_file() and full.stat().st_size <= MAX_FILE_BYTES:
                snapshot.files[path] = full.read_bytes()
            else:
                snapshot.unreadable.append(path)
        except OSError:
            snapshot.unreadable.append(path)
    return snapshot, [path for path in extra if path in snapshot.files]


def _unquote(raw: bytes) -> str:
    """Undo git's C-style path quoting (`"a\\tb"`)."""
    if not (raw.startswith(b'"') and raw.endswith(b'"')):
        return raw.decode("utf-8", "surrogateescape")
    body = raw[1:-1]
    out = bytearray()
    i = 0
    while i < len(body):
        char = body[i]
        if char == 92 and i + 1 < len(body):  # backslash
            nxt = body[i + 1]
            if 48 <= nxt <= 55 and i + 3 < len(body):  # octal \ooo
                out.append(int(body[i + 1 : i + 4], 8))
                i += 4
                continue
            out.append(_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        out.append(char)
        i += 1
    return bytes(out).decode("utf-8", "surrogateescape")


def _diff_path(line: bytes) -> str | None:
    raw = line[4:].rstrip(b"\n")
    if raw.endswith(b"\t"):
        raw = raw[:-1]
    if raw == b"/dev/null":
        return None
    return _unquote(raw)[2:]  # drop the a/ or b/ prefix


def parse_unified_diff(output: bytes) -> dict[str, FileHunks]:
    """Changed line numbers per repo path from `git diff --unified=0` output.

    The lines of a hunk are skipped by count, so file contents that look like diff headers
    are never read as headers.
    """
    result: dict[str, FileHunks] = {}
    old_path: str | None = None
    new_path: str | None = None
    old_left = new_left = 0
    for line in output.split(b"\n"):
        if old_left and line.startswith(b"-"):
            old_left -= 1
        elif new_left and line.startswith(b"+"):
            new_left -= 1
        elif line.startswith(b"diff --git "):
            old_path = new_path = None
            old_left = new_left = 0
        elif line.startswith(b"--- "):
            old_path = _diff_path(line)
        elif line.startswith(b"+++ "):
            new_path = _diff_path(line)
        else:
            match = _HUNK_RE.match(line)
            if not match:
                continue
            old_start, old_count, new_start, new_count = match.groups()
            old_left = 1 if old_count is None else int(old_count)
            new_left = 1 if new_count is None else int(new_count)
            if old_path is not None:
                hunks = result.setdefault(old_path, FileHunks())
                hunks.old.update(range(int(old_start), int(old_start) + old_left))
            if new_path is not None:
                hunks = result.setdefault(new_path, FileHunks())
                hunks.new.update(range(int(new_start), int(new_start) + new_left))
    return result


def diff(repo: Repo, base: str, head: str | None) -> tuple[set[str], dict[str, FileHunks]]:
    """Changed source paths and their hunks, project-relative.

    `head=None` compares the working tree (staged and unstaged together) with `base`.
    Renames are reported as a delete plus an add.
    """
    common = ["--no-renames", "--no-ext-diff", "--no-color", "--src-prefix=a/", "--dst-prefix=b/"]
    sides = [base] if head is None else [base, head]
    spec = ["--", *repo.pathspecs]
    names_raw = _run(repo.root, ["diff", "--name-only", "-z", *common, *sides, *spec])
    names = {
        repo.to_project(name)
        for name in names_raw.decode("utf-8", "surrogateescape").split("\0")
        if name.endswith(EXTENSIONS)
    }
    out = _run(repo.root, ["diff", "--unified=0", "--text", *common, *sides, *spec])
    hunks = {
        repo.to_project(path): value
        for path, value in parse_unified_diff(out).items()
        if path.startswith(repo.prefix)
    }
    return names, hunks
