"""Repository text stays visible, inert text in every output (ADR 0009)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from codepicture.cli import main
from codepicture.models import ChangeStatus, View, ViewNode
from codepicture.render.comment import render_comment
from codepicture.render.html import render_html
from codepicture.render.mermaid import escape_label, render_mermaid
from codepicture.textsafe import MAX_NAME, clean, clean_name, code_span, mixes_alphabets
from tests.conftest import GitRepo


@pytest.mark.parametrize(
    "text",
    [
        "plain_name",
        "größe",
        "名前",
        "вычислить_сумму",
        "حساب",
        "می\u200cخواهم",  # Persian needs the zero-width non-joiner
        "क्\u200dष",
        "🖥\ufe0f ok",
        "👩\u200d💻",
        "👩🏽\u200d💻",
    ],
)
def test_clean_keeps_ordinary_text(text: str) -> None:
    assert clean(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a\nb\r\nc\td", "a b c d"),
        ("a\u00a0b\u3000c", "a b c"),
        ("a\rb", "a\\u000db"),
        ("pay\u200b", "pay\\u200b"),  # zero-width space
        ("pay\u200d()", "pay\\u200d()"),  # joiner with nothing to join
        ("\u200dpay", "\\u200dpay"),
        ("a\ufe0fb", "a\\ufe0fb"),
        ("x\u202ey", "x\\u202ey"),  # bidi override
        ("x\u2028y", "x\\u2028y"),
        ("\x1b[31m", "\\u001b[31m"),  # terminal escape
        ("a\u3164b", "a\\u3164b"),  # Hangul filler, a "letter"
        ("a\udce9", "a\\udce9"),  # undecodable byte in a path
        ("a\U000e0041", "a\\u{e0041}"),
        ("a" + "".join(chr(0xE0000 + ord(c)) for c in "hello") + "b", "a[5 hidden characters]b"),
        ("a" + "\U000e0101" * 4, "a[4 hidden characters]"),
    ],
)
def test_clean_shows_hidden_characters(text: str, expected: str) -> None:
    assert clean(text) == expected


def test_clean_name_is_bounded() -> None:
    assert clean_name("x" * MAX_NAME) == "x" * MAX_NAME
    assert clean_name("x" * 5000) == "x" * (MAX_NAME - 3) + "..."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a.b()", "`a.b()`"),
        ("a`b", "``a`b``"),
        ("`a``", "``` `a`` ```"),
        ("", "`  `"),
    ],
)
def test_code_span(text: str, expected: str) -> None:
    assert code_span(text) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("pay()", False),
        ("pаy()", True),  # Cyrillic a
        ("app.ТОР_level()", True),  # an all-Cyrillic word that reads as Latin
        ("app.get_привет()", False),
        ("вычислить_сумму", False),
        ("Δx", False),
        ("alpha_μ", False),
    ],
)
def test_mixes_alphabets(name: str, expected: bool) -> None:
    assert mixes_alphabets(name) is expected


def test_escape_label_covers_mermaid_syntax() -> None:
    assert escape_label("%%{a}%% `b` c\\nd &lt; $$e$$ $HOME") == (
        "#37;#37;{a}#37;#37; #96;b#96; c#92;nd #amp;lt; #36;#36;e#36;#36; $HOME"
    )


HOSTILE = "x\r```\r# Title @someone [l](https://example.invalid) <!-- c --> `%%{init: {}}%%"


def _view() -> View:
    return View(
        kind="diff",
        title="t " + HOSTILE,
        nodes=[ViewNode(HOSTILE, "f()", HOSTILE, ChangeStatus.ADDED, role="changed")],
        skipped=[HOSTILE],
        left_out=[HOSTILE, "b.py"],
    )


def test_comment_keeps_names_in_code() -> None:
    out = render_comment(replace(_view(), title="t"))
    assert "\r" not in out
    assert out.count("\n```") == 2, "only our own fence opens and closes"
    for line in out.splitlines():
        if "@someone" in line and "subgraph" not in line:
            assert "``x\\u000d" in line or "```` x" in line or "````x" in line
    assert "2 changed files left out by the settings: " in out


def test_no_directive_or_hidden_text_in_any_output() -> None:
    page = render_html(_view()).split("<script>")[0]
    diagrams = page[page.index('id="cp-data"') :]
    for out in (render_mermaid(_view()), diagrams):
        assert "%%{" not in out
    assert "\r" not in page


def test_footer_warns_about_look_alike_letters() -> None:
    view = View(kind="map", title="t", nodes=[ViewNode("pаy", "pаy", "")])
    assert view.footer_lines()[1] == (
        "1 name mixes look-alike letters from different alphabets: pаy"
    )
    view.nodes.append(ViewNode("tоp", "tоp", ""))
    assert view.footer_lines()[1].startswith("2 names mix look-alike letters")


def test_errors_are_cleaned(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.write("pyproject.toml", '[tool.codepicture]\n"a\\u202eb" = 1\n')
    repo.commit()
    assert main(["map", str(repo.root)]) == 2
    err = capsys.readouterr().err
    assert "a\\u202eb" in err and "\u202e" not in err
