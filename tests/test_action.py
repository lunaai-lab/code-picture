"""`codepicture install-action` and the packaged GitHub Action workflow."""

from __future__ import annotations

import hashlib
import json
from importlib import metadata
from pathlib import Path

import pytest

import codepicture.cli
from codepicture import action
from codepicture.cli import main
from tests.conftest import GitRepo

read_recorded_hash = action.installed_wheel_sha256  # the fixture below replaces it

REPO_ROOT = Path(__file__).resolve().parents[1]


SHA = "a1" * 32
OTHER = "b2" * 32
PIN = action.Pin("v1.2.3", SHA)


@pytest.fixture(autouse=True)
def released(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(codepicture.cli, "__version__", "1.2.3")
    monkeypatch.setattr(
        action, "installed_wheel_sha256", lambda version: SHA if version == "1.2.3" else None
    )


def _workflow(root: Path) -> Path:
    return root / ".github" / "workflows" / "codepicture.yml"


def test_packaged_workflow_matches_the_example() -> None:
    packaged = REPO_ROOT / "src" / "codepicture" / "assets" / "workflow" / "codepicture.yml"
    example = REPO_ROOT / "examples" / "workflows" / "codepicture.yml"
    assert packaged.read_text(encoding="utf-8") == example.read_text(encoding="utf-8")


def test_pins_this_release_and_changes_nothing_else() -> None:
    example = (REPO_ROOT / "examples" / "workflows" / "codepicture.yml").read_text("utf-8")
    zeros = "0" * 64
    assert action.workflow_text(PIN) == example.replace("v0.0.0", "v1.2.3").replace(zeros, SHA)
    assert example.count('"v0.0.0"') == example.count(f'"{zeros}"') == 1


@pytest.mark.parametrize("version", ["0.1.0", "0.12.2", "1.2.3.dev1", "unknown"])
def test_source_build_needs_a_release(
    repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    version: str,
) -> None:
    monkeypatch.setattr(codepicture.cli, "__version__", version)
    assert main(["install-action", str(repo.root)]) == 2
    assert "pass --ref and --sha256" in capsys.readouterr().err
    assert not _workflow(repo.root).exists()
    assert main(["install-action", str(repo.root), "--ref", "v2.0.0", "--sha256", OTHER]) == 0
    text = _workflow(repo.root).read_text("utf-8")
    assert 'CODEPICTURE_REF: "v2.0.0"' in text and f'CODEPICTURE_SHA256: "{OTHER}"' in text


@pytest.mark.parametrize(
    "ref", ["", "-x", 'v1" ; id', "v1 b", "$(id)", "v1.2.3\n", "main", "c" * 40]
)
def test_ref_must_be_a_release_tag(repo: GitRepo, ref: str) -> None:
    assert main(["install-action", str(repo.root), f"--ref={ref}", "--sha256", SHA]) == 2
    assert not _workflow(repo.root).exists()


@pytest.mark.parametrize("digest", ["", "abc", "A1" * 32, SHA + "\n", "$(id)" + "0" * 59])
def test_hash_must_be_a_sha256(repo: GitRepo, digest: str) -> None:
    assert main(["install-action", str(repo.root), f"--sha256={digest}"]) == 2
    assert not _workflow(repo.root).exists()


def test_never_pins_without_a_hash(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["install-action", str(repo.root), "--ref", "v1.2.4"]) == 2
    assert "pass --sha256" in capsys.readouterr().err
    assert main(["install-action", str(repo.root), "--ref", "v0.12.2", "--sha256", SHA]) == 2
    assert "v0.13.0 or newer" in capsys.readouterr().err
    assert not _workflow(repo.root).exists()


def test_the_running_version_can_be_named(monkeypatch: pytest.MonkeyPatch) -> None:
    # install.py passes --ref with the version it installed; CI does so with unstamped builds.
    monkeypatch.setattr(action, "installed_wheel_sha256", lambda _version: SHA)
    assert action.choose_pin("0.1.0", "v0.1.0", None) == action.Pin("v0.1.0", SHA)


class FakeDist:
    version = "1.2.3"

    def __init__(self, record: str | None) -> None:
        self.record = record

    def read_text(self, name: str) -> str | None:
        assert name == "direct_url.json"
        return self.record


def _record(url: str) -> str:
    return json.dumps({"url": url, "archive_info": {"hashes": {"sha256": SHA}}})


@pytest.mark.parametrize(
    ("record", "version", "want"),
    [
        (_record("file:///x/codepicture-1.2.3-py3-none-any.whl"), "1.2.3", SHA),
        (_record("file:///x/codepicture-1.2.3-py3-none-any.whl"), "1.2.4", None),
        (_record("file:///x/codepicture-1.2.3.tar.gz"), "1.2.3", None),
        ('{"url": "file:///x", "dir_info": {}}', "1.2.3", None),
        ('{"url": "file:///x.whl", "archive_info": {"hashes": {"sha256": 1}}}', "1.2.3", None),
        ("[]", "1.2.3", None),
        ("not json", "1.2.3", None),
        (None, "1.2.3", None),
    ],
)
def test_reads_the_hash_pip_recorded(
    monkeypatch: pytest.MonkeyPatch, record: str | None, version: str, want: str | None
) -> None:
    monkeypatch.setattr(metadata, "distribution", lambda _name: FakeDist(record))
    assert read_recorded_hash(version) == want


def test_no_recorded_hash_when_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> None:
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(metadata, "distribution", missing)
    assert read_recorded_hash("1.2.3") is None


def test_adds_at_the_repo_root_and_is_idempotent(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    sub = repo.root / "pkg"
    sub.mkdir()
    assert main(["install-action", str(sub)]) == 0
    out = capsys.readouterr().out
    assert "added" in out and "v1.2.3" in out and "commit and push" in out
    assert _workflow(repo.root).read_bytes() == action.workflow_text(PIN).encode()
    assert main(["install-action", str(repo.root)]) == 0
    assert "up to date" in capsys.readouterr().out


def test_moves_an_older_release_pin(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    path = _workflow(repo.root)
    path.parent.mkdir(parents=True)
    path.write_text(
        action.workflow_text(action.Pin("v1.0.0", OTHER)), encoding="utf-8", newline="\r\n"
    )
    assert main(["install-action", str(repo.root)]) == 0
    assert "updated the version in" in capsys.readouterr().out
    assert path.read_text("utf-8") == action.workflow_text(PIN)


def test_updates_an_unedited_earlier_template(repo: GitRepo) -> None:
    old = (REPO_ROOT / "tests" / "fixtures" / "workflow-v0.12.yml").read_text("utf-8")
    assert {hashlib.sha256(old.encode()).hexdigest()} == action._EARLIER_TEMPLATES
    path = _workflow(repo.root)
    path.parent.mkdir(parents=True)
    path.write_text(old.replace("v0.0.0", "v0.12.1"), encoding="utf-8")
    assert main(["install-action", str(repo.root)]) == 0
    assert path.read_text("utf-8") == action.workflow_text(PIN)
    path.write_text(old.replace("v0.0.0", "v0.12.1") + "# edited\n", encoding="utf-8")
    assert main(["install-action", str(repo.root)]) == 2


@pytest.mark.parametrize(
    "existing",
    [
        "name: mine\n",
        action.workflow_text(PIN) + "# edited\n",
        action.workflow_text(action.Pin("b" * 40, SHA)),
        action.workflow_text(action.Pin("v1.2.3", OTHER)),
    ],
)
def test_keeps_an_edited_workflow_without_force(
    repo: GitRepo, capsys: pytest.CaptureFixture[str], existing: str
) -> None:
    path = _workflow(repo.root)
    path.parent.mkdir(parents=True)
    path.write_text(existing, encoding="utf-8")
    assert main(["install-action", str(repo.root)]) == 2
    assert "--force" in capsys.readouterr().err
    assert path.read_text("utf-8") == existing
    assert main(["install-action", str(repo.root), "--force"]) == 0
    assert "replaced" in capsys.readouterr().out
    assert path.read_text("utf-8") == action.workflow_text(PIN)


def test_needs_a_git_repository(tmp_path: Path) -> None:
    assert main(["install-action", str(tmp_path)]) == 1
    assert not _workflow(tmp_path).exists()


def test_reports_unreadable_and_unwritable(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _workflow(repo.root)
    path.mkdir(parents=True)
    assert main(["install-action", str(repo.root)]) == 2
    assert "cannot read" in capsys.readouterr().err
    path.rmdir()
    path.parent.rmdir()
    path.parent.write_text("a file, not a folder")
    assert main(["install-action", str(repo.root)]) == 2
    assert "cannot write" in capsys.readouterr().err


def test_refuses_a_link_out_of_the_repo(repo: GitRepo, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (repo.root / ".github").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need extra rights on this system")
    assert main(["install-action", str(repo.root)]) == 2
    assert list(outside.iterdir()) == []
