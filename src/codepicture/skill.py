"""`codepicture install-skill`: install the `/code-picture` agent skill (ADR 0006, ADR 0008)."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path

AGENTS = ("claude", "copilot", "gemini", "antigravity", "all")
SCOPES = ("user", "project")
SKILL_NAME = "code-picture"

_USER_DIRS: dict[str, tuple[str, ...]] = {
    "claude": (".claude", "skills"),
    "copilot": (".copilot", "skills"),
    "gemini": (".gemini", "skills"),
    "antigravity": (".gemini", "config", "skills"),
}
_PROJECT_DIRS: dict[str, tuple[str, ...]] = {
    "claude": (".claude", "skills"),
    "copilot": (".github", "skills"),
    "gemini": (".gemini", "skills"),
    "antigravity": (".agents", "skills"),
}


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
    agents: tuple[str, ...]
    if scope == "user":
        base, dirs = home, _USER_DIRS
        agents = tuple(_USER_DIRS) if agent == "all" else (agent,)
    elif scope == "project":
        if project_root is None:
            raise SkillError("--scope project needs a git repository")
        # Two copies for `all`: `.claude/skills` covers Claude Code and Copilot, while
        # `.agents/skills` covers Antigravity and Gemini CLI without adding redundant
        # `.github/skills` or `.gemini/skills` copies (ADR 0006, ADR 0008).
        base, dirs = project_root, _PROJECT_DIRS
        agents = ("claude", "antigravity") if agent == "all" else (agent,)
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
