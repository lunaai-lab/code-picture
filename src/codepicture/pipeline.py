"""Glue: git snapshots -> graphs -> selected `View` for `diff` and `map`."""

from __future__ import annotations

from codepicture import git
from codepicture.config import Config
from codepicture.denylist import build_denylist
from codepicture.diff_mapper import build_diff_graph
from codepicture.graph import build_graph
from codepicture.languages import selected
from codepicture.models import Graph, View
from codepicture.selector import select_diff, select_map


def _graph(snapshot: git.Snapshot, config: Config, denylist: frozenset[str]) -> Graph:
    graph = build_graph(
        snapshot.files,
        exclude=config.exclude,
        src_roots=config.src_roots,
        denylist=denylist,
        languages=selected(config.languages),
        exclude_defaults=config.exclude_defaults,
    )
    graph.skipped = sorted(set(graph.skipped) | set(snapshot.unreadable))
    return graph


def analyse_diff(repo: git.Repo, config: Config, base: str | None, head: str) -> View:
    base_ref = base or git.default_base(repo, config.base)
    base_commit = git.resolve_commit(repo, base_ref)
    if base_ref == base_commit:  # a full SHA, as the Action passes: show it short
        base_ref = git.short_sha(repo, base_commit)
    denylist = build_denylist(config.denylist_extra)
    untracked: list[str] = []
    if head == git.WORKTREE:
        head_commit = git.resolve_commit(repo, "HEAD")
        common = git.merge_base(repo, base_commit, head_commit)
        head_snapshot, untracked = git.read_worktree(repo, config.untracked)
        changed, hunks = git.diff(repo, common, None)
        title = (
            f"Working tree on `{git.short_sha(repo, head_commit)}` "
            f"(uncommitted changes included) vs `{base_ref}`"
        )
    else:
        head_commit = git.resolve_commit(repo, head)
        common = git.merge_base(repo, base_commit, head_commit)
        head_snapshot = git.read_commit(repo, head_commit)
        changed, hunks = git.diff(repo, common, head_commit)
        title = (
            f"Diagram for `{git.short_sha(repo, head_commit)}` vs `{base_ref}` "
            f"(merge base `{git.short_sha(repo, common)}`)"
        )
    base_graph = _graph(git.read_commit(repo, common), config, denylist)
    head_graph = _graph(head_snapshot, config, denylist)
    diff_graph = build_diff_graph(base_graph, head_graph, changed, hunks, set(untracked), denylist)
    return select_diff(
        diff_graph,
        max_nodes=config.max_nodes,
        depth=config.depth,
        title=title,
        external=config.external,
    )


def analyse_map(repo: git.Repo, config: Config) -> View:
    snapshot, _ = git.read_worktree(repo, config.untracked)
    graph = _graph(snapshot, config, build_denylist(config.denylist_extra))
    try:
        title = (
            f"Repo map at `{git.short_sha(repo, git.resolve_commit(repo, 'HEAD'))}` (working tree)"
        )
    except git.GitError:
        title = "Repo map (working tree, no commits yet)"
    return select_map(graph, max_nodes=config.max_nodes, title=title, external=config.external)
