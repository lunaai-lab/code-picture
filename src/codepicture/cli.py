"""Command-line entry point: `codepicture diff` and `codepicture map`."""

from __future__ import annotations

import argparse
import sys
import tempfile
import webbrowser
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from codepicture import __version__, action, git, skill
from codepicture.config import FORMATS, STYLES, Config, ConfigError, load_config, read_config
from codepicture.models import View
from codepicture.pipeline import analyse_diff, analyse_map
from codepicture.render.comment import render_comment
from codepicture.render.html import render_html
from codepicture.render.mermaid import render_mermaid
from codepicture.render.summary import impact_lines
from codepicture.textsafe import clean

_EXTENSIONS = {"mermaid": "mmd", "html": "html", "comment": "md"}


def _file_name(kind: str, fmt: str) -> str:
    """`diff.mmd`, `diff.html`, `map.*`; the PR comment is always `comment.md`."""
    return "comment.md" if fmt == "comment" else f"{kind}.{_EXTENSIONS[fmt]}"


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _non_negative(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return number


def _artifact_url(value: str) -> str:
    if (
        value
        and not value.startswith("https://")
        or any(c.isspace() or c in "()<>[]" for c in value)
    ):
        raise argparse.ArgumentTypeError("must be an https:// URL without spaces or brackets")
    return value


def _check_comment(args: argparse.Namespace, config: Config) -> Config:
    """PR comments describe two committed SHAs (ADR 0003, Decision 1).

    `--format comment` with `map` or `--head WORKTREE` is an error; `comment` in the config
    `formats` is just left out there.
    """
    if "comment" not in config.formats:
        return config
    if args.command == "map":
        reason = "--format comment is for diff only, not map"
    elif args.head == git.WORKTREE:
        reason = "--format comment needs committed refs; it cannot use --head WORKTREE"
    else:
        return config
    if config.formats_from_cli:
        raise ConfigError(reason)
    kept = tuple(fmt for fmt in config.formats if fmt != "comment") or ("mermaid",)
    return replace(config, formats=kept)


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", nargs="?", default=".", help="repository folder (default: .)")
    parser.add_argument(
        "--format",
        action="append",
        choices=FORMATS,
        help="output format, repeatable (default: mermaid on stdout; config formats with --out)",
    )
    parser.add_argument("--style", choices=STYLES, help="clean (default) or sketch")
    parser.add_argument("--max-nodes", type=_positive, help="node cap before collapsing (40)")
    parser.add_argument("--out", type=Path, help="write files to this folder instead of stdout")
    parser.add_argument("--open", action="store_true", help="open the HTML in the default browser")
    parser.add_argument(
        "--no-untracked",
        action="store_true",
        help="ignore new untracked source files (WORKTREE and map)",
    )
    parser.add_argument(
        "--no-edge-labels",
        action="store_true",
        help="hide call arguments and signatures on edges",
    )
    parser.add_argument(
        "--no-external",
        action="store_true",
        help="do not highlight network, process, shell, file, database and env access",
    )


_HELP_FLAGS = ("-h", "-help", "--help")
_DESCRIPTION = "Visualize a Python repo and a PR's changes as call graphs."


def _add_help(parser: argparse.ArgumentParser) -> None:
    """`-h`, `--help` and the single-dash `-help` all print help and exit."""
    parser.add_argument(*_HELP_FLAGS, action="help", help="show this help message and exit")


def _new_parser(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    name: str,
    summary: str,
    description: str,
) -> argparse.ArgumentParser:
    parser = commands.add_parser(name, add_help=False, help=summary, description=description)
    _add_help(parser)
    return parser


def _usage_epilog(subparsers: dict[str, argparse.ArgumentParser]) -> str:
    lines = ["command usage:"]
    for parser in subparsers.values():
        first, *rest = parser.format_usage().removeprefix("usage: ").strip().splitlines()
        lines.append("  " + first)
        lines.extend("      " + line.strip() for line in rest)
    lines += ["", "Run 'codepicture help COMMAND' or 'codepicture COMMAND -h' for all options."]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codepicture",
        description=f"codepicture {__version__}: {_DESCRIPTION}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
    )
    _add_help(parser)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", title="commands")
    diff = _new_parser(
        commands,
        "diff",
        "changed functions plus callers and callees between two refs",
        (
            "Draw changed, added and deleted functions plus their callers and callees. "
            "--head WORKTREE includes staged, unstaged and untracked changes."
        ),
    )
    _add_common(diff)
    diff.add_argument(
        "--base",
        help="base ref (default: config base, origin/HEAD, origin/main, main, origin/master, master)",
    )
    diff.add_argument("--head", default="HEAD", help="head ref or WORKTREE (default: HEAD)")
    diff.add_argument("--depth", type=_non_negative, help="caller/callee hops (default: 1)")
    diff.add_argument(
        "--artifact-url",
        type=_artifact_url,
        default="",
        help="workflow artifact link shown in --format comment",
    )
    map_parser = _new_parser(
        commands,
        "map",
        "module-level map of the repository",
        "Draw modules with their call and import dependencies.",
    )
    _add_common(map_parser)
    install = _new_parser(
        commands,
        "install-skill",
        "install the /code-picture command for Claude Code, Copilot, Gemini CLI and Antigravity",
        (
            "Copy the /code-picture agent skill to user skill folders (~/.claude/skills, "
            "~/.copilot/skills, ~/.gemini/skills, ~/.gemini/config/skills) with --scope user, "
            "or into the repository with --scope project."
        ),
    )
    install.add_argument(
        "path", nargs="?", default=".", help="repository folder for --scope project (default: .)"
    )
    install.add_argument(
        "--agent",
        choices=skill.AGENTS,
        default="all",
        help="claude, copilot, gemini, antigravity or all (default)",
    )
    install.add_argument(
        "--scope",
        choices=skill.SCOPES,
        default="user",
        help=(
            "user: every repo (default); project: this repo's .claude/skills, "
            ".github/skills, .gemini/skills or .agents/skills"
        ),
    )
    install.add_argument("--force", action="store_true", help="replace an edited skill file")
    install_action = _new_parser(
        commands,
        "install-action",
        "add the pull request GitHub Action to a repository",
        (
            "Write .github/workflows/codepicture.yml into the repository, pinned to this "
            "codepicture release and the SHA-256 of its wheel. The file is only written locally: "
            "commit and push it to turn the Action on. An edited workflow is never replaced without --force."
        ),
    )
    install_action.add_argument(
        "path", nargs="?", default=".", help="repository folder (default: .)"
    )
    install_action.add_argument(
        "--ref", metavar="TAG", help="codepicture release tag to pin (default: this release)"
    )
    install_action.add_argument(
        "--sha256",
        metavar="HASH",
        help=(
            "SHA-256 of that release's wheel, from SHA256SUMS inside the release archive "
            "(default: the wheel this codepicture was installed from)"
        ),
    )
    install_action.add_argument(
        "--force", action="store_true", help="replace an edited workflow file"
    )
    subparsers = {
        "diff": diff,
        "map": map_parser,
        "install-skill": install,
        "install-action": install_action,
    }
    help_parser = _new_parser(
        commands,
        "help",
        "show this help, or the full help of one command",
        "Show the overview, or every option of one command.",
    )
    help_parser.add_argument(
        "topic",
        nargs="?",
        choices=(*subparsers, "help"),
        metavar="COMMAND",
        help="diff, map, install-skill or install-action",
    )
    subparsers["help"] = help_parser
    parser.epilog = _usage_epilog(subparsers)
    parser.set_defaults(_subparsers=subparsers)
    return parser


def _write_stdout(text: str) -> None:
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8"))
        buffer.flush()
    else:
        sys.stdout.write(text)


def _render(view: View, fmt: str, config: Config, artifact_url: str = "") -> str:
    if fmt == "comment":
        return render_comment(view, artifact_url=artifact_url, labels=config.edge_labels)
    if fmt == "html":
        return render_html(view, config.style, labels=config.edge_labels)
    return render_mermaid(view, config.style, labels=config.edge_labels)


def _report(view: View, written: list[Path]) -> None:
    print(f"codepicture: wrote {', '.join(str(path) for path in written)}", file=sys.stderr)
    for line in impact_lines(view):
        print(f"codepicture: {line}", file=sys.stderr)
    nodes = sum(1 for node in view.nodes if not node.collapsed)
    print(f"codepicture: {nodes} nodes; " + "; ".join(view.footer_lines()), file=sys.stderr)


def _emit(view: View, config: Config, args: argparse.Namespace) -> int:
    out_dir: Path | None = args.out
    if out_dir is None and not args.open:
        formats = config.formats if config.formats_from_cli else ("mermaid",)
        if len(formats) == 1:
            _write_stdout(_render(view, formats[0], config, getattr(args, "artifact_url", "")))
            return 0
    else:
        formats = config.formats
    if args.open and "html" not in formats:
        formats = (*formats, "html")
    # Without --out, several formats (or --open) go to a fresh temp folder, never into the
    # repo, and the Mermaid also goes to stdout so callers such as /code-picture need not
    # read the file (ADR 0003, Decision 2).
    to_temp = out_dir is None
    if out_dir is None:
        out_dir = Path(tempfile.mkdtemp(prefix="codepicture-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    rendered: dict[str, str] = {}
    for fmt in formats:
        target = out_dir / _file_name(view.kind, fmt)
        rendered[fmt] = _render(view, fmt, config, getattr(args, "artifact_url", ""))
        target.write_text(rendered[fmt], encoding="utf-8", newline="\n")
        written.append(target)
    if to_temp and "mermaid" in rendered:
        _write_stdout(rendered["mermaid"])
    _report(view, written)
    if args.open:
        html_path = out_dir / f"{view.kind}.html"
        webbrowser.open(html_path.resolve().as_uri())
    return 0


_RELOAD_HINTS = {
    "copilot": "in Copilot CLI run /skills reload; in VS Code reload the window.",
    "gemini": "in Gemini CLI run /skills reload (or start a new session).",
    "antigravity": (
        "in Antigravity CLI run /skills reload (the App picks it up on the next turn)."
    ),
    "all": (
        "in Copilot CLI, Gemini CLI or Antigravity CLI run /skills reload; "
        "in VS Code reload the window."
    ),
}


def _install_skill(args: argparse.Namespace) -> int:
    project_root: Path | None = None
    if args.scope == "project":
        project_root = git.open_repo(Path(args.path)).root
    paths = skill.targets(args.agent, args.scope, home=Path.home(), project_root=project_root)
    for result in skill.install(paths, force=args.force):
        verb = {"written": "installed", "replaced": "replaced", "unchanged": "up to date"}
        print(f"codepicture: {verb[result.state]}: {result.path}")
    print(
        "codepicture: type /code-picture in Claude Code, GitHub Copilot, Gemini CLI or Antigravity."
    )
    hint = _RELOAD_HINTS.get(args.agent)
    if hint:
        print(f"codepicture: {hint}")
    return 0


def _install_action(args: argparse.Namespace) -> int:
    root = git.open_repo(Path(args.path)).root
    pin = action.choose_pin(__version__, args.ref, args.sha256)
    result = action.install(root, pin, force=args.force)
    if result.state == "unchanged":
        print(f"codepicture: up to date: {result.path} ({result.ref})")
        return 0
    verb = {"added": "added", "replaced": "replaced", "repinned": "updated the version in"}
    print(f"codepicture: {verb[result.state]} {result.path} (codepicture {result.ref})")
    print(
        "codepicture: commit and push this file to turn the Action on; pull requests that "
        "touch Python, Java, C# or Rust then get a picture."
    )
    return 0


def _committed_config(repo: git.Repo, args: argparse.Namespace) -> tuple[Config, str]:
    """Settings for a diff between commits: the base's, so a change cannot hide itself.

    Also returns a footer note when the head has other settings (ADR 0009). Without --base,
    the `base` setting on disk still picks the base; the title shows which one it was.
    """
    if args.base is None:
        args.base = git.default_base(repo, load_config(repo.project_root).base)
    base, head = (git.resolve_commit(repo, ref) for ref in (args.base, args.head))
    config = read_config(lambda name: git.read_file(repo, base, name))
    try:
        same = read_config(lambda name: git.read_file(repo, head, name)) == config
    except ConfigError:
        same = False
    return config, "" if same else "codepicture settings differ in this diff; the base's were used"


def _error(exc: Exception) -> None:
    text = " ".join(clean(line) for line in str(exc).splitlines())
    print(f"codepicture: error: {text}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "help":
        target = args._subparsers[args.topic] if args.topic else parser
        target.print_help()
        return 0
    try:
        if args.command == "install-skill":
            return _install_skill(args)
        if args.command == "install-action":
            return _install_action(args)
        repo = git.open_repo(Path(args.path))
        note = ""
        if args.command == "diff" and args.head != git.WORKTREE:
            config, note = _committed_config(repo, args)
        else:
            config = load_config(repo.project_root)
        config = config.with_overrides(
            formats=args.format,
            style=args.style,
            max_nodes=args.max_nodes,
            depth=getattr(args, "depth", None),
            untracked=False if args.no_untracked else None,
            edge_labels=False if args.no_edge_labels else None,
            external=False if args.no_external else None,
        )
        config = _check_comment(args, config)
        if args.command == "diff":
            view = analyse_diff(repo, config, args.base, args.head)
            if note:
                view.notes.append(note)
        else:
            view = analyse_map(repo, config)
    except (ConfigError, skill.SkillError, action.ActionError) as exc:
        _error(exc)
        return 2
    except git.GitError as exc:
        _error(exc)
        return 1
    return _emit(view, config, args)
