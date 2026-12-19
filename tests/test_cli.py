from __future__ import annotations

import re
import runpy
import sys

import pytest

import codepicture
from codepicture.cli import main


def test_version_is_pep440_like() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+(\.dev\d+)?", codepicture.__version__)


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"codepicture {codepicture.__version__}"


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: codepicture" in capsys.readouterr().out


def test_module_entry_point(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["codepicture", "--version"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("codepicture", run_name="__main__")
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"codepicture {codepicture.__version__}"
