"""`codepicture install-action` and the packaged GitHub Action workflow."""

from __future__ import annotations

from pathlib import Path

import pytest

import codepicture.cli
from codepicture import action
from codepicture.cli import main
from tests.conftest import GitRepo

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def released(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(codepicture.cli, "__version__", "1.2.3")


def _workflow(root: Path) -> Path:
    return root / ".github" / "workflows" / "codepicture.yml"


def test_packaged_workflow_matches_the_example() -> None:
    packaged = REPO_ROOT / "src" / "codepicture" / "assets" / "workflow" / "codepicture.yml"
    example = REPO_ROOT / "examples" / "workflows" / "codepicture.yml"
    assert packaged.read_text(encoding="utf-8") == example.read_text(encoding="utf-8")


def test_pins_this_release_and_changes_nothing_else() -> None:
    example = (REPO_ROOT / "examples" / "workflows" / "codepicture.yml").read_text("utf-8")
    assert action.workflow_text("v1.2.3") == example.replace('"v0.0.0"', '"v1.2.3"')
    assert example.count('"v0.0.0"') == 1


@pytest.mark.parametrize("version", ["0.1.0", "0.4.9", "1.2.3.dev1", "unknown"])
def test_source_build_needs_a_ref(
    repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    version: str,
) -> None:
    monkeypatch.setattr(codepicture.cli, "__version__", version)
    assert main(["install-action", str(repo.root)]) == 2
    assert "pass --ref" in capsys.readouterr().err
    assert not _workflow(repo.root).exists()
    assert main(["install-action", str(repo.root), "--ref", "a" * 40]) == 0
    assert f'CODEPICTURE_REF: "{"a" * 40}"' in _workflow(repo.root).read_text("utf-8")


@pytest.mark.parametrize("ref", ["", "-x", 'v1" ; id', "v1 b", "$(id)", "v1\n"])
def test_rejects_unsafe_refs(repo: GitRepo, ref: str) -> None:
    assert main(["install-action", str(repo.root), f"--ref={ref}"]) == 2
    assert not _workflow(repo.root).exists()


def test_adds_at_the_repo_root_and_is_idempotent(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    sub = repo.root / "pkg"
    sub.mkdir()
    assert main(["install-action", str(sub)]) == 0
    out = capsys.readouterr().out
    assert "added" in out and "v1.2.3" in out and "commit and push" in out
    assert _workflow(repo.root).read_bytes() == action.workflow_text("v1.2.3").encode()
    assert main(["install-action", str(repo.root)]) == 0
    assert "up to date" in capsys.readouterr().out


def test_moves_an_older_release_pin(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    path = _workflow(repo.root)
    path.parent.mkdir(parents=True)
    path.write_text(action.workflow_text("v1.0.0"), encoding="utf-8", newline="\r\n")
    assert main(["install-action", str(repo.root)]) == 0
    assert "updated the version in" in capsys.readouterr().out
    assert path.read_text("utf-8") == action.workflow_text("v1.2.3")


@pytest.mark.parametrize(
    "existing",
    ["name: mine\n", action.workflow_text("v1.2.3") + "# edited\n", action.workflow_text("b" * 40)],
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
    assert path.read_text("utf-8") == action.workflow_text("v1.2.3")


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
