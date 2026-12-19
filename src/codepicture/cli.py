"""Command-line entry point: `codepicture diff` and `codepicture map`."""

from __future__ import annotations

import argparse
import sys
import tempfile
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from codepicture import __version__, git
from codepicture.config import FORMATS, STYLES, Config, ConfigError, load_config
from codepicture.models import View
from codepicture.pipeline import analyse_diff, analyse_map
from codepicture.render.html import render_html
from codepicture.render.mermaid import render_mermaid

_EXTENSIONS = {"mermaid": "mmd", "html": "html"}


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
        help="ignore new untracked .py files (WORKTREE and map)",
    )
    parser.add_argument(
        "--no-edge-labels",
        action="store_true",
        help="hide call arguments and signatures on edges",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codepicture",
        description="Visualize a Python repo and a PR's changes as call graphs.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="{diff,map}")
    diff = commands.add_parser(
        "diff",
        help="changed functions plus callers and callees between two refs",
        description=(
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
    map_parser = commands.add_parser(
        "map",
        help="module-level map of the repository",
        description="Draw modules with their call and import dependencies.",
    )
    _add_common(map_parser)
    return parser


def _write_stdout(text: str) -> None:
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8"))
        buffer.flush()
    else:
        sys.stdout.write(text)


def _render(view: View, fmt: str, config: Config) -> str:
    if fmt == "html":
        return render_html(view, config.style, labels=config.edge_labels)
    return render_mermaid(view, config.style, labels=config.edge_labels)


def _summary(view: View) -> str:
    nodes = sum(1 for node in view.nodes if not node.collapsed)
    return f"{nodes} nodes; " + "; ".join(view.footer_lines())


def _emit(view: View, config: Config, args: argparse.Namespace) -> int:
    out_dir: Path | None = args.out
    if out_dir is None and not args.open:
        formats = config.formats if config.formats_from_cli else ("mermaid",)
        if len(formats) > 1:
            print("codepicture: error: more than one --format needs --out DIR", file=sys.stderr)
            return 2
        _write_stdout(_render(view, formats[0], config))
        return 0
    formats = config.formats
    if args.open and "html" not in formats:
        formats = (*formats, "html")
    if out_dir is None:
        out_dir = Path(tempfile.mkdtemp(prefix="codepicture-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for fmt in formats:
        target = out_dir / f"{view.kind}.{_EXTENSIONS[fmt]}"
        target.write_text(_render(view, fmt, config), encoding="utf-8", newline="\n")
        written.append(target)
    print(f"codepicture: wrote {', '.join(str(path) for path in written)}", file=sys.stderr)
    print(f"codepicture: {_summary(view)}", file=sys.stderr)
    if args.open:
        html_path = out_dir / f"{view.kind}.html"
        webbrowser.open(html_path.resolve().as_uri())
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    try:
        repo = git.open_repo(Path(args.path))
        config = load_config(repo.project_root).with_overrides(
            formats=args.format,
            style=args.style,
            max_nodes=args.max_nodes,
            depth=getattr(args, "depth", None),
            untracked=False if args.no_untracked else None,
            edge_labels=False if args.no_edge_labels else None,
        )
        if args.command == "diff":
            view = analyse_diff(repo, config, args.base, args.head)
        else:
            view = analyse_map(repo, config)
    except ConfigError as exc:
        print(f"codepicture: error: {exc}", file=sys.stderr)
        return 2
    except git.GitError as exc:
        print(f"codepicture: error: {exc}", file=sys.stderr)
        return 1
    return _emit(view, config, args)
