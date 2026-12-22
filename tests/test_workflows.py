"""The dogfood workflow and the example pilot repos copy must stay the same apart from install."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _body(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    lines = lines[lines.index("on:") :]
    start = next(i for i, line in enumerate(lines) if "- name: Install codepicture" in line)
    end = next(i for i, line in enumerate(lines) if "- name: Draw the HTML diagram" in line)
    return lines[:start] + lines[end:]


def test_example_matches_dogfood_except_install() -> None:
    dogfood = _body(ROOT / ".github" / "workflows" / "codepicture.yml")
    example = _body(ROOT / "examples" / "workflows" / "codepicture.yml")
    assert dogfood == example


def test_comment_job_runs_no_pr_code() -> None:
    text = (ROOT / "examples" / "workflows" / "codepicture.yml").read_text(encoding="utf-8")
    comment_job = text[text.index("  comment:") :]
    assert "pull-requests: write" in comment_job
    assert "actions/checkout" not in comment_job
    assert "codepicture diff" not in comment_job
    assert "pull_request_target" not in text


def test_example_installs_only_checked_files() -> None:
    text = (ROOT / "examples" / "workflows" / "codepicture.yml").read_text(encoding="utf-8")
    pips = [line.strip() for line in text.splitlines() if " pip install" in line]
    assert len(pips) == 2 and "git+" not in text
    assert "--no-index --no-deps" in pips[0] and "--require-hashes" in pips[1]
    assert all(line.startswith("python -I -m pip") for line in pips)
    checked = text.index("sha256sum --strict --check")
    assert text.index('cd "$RUNNER_TEMP"') < checked < text.index("pip install")
