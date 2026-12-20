"""`codepicture install-skill`: copy the `/code-picture` agent skill into place (ADR 0006)."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path

AGENTS = ("claude", "copilot", "all")
SCOPES = ("user", "project")
SKILL_NAME = "code-picture"

_USER_DIRS = {"claude": (".claude", "skills"), "copilot": (".copilot", "skills")}
_PROJECT_DIRS = {"claude": (".claude", "skills"), "copilot": (".github", "skills")}


class SkillError(Exception):
    """The skill could not be installed. The CLI exits with status 2."""


@dataclass(frozen=True)
class Installed:
    path: Path
    state: str  # "written", "unchanged" or "replaced"


def skill_text() -> str:
    """The packaged `SKILL.md`."""
    source = resources.files("codepicture") / "assets" / "skill" / SKILL_NAME / "SKILL.md"
    return source.read_text("utf-8")


def targets(agent: str, scope: str, *, home: Path, project_root: Path | None) -> list[Path]:
    """Where `install-skill` writes for one `--agent` and `--scope`."""
    if agent not in AGENTS:
        raise SkillError(f"unknown agent {agent!r}; choose from {', '.join(AGENTS)}")
    if scope == "user":
        base, dirs = home, _USER_DIRS
        agents = ("claude", "copilot") if agent == "all" else (agent,)
    elif scope == "project":
        if project_root is None:
            raise SkillError("--scope project needs a git repository")
        # One copy for `all`: Claude Code and Copilot both read .claude/skills, and two copies
        # could list /code-picture twice in Copilot CLI (ADR 0006, Decision 4).
        base, dirs = project_root, _PROJECT_DIRS
        agents = ("claude",) if agent == "all" else (agent,)
    else:
        raise SkillError(f"unknown scope {scope!r}; choose from {', '.join(SCOPES)}")
    return [base.joinpath(*dirs[name], SKILL_NAME, "SKILL.md") for name in agents]


def install(paths: list[Path], *, force: bool) -> list[Installed]:
    """Write the skill to every path. Refuses all writes if any target has local edits."""
    text = skill_text()
    states: list[str] = []
    blocked: list[Path] = []
    for path in paths:
        if not path.exists():
            states.append("written")
            continue
        try:
            current = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise SkillError(f"cannot read {path}: {exc}") from exc
        if current == text:
            states.append("unchanged")
        else:
            states.append("replaced")
            blocked.append(path)
    if blocked and not force:
        names = ", ".join(str(path) for path in blocked)
        raise SkillError(f"{names} differs from this version's skill; rerun with --force")
    for path, state in zip(paths, states, strict=True):
        if state != "unchanged":
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8", newline="\n")
            except OSError as exc:
                raise SkillError(f"cannot write {path}: {exc}") from exc
    return [Installed(path, state) for path, state in zip(paths, states, strict=True)]
