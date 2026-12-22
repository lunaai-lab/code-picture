"""`codepicture install-action`: add the CodePicture GitHub Action to a repository.

Writes `.github/workflows/codepicture.yml` from the packaged copy of
`examples/workflows/codepicture.yml`, pinned to one codepicture release and the SHA-256 of
its wheel. Local file only: nothing is committed, pushed or downloaded.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from importlib import metadata, resources
from pathlib import Path

WORKFLOW_PATH = (".github", "workflows", "codepicture.yml")
# The first release whose wheel holds the parsers' hash list, which the workflow reads.
FIRST_VERSION = (0, 13, 0)

_REF_LINE = re.compile(r'(?m)^( +CODEPICTURE_REF: )"([^"\n]*)"')
_SHA_LINE = re.compile(r'(?m)^( +CODEPICTURE_SHA256: )"([^"\n]*)"')
_RELEASE_TAG = re.compile(r"v([0-9]+)\.([0-9]+)\.([0-9]+)")
_SHA256 = re.compile(r"[0-9a-f]{64}")
# SHA-256 of earlier templates (as shipped, with "v0.0.0"), so that an unedited copy is
# updated without --force. v0.12.0 to v0.12.2:
_EARLIER_TEMPLATES = frozenset({"6acd67835a786382d3b5c6c4cbf2ab9f08a4180366f5abefa188810776d9b005"})


class ActionError(Exception):
    """The workflow could not be added. The CLI exits with status 2."""


@dataclass(frozen=True)
class Pin:
    """What the workflow installs: a release tag and the SHA-256 of that release's wheel."""

    ref: str
    sha256: str


_NO_PIN = Pin("v0.0.0", "0" * 64)  # what the template holds


@dataclass(frozen=True)
class Written:
    path: Path
    state: str  # "added", "unchanged", "repinned" or "replaced"
    ref: str


def installed_wheel_sha256(version: str) -> str | None:
    """SHA-256 of the wheel this codepicture was installed from, if pip recorded it.

    pip writes it to `direct_url.json` (PEP 610) when it installs from a file, as
    `install.py` does.
    """
    try:
        dist = metadata.distribution("codepicture")
        record = json.loads(dist.read_text("direct_url.json") or "{}")
        digest = record["archive_info"]["hashes"]["sha256"]
        is_wheel = record["url"].endswith(".whl")
    except (metadata.PackageNotFoundError, ValueError, KeyError, TypeError, AttributeError):
        return None
    # Run from source, the metadata can belong to another installed copy.
    return digest if is_wheel and dist.version == version and isinstance(digest, str) else None


def choose_pin(version: str, ref: str | None, sha256: str | None) -> Pin:
    """The release to pin: the running one, or the one named by --ref and --sha256."""
    own = f"v{version}"
    match = _RELEASE_TAG.fullmatch(ref if ref is not None else own)
    if match is None and ref is not None:
        raise ActionError(f"--ref {ref!r} is not a release tag such as v1.2.3")
    # Builds from source carry the unstamped version on `main`, which names an old release.
    # Named by --ref, the running version is fine: its wheel has what the workflow needs.
    if match is None or (
        ref != own and tuple(int(part) for part in match.groups()) < FIRST_VERSION
    ):
        first = ".".join(map(str, FIRST_VERSION))
        raise ActionError(
            f"codepicture {(ref or own).removeprefix('v')} is not a release this workflow can "
            f"install; pass --ref and --sha256 for v{first} or newer"
        )
    tag = match.group(0)
    if sha256 is None and tag == own:
        sha256 = installed_wheel_sha256(version)
    if sha256 is None:
        raise ActionError(
            f"the SHA-256 of the {tag} wheel is not known here; pass --sha256 with the "
            "wheel's line from the SHA256SUMS file inside that release's archive"
        )
    # Both values end up in YAML and in a shell command, so only the exact forms pass.
    if not _SHA256.fullmatch(sha256):
        raise ActionError(f"{sha256!r} is not a SHA-256 (64 characters, 0-9 and a-f)")
    return Pin(tag, sha256)


def _template() -> str:
    source = resources.files("codepicture") / "assets" / "workflow" / "codepicture.yml"
    return source.read_text("utf-8")


def workflow_text(pin: Pin) -> str:
    """The packaged workflow, pinned to `pin`."""
    return _pin(_template(), pin)


def _pin(text: str, pin: Pin) -> str:
    text = _REF_LINE.sub(rf'\g<1>"{pin.ref}"', text)
    return _SHA_LINE.sub(rf'\g<1>"{pin.sha256}"', text)


def _only_other_release(current: str, pin: Pin) -> bool:
    """True when `current` is our workflow, unedited, pinned to another release tag.

    A commit SHA or branch was chosen by hand, so it counts as an edit. So does another hash
    for the same release: a release never changes, so one of the two is wrong.
    """
    match = _REF_LINE.search(current)
    if match is None or not _RELEASE_TAG.fullmatch(match.group(2)):
        return False
    unpinned = _pin(current, _NO_PIN)
    if hashlib.sha256(unpinned.encode("utf-8")).hexdigest() in _EARLIER_TEMPLATES:
        return True
    return match.group(2) != pin.ref and unpinned == _template()


def install(root: Path, pin: Pin, *, force: bool) -> Written:
    """Write the workflow into the repository at `root`. Refuses to replace local edits."""
    text = workflow_text(pin)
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
            return Written(path, "unchanged", pin.ref)
        if _only_other_release(current, pin):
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
    return Written(path, state, pin.ref)
