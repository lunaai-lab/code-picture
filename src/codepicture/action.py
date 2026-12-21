"""`codepicture install-action`: add the CodePicture GitHub Action to a repository.

Writes `.github/workflows/codepicture.yml` from the packaged copy of
`examples/workflows/codepicture.yml`, pinned to one codepicture release. Local file only:
nothing is committed, pushed or downloaded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

WORKFLOW_PATH = (".github", "workflows", "codepicture.yml")
# The first release that has `--format comment`, which the workflow runs.
FIRST_VERSION = (0, 5, 0)

_REF_LINE = re.compile(r'(?m)^( +CODEPICTURE_REF: )"([^"\n]*)"')
_RELEASE_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
_REF = re.compile(r"[0-9A-Za-z][0-9A-Za-z._/-]*")


class ActionError(Exception):
    """The workflow could not be added. The CLI exits with status 2."""


@dataclass(frozen=True)
class Written:
    path: Path
    state: str  # "added", "unchanged", "repinned" or "replaced"
    ref: str


def release_ref(version: str) -> str:
    """The tag to pin for this codepicture version.

    Builds from source carry the unstamped version on `main`, which names an old release
    without the Action, so they need an explicit ref.
    """
    match = _RELEASE_TAG.fullmatch(f"v{version}")
    if match is None or tuple(int(part) for part in match.groups()) < FIRST_VERSION:
        raise ActionError(
            f"codepicture {version} is not a release with the Action; "
            "pass --ref with a release tag or commit SHA"
        )
    return f"v{version}"


def workflow_text(ref: str) -> str:
    """The packaged workflow, pinned to `ref`."""
    # The ref ends up in YAML and in a shell command, so only plain ref characters pass.
    if not _REF.fullmatch(ref):
        raise ActionError(f"--ref {ref!r} is not a release tag or commit SHA")
    source = resources.files("codepicture") / "assets" / "workflow" / "codepicture.yml"
    return _pin(source.read_text("utf-8"), ref)


def _pin(text: str, ref: str) -> str:
    return _REF_LINE.sub(rf'\g<1>"{ref}"', text)


def _only_older_pin(current: str, text: str, ref: str) -> bool:
    """True when `current` is our workflow, pinned to another release tag.

    A commit SHA or branch was chosen by hand, so it counts as an edit.
    """
    match = _REF_LINE.search(current)
    return (
        match is not None
        and _RELEASE_TAG.fullmatch(match.group(2)) is not None
        and _pin(current, ref) == text
    )


def install(root: Path, ref: str, *, force: bool) -> Written:
    """Write the workflow into the repository at `root`. Refuses to replace local edits."""
    text = workflow_text(ref)
    path = root.joinpath(*WORKFLOW_PATH)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ActionError(f"{path} is a link to outside the repository")
    state = "added"
    if path.exists():
        try:
            current = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ActionError(f"cannot read {path}: {exc}") from exc
        if current == text:
            return Written(path, "unchanged", ref)
        if _only_older_pin(current, text, ref):
            state = "repinned"
        elif force:
            state = "replaced"
        else:
            raise ActionError(
                f"{path} already exists and differs from this version's workflow; "
                "left as it is (codepicture install-action --force replaces it)"
            )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise ActionError(f"cannot write {path}: {exc}") from exc
    return Written(path, state, ref)
