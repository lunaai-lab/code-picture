"""Make text from the analysed repository safe to show to people and AI agents (ADR 0009).

Names, arguments and paths are written by whoever wrote the code. Renderers pass them
through `clean` first, so nothing invisible reaches a terminal, a PR comment, a page or an
agent: hidden characters are shown as visible escapes instead of being dropped, because
their presence is itself worth seeing. Ordinary text in any language is left alone.
"""

from __future__ import annotations

import re
import unicodedata

MAX_NAME = 160  # longest name shown; longer ones are cut so they cannot carry whole paragraphs
_MAX_SHOWN = 3  # longer runs of hidden characters are counted instead of spelled out

# Invisible although their Unicode category says "letter", "mark" or "symbol".
_BLANKS = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0")
_ZWNJ, _ZWJ, _EMOJI_STYLE = "\u200c", "\u200d", "\ufe0f"
_JOINING = re.compile(r"[\u0600-\u08ff\u0900-\u0dff\u1000-\u109f\u1780-\u17ff]")

# Cyrillic and Greek letters drawn like Latin ones. Letters common in maths (alpha, mu, nu,
# rho, ...) are left out, so `delta_ν` is not reported.
_LOOKALIKES = frozenset("асеорхуіјѕһԁԛԝАВЕКМНОРСТУХІЈЅοΑΒΕΖΗΙΚΜΝΟΡΤΥΧ")
_LETTERS = re.compile(r"[^\W\d_]+")
_LATIN = re.compile(r"[A-Za-z]")


def _joins(text: str, index: int) -> bool:
    """True for a joiner or emoji style mark doing its normal job between visible characters."""
    char = text[index]
    before = text[index - 1] if index else ""
    after = text[index + 1] if index + 1 < len(text) else ""
    if not before:
        return False
    if char == _EMOJI_STYLE:
        return unicodedata.category(before) == "So"
    if char in (_ZWNJ, _ZWJ) and after and _JOINING.match(before) and _JOINING.match(after):
        return True
    emoji = before == _EMOJI_STYLE or unicodedata.category(before) in ("So", "Sk")
    return char == _ZWJ and emoji and bool(after) and unicodedata.category(after) == "So"


def _hidden(text: str, index: int) -> bool:
    char = text[index]
    if char.isascii() and char.isprintable():
        return False
    category = unicodedata.category(char)
    if (
        category[0] == "C"
        or category in ("Zl", "Zp")
        or char in _BLANKS
        or "VARIATION SELECTOR" in unicodedata.name(char, "")
    ):
        return not _joins(text, index)
    return False


def _escape(char: str) -> str:
    code = ord(char)
    return f"\\u{code:04x}" if code <= 0xFFFF else f"\\u{{{code:x}}}"


def clean(text: str) -> str:
    """One line of visible text: every space is ` `, hidden characters look like `\\u200b`."""
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\t", " ")
    if text.isascii() and text.isprintable():
        return text
    out: list[str] = []
    run: list[str] = []

    def flush() -> None:
        if len(run) > _MAX_SHOWN:
            out.append(f"[{len(run)} hidden characters]")
        else:
            out.extend(_escape(char) for char in run)
        run.clear()

    for index, char in enumerate(text):
        if _hidden(text, index):
            run.append(char)
        else:
            flush()
            out.append(" " if unicodedata.category(char) == "Zs" else char)
    flush()
    return "".join(out)


def clean_name(text: str) -> str:
    """`clean`, cut to `MAX_NAME` characters."""
    text = clean(text)
    return text if len(text) <= MAX_NAME else text[: MAX_NAME - 3] + "..."


def code_span(text: str) -> str:
    """A Markdown code span, so links, images, HTML and @mentions in `text` stay inert."""
    text = clean_name(text)
    fence = "`" * (max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    pad = " " if text.startswith("`") or text.endswith("`") or not text.strip() else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def mixes_alphabets(name: str) -> bool:
    """True if a part of a dotted name mixes Latin letters with Cyrillic or Greek look-alikes."""
    for part in re.split(r"[./()\s]+", name):
        runs = _LETTERS.findall(part)
        latin = any(_LATIN.search(run) for run in runs)
        for run in runs:
            if _LATIN.search(run):
                if any(char in _LOOKALIKES for char in run):
                    return True
            elif latin and all(char in _LOOKALIKES for char in run):
                return True
    return False
