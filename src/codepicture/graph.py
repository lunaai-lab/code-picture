"""Build one call `Graph` from a snapshot, whatever the languages in it."""

from __future__ import annotations

from codepicture.config import is_excluded
from codepicture.languages import LANGUAGES, LanguageParser
from codepicture.models import CallSite, Edge, EdgeKind, Graph, ModuleInfo, Unresolved


def build_graph(
    files: dict[str, bytes],
    *,
    exclude: tuple[str, ...],
    src_roots: tuple[str, ...],
    denylist: frozenset[str],
    languages: tuple[LanguageParser, ...] = LANGUAGES,
    exclude_defaults: bool = True,
) -> Graph:
    """Parse and resolve one snapshot (project-relative path to bytes).

    `denylist` holds extra names (such as `denylist_extra`) added to each language's own
    base denylist. Calls are resolved within one language; cross-language calls are not drawn.
    """
    graph = Graph()
    for lang in languages:
        patterns = (*lang.default_excludes, *exclude) if exclude_defaults else exclude
        kept = {
            path: data
            for path, data in files.items()
            if path.endswith(lang.extensions) and not is_excluded(path, patterns)
        }
        if not kept:
            continue
        if not lang.available():
            noun = "file" if len(kept) == 1 else "files"
            graph.notes.append(
                f"{len(kept)} {lang.label} {noun} skipped: install `codepicture[{lang.extra}]`"
            )
            continue
        _add_language(graph, lang, kept, src_roots, lang.base_denylist() | denylist)
    graph.skipped.sort()
    return graph


def _add_language(
    graph: Graph,
    lang: LanguageParser,
    files: dict[str, bytes],
    src_roots: tuple[str, ...],
    denylist: frozenset[str],
) -> None:
    modules: dict[str, ModuleInfo] = {}
    for path, (name, is_package) in lang.module_names(files, src_roots).items():
        info = lang.parse(path, files[path], name, is_package)
        if info is None:
            graph.skipped.append(path)
            continue
        modules[name] = info
        graph.symbols.update(info.symbols)
    graph.modules.update(modules)
    resolver = lang.resolver(modules, denylist)
    for info in modules.values():
        for call in info.calls:
            outcome = resolver.resolve_call(info, call)
            if outcome.kind == "edge":
                _add_edge(graph, call, outcome.target, outcome.edge)
            elif outcome.kind == "likely-many":
                for target in outcome.target.split(","):
                    _add_edge(graph, call, target, EdgeKind.LIKELY)
            elif outcome.kind == "unresolved":
                graph.unresolved.append(Unresolved(call, info.path, outcome.reason))
            if outcome.kind != "edge":
                use = resolver.external_use(info, call)
                if use is not None:
                    graph.external.append(use)
        for site in info.env_reads:
            use = resolver.external_use(info, site)
            if use is not None:
                graph.external.append(use)
        for imported in info.imported_modules:
            target = resolver.module_of(imported)
            if target and target != info.module:
                graph.module_imports.add((info.module, target))


def _add_edge(graph: Graph, call: CallSite, target: str, kind: EdgeKind) -> None:
    if target == call.caller:
        return
    edge = Edge(call.caller, target, kind)
    graph.edges[edge] = graph.edges.get(edge, 0) + 1
    graph.edge_args.setdefault(edge, []).append((call.line, call.args))
