from __future__ import annotations

import io
import re
import runpy
import sys
import tempfile
import webbrowser
from pathlib import Path

import pytest

import codepicture
from codepicture.cli import main
from tests.conftest import GitRepo


def test_version_is_pep440_like() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+(\.dev\d+)?", codepicture.__version__)


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"codepicture {codepicture.__version__}"


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "usage: codepicture" in out
    assert "codepicture diff [-h]" in out


@pytest.mark.parametrize("flag", ["-h", "-help", "--help"])
def test_help_flags_show_version_commands_and_usage(
    flag: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        main([flag])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert f"codepicture {codepicture.__version__}" in out
    for command, summary in [
        ("diff", "changed functions plus callers"),
        ("map", "module-level map"),
        ("help", "show this help"),
    ]:
        assert re.search(rf"^ +{command} +{summary}", out, re.MULTILINE)
        assert f"codepicture {command} [-h]" in out


def test_help_command_matches_help_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["help"]) == 0
    from_command = capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["--help"])
    assert capsys.readouterr().out == from_command


@pytest.mark.parametrize("command", ["diff", "map", "help"])
def test_help_for_one_command(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["help", command]) == 0
    from_command = capsys.readouterr().out
    assert from_command.startswith(f"usage: codepicture {command} ")
    with pytest.raises(SystemExit) as exc:
        main([command, "-help"])
    assert exc.value.code == 0
    assert capsys.readouterr().out == from_command


def test_help_unknown_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["help", "nope"])
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_module_entry_point(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["codepicture", "--version"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("codepicture", run_name="__main__")
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"codepicture {codepicture.__version__}"


@pytest.mark.parametrize(
    "argv",
    [
        ["diff", "--format", "svg"],
        ["diff", "--artifact-url", "http://example.invalid/a"],
        ["map", "--artifact-url", "https://example.invalid/a"],
        ["diff", "--max-nodes", "0"],
        ["diff", "--depth", "-1"],
        ["diff", "--style", "fancy"],
    ],
)
def test_rejected_flags(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2


def test_diff_refs_to_stdout(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["diff", str(shop.root), "--base", "main"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("%% codepicture diff: Diagram for `")
    assert "vs `main` (merge base `" in out
    assert '["calc_total()"]:::changed' in out
    assert '["legacy_total()"]:::deleted' in out
    assert '["old_entry()"]:::deleted' in out
    assert '["Service.submit_order()"]' in out
    assert '["tax_rate()"]' in out
    assert '-->|"no args<br>() → ~float"|' in out  # calc_total -> tax_rate


def test_no_edge_labels(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["diff", str(shop.root), "--base", "main", "--no-edge-labels"]) == 0
    out = capsys.readouterr().out
    assert "-->|" not in out and " --> " in out


def test_default_base_and_explicit_head(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["diff", str(shop.root), "--head", "main"]) == 0
    out = capsys.readouterr().out
    assert 'empty["No functions changed."]' in out


def test_html_to_stdout(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["diff", str(shop.root), "--base", "main", "--format", "html"]) == 0
    assert capsys.readouterr().out.startswith("<!DOCTYPE html>")


def test_stdout_without_buffer(shop: GitRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = io.StringIO()
    monkeypatch.setattr(sys, "stdout", fake)
    assert main(["diff", str(shop.root), "--base", "main"]) == 0
    assert "flowchart LR" in fake.getvalue()


def test_two_formats_without_out_go_to_temp_with_mermaid_on_stdout(
    shop: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The /code-picture run: files in a temp folder, Mermaid and impact summary printed."""
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix: str(tmp_path / "tmpout"))
    argv = ["diff", str(shop.root), "--base", "main", "--format", "mermaid", "--format", "html"]
    assert main(argv) == 0
    captured = capsys.readouterr()
    assert sorted(p.name for p in (tmp_path / "tmpout").iterdir()) == ["diff.html", "diff.mmd"]
    assert captured.out == (tmp_path / "tmpout" / "diff.mmd").read_text(encoding="utf-8")
    assert "codepicture: Changed (1): shop.billing.calc_total()" in captured.err
    assert (
        "codepicture: Deleted (2): shop.billing.legacy_total(), shop.checkout.old_entry()"
        in captured.err
    )
    assert "codepicture: Affected callers (1): shop.checkout.Service.submit_order()" in captured.err
    assert (
        "codepicture: Calls into (2): shop.billing.apply_discount(), shop.tax.tax_rate()"
        in captured.err
    )
    assert str(tmp_path / "tmpout" / "diff.html") in captured.err
    assert "Unchanged callers of deleted code" not in captured.err


def test_temp_output_without_mermaid_prints_nothing(
    shop: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(webbrowser, "open", lambda url: True)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix: str(tmp_path / "tmpout"))
    assert main(["diff", str(shop.root), "--base", "main", "--format", "html", "--open"]) == 0
    assert capsys.readouterr().out == ""


def test_out_dir_uses_config_formats(
    shop: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out" / "nested"
    assert main(["diff", str(shop.root), "--base", "main", "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["diff.html", "diff.mmd"]
    err = capsys.readouterr().err
    assert "codepicture: wrote" in err
    assert "nodes; 0 calls unresolved" in err
    assert "\r\n" not in (out / "diff.mmd").read_text(encoding="utf-8", errors="strict")


def test_open_writes_html_to_temp_and_opens(
    shop: GitRepo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    opened: list[str] = []

    def fake_open(url: str) -> bool:
        opened.append(url)
        return True

    monkeypatch.setattr(webbrowser, "open", fake_open)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix: str(tmp_path / "tmpout"))
    argv = ["diff", str(shop.root), "--base", "main", "--format", "mermaid", "--open"]
    assert main(argv) == 0
    assert sorted(p.name for p in (tmp_path / "tmpout").iterdir()) == ["diff.html", "diff.mmd"]
    assert opened == [(tmp_path / "tmpout" / "diff.html").resolve().as_uri()]


def test_worktree_mode(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    shop.write(
        "src/shop/tax.py",
        """
        def tax_rate():
            return 0.25
        """,
    )
    shop.write(
        "src/shop/draft.py",
        """
        from shop.billing import calc_total


        def preview(items):
            return calc_total(items)
        """,
    )
    shop.write("src/shop/broken.py", "def half(:\n")
    assert main(["diff", str(shop.root), "--head", "WORKTREE", "--base", "HEAD"]) == 0
    out = capsys.readouterr().out
    assert "Working tree on `" in out and "(uncommitted changes included) vs `HEAD`" in out
    assert '["tax_rate()"]:::changed' in out
    assert '["preview()"]:::added' in out
    assert "1 file skipped (could not read or parse): src/shop/broken.py" in out
    assert "legacy_total" not in out
    assert main(["diff", str(shop.root), "--head", "WORKTREE", "--no-untracked"]) == 0
    out = capsys.readouterr().out
    assert "preview()" not in out
    assert "skipped" not in out
    assert "vs `main`" in out
    assert '["legacy_total()"]:::deleted' in out


def test_config_from_pyproject(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    shop.write(
        "pyproject.toml",
        """
        [tool.codepicture]
        style = "sketch"
        max_nodes = 2
        depth = 0
        base = "main"
        """,
    )
    argv = ["diff", str(shop.root), "--head", "WORKTREE"]
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert out.startswith("---\nconfig:\n  look: handDrawn\n---\n")
    assert "nodes collapsed past the node cap" in out
    assert main([*argv, "--style", "clean", "--max-nodes", "40"]) == 0
    assert capsys.readouterr().out.startswith("%% codepicture diff")


def test_config_error_exits_2(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    shop.write("pyproject.toml", "[tool.codepicture]\nmax_nodes = 'many'\n")
    assert main(["diff", str(shop.root), "--base", "main", "--head", "WORKTREE"]) == 2
    assert "max_nodes must be an integer" in capsys.readouterr().err


def test_git_error_exits_1(shop: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["diff", str(shop.root), "--base", "no-such-branch"]) == 1
    assert "unknown git ref 'no-such-branch'" in capsys.readouterr().err


def test_map(shop: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["map", str(shop.root)]) == 0
    out = capsys.readouterr().out
    assert "%% codepicture map: Repo map at `" in out
    assert 'subgraph g1["shop"]' in out
    assert main(["map", str(shop.root), "--out", str(tmp_path / "m"), "--format", "html"]) == 0
    assert (tmp_path / "m" / "map.html").is_file()


def test_map_without_commits(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.write("a.py", "def f():\n    return 1\n")
    assert main(["map", str(repo.root)]) == 0
    assert "no commits yet" in capsys.readouterr().out


def test_committed_diff_uses_the_settings_of_its_base(
    shop: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["diff", str(shop.root), "--base", "main", "--format", "comment"]
    assert main(argv) == 0
    before = capsys.readouterr().out
    assert "settings" not in before
    shop.write(".codepicture.toml", 'exclude = ["**/billing.py"]\n')
    shop.commit("settings")
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert "`shop.billing.calc_total()`" in out
    assert "codepicture settings differ in this diff; the base's were used" in out
    shop.write(".codepicture.toml", "nonsense = 1\n")
    shop.commit("broken settings")
    assert main(argv) == 0, "settings of the head cannot stop the picture either"
    assert "the base's were used" in capsys.readouterr().out


def test_changed_files_left_out_by_settings_are_listed(
    shop: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    shop.write(".codepicture.toml", 'exclude = ["**/billing.py"]\n')
    assert main(["diff", str(shop.root), "--base", "main", "--head", "WORKTREE"]) == 0
    assert "left out by the settings: src/shop/billing.py" in capsys.readouterr().out
    shop.write(".codepicture.toml", 'languages = ["java"]\nexclude_defaults = false\n')
    assert main(["diff", str(shop.root), "--base", "main", "--head", "WORKTREE"]) == 0
    assert "left out by the settings: src/shop/billing.py" in capsys.readouterr().out
