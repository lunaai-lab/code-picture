"""`--format comment`: the sticky PR comment Markdown (ADR 0002 Decision 1, milestone 3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from codepicture.cli import main
from codepicture.models import ChangeStatus, OverflowRow, View, ViewNode
from codepicture.render import comment
from codepicture.render.comment import MARKER, render_comment
from tests.conftest import GitRepo

URL = "https://github.com/o/r/actions/runs/1/artifacts/2"


def test_comment_for_a_pr(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["diff", str(shop.root), "--base", "main", "--head", "feature"]
    assert main([*argv, "--format", "comment", "--artifact-url", URL]) == 0
    out = capsys.readouterr().out
    assert out.startswith(MARKER + "\n### CodePicture\n\nDiagram for `")
    assert "vs `main`" in out
    assert "```mermaid\nflowchart LR\n" in out
    assert "%%" not in out, "no Mermaid comments in the PR comment"
    assert "handDrawn" not in out
    assert "- Changed (1): shop.billing.calc_total()" in out
    assert "_0 calls unresolved_" in out
    assert f"[Download the interactive HTML diagram]({URL})" in out
    assert out.rstrip().endswith("reply with what was missing.")
    assert "<details>" not in out


def test_comment_style_is_always_clean(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["diff", str(shop.root), "--base", "main", "--head", "feature", "--style", "sketch"]
    assert main([*argv, "--format", "comment"]) == 0
    out = capsys.readouterr().out
    assert "handDrawn" not in out
    assert "Download" not in out


def test_full_sha_base_is_shown_short(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    base = shop.git("rev-parse", "main")
    assert main(["diff", str(shop.root), "--base", base, "--format", "comment"]) == 0
    assert f"vs `{base[:7]}`" in capsys.readouterr().out


def test_out_writes_comment_md(shop: GitRepo, tmp_path: Path) -> None:
    out = tmp_path / "out"
    argv = ["diff", str(shop.root), "--base", "main", "--out", str(out)]
    assert main([*argv, "--format", "comment", "--format", "html", "--max-nodes", "2"]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["comment.md", "diff.html"]
    text = (out / "comment.md").read_text(encoding="utf-8")
    assert "<details>\n<summary>4 more nodes past the node cap</summary>" in text
    assert "| `Service.submit_order()` | `shop.checkout` | unchanged | caller |" in text


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["diff", "--head", "WORKTREE", "--base", "main"], "cannot use --head WORKTREE"),
        (["map"], "diff only"),
    ],
)
def test_comment_rejected_for_worktree_and_map(
    shop: GitRepo, argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    command, *rest = argv
    assert main([command, str(shop.root), *rest, "--format", "comment"]) == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [["diff", "--head", "WORKTREE", "--base", "main"], ["map"]],
)
def test_comment_in_config_is_skipped_for_worktree_and_map(
    shop: GitRepo, tmp_path: Path, argv: list[str]
) -> None:
    shop.write("pyproject.toml", '[tool.codepicture]\nformats = ["comment"]\n')
    out = tmp_path / "out"
    command, *rest = argv
    assert main([command, str(shop.root), *rest, "--out", str(out)]) == 0
    assert [p.name for p in out.iterdir()] == [f"{command}.mmd"]


def test_empty_diff_has_no_diagram(repo: GitRepo) -> None:
    view = View(
        kind="diff", title="Diagram for `abc`", empty_message="No Python functions changed."
    )
    text = render_comment(view)
    assert "```mermaid" not in text
    assert "- No Python functions changed." in text


def _big_view() -> View:
    nodes = [
        ViewNode(f"m.f{i}", f"f{i}()", "m", ChangeStatus.CHANGED, role="changed") for i in range(5)
    ]
    overflow = [
        OverflowRow(f"m.g{i}|x()", "m", ChangeStatus.UNCHANGED, "caller") for i in range(300)
    ]
    return View(kind="diff", title="t", nodes=nodes, overflow=overflow)


def test_cells_escape_pipes() -> None:
    assert "`m.g0\\|x()`" in render_comment(_big_view())


def test_falls_back_to_summary_then_footer(monkeypatch: pytest.MonkeyPatch) -> None:
    view = _big_view()
    full = render_comment(view)
    monkeypatch.setattr(comment, "MAX_COMMENT", len(full) - 1)
    summary_only = render_comment(view)
    assert "too large for a PR comment" in summary_only
    assert "```mermaid" not in summary_only and "<details>" not in summary_only
    assert "- Changed (5):" in summary_only
    monkeypatch.setattr(comment, "MAX_COMMENT", len(summary_only) - 1)
    footer_only = render_comment(view)
    assert "- Changed" not in footer_only
    assert footer_only.startswith(MARKER) and "reply with what was missing." in footer_only
