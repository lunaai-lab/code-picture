"""Turn parsed modules into a call graph.

Resolution order for each call site:

1. Names and imports that point at repo definitions: solid edge.
2. `self.m()`, `cls.m()`, `super().m()` along statically resolved base classes: solid edge.
3. `Foo()` links to `Foo.__init__`, or to `Foo` when it has no `__init__`: solid edge.
4. Builtins, literals and external (non-repo) imports: external, not counted.
5. Unknown receivers (`self.repo.save()`): a "likely" edge when exactly one repo method has
   that name and the name is not on the denylist.
6. Everything else is unresolved and counted. Nothing is guessed silently.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from codepicture.config import is_excluded
from codepicture.denylist import BUILTIN_NAMES
from codepicture.external import classify
from codepicture.models import (
    CallSite,
    Edge,
    EdgeKind,
    ExternalUse,
    Graph,
    ModuleInfo,
    ReceiverKind,
    SymbolKind,
    Unresolved,
)
from codepicture.parser import detect_src_roots, module_name, parse_module

_MAX_REEXPORT_DEPTH = 5


class _Kind(StrEnum):
    SYMBOL = "symbol"
    MODULE = "module"
    VARIABLE = "variable"
    EXTERNAL = "external"
    MISSING = "missing"


@dataclass(frozen=True)
class _Ref:
    kind: _Kind
    value: str = ""


_EXTERNAL = _Ref(_Kind.EXTERNAL)
_MISSING = _Ref(_Kind.MISSING)


@dataclass(frozen=True)
class Outcome:
    """How one call site resolved. `kind` is edge, external, internal or unresolved."""

    kind: str
    target: str = ""
    edge: EdgeKind = EdgeKind.SOLID
    reason: str = ""


_EXTERNAL_OUTCOME = Outcome("external")
_INTERNAL_OUTCOME = Outcome("internal")


@dataclass
class Resolver:
    modules: dict[str, ModuleInfo]
    denylist: frozenset[str]
    methods_by_name: dict[str, list[str]] = field(default_factory=dict)
    top_packages: set[str] = field(default_factory=set)
    _mro_cache: dict[str, tuple[list[str], bool]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.symbols = {
            sid: symbol for info in self.modules.values() for sid, symbol in info.symbols.items()
        }
        for info in self.modules.values():
            self.top_packages.add(info.module.split(".")[0])
            for symbol in info.symbols.values():
                if symbol.kind is SymbolKind.METHOD:
                    self.methods_by_name.setdefault(symbol.name, []).append(symbol.id)

    # Name lookup ---------------------------------------------------------------------

    def lookup(self, dotted: str, depth: int = 0) -> _Ref:
        """Resolve a fully qualified dotted name to a repo module or symbol."""
        if dotted in self.modules:
            return _Ref(_Kind.MODULE, dotted)
        symbol = self.symbols.get(dotted)
        if symbol is not None and symbol.kind is not SymbolKind.MODULE_LEVEL:
            return _Ref(_Kind.SYMBOL, dotted)
        parts = dotted.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            prefix = ".".join(parts[:cut])
            info = self.modules.get(prefix)
            if info is None:
                continue
            rest = parts[cut:]
            if depth < _MAX_REEXPORT_DEPTH:
                binding = info.imports.get(rest[0])
                if binding is not None:
                    return self.lookup(".".join([binding.target, *rest[1:]]), depth + 1)
                for source in info.star_imports:
                    found = self.lookup(".".join([source, *rest]), depth + 1)
                    if found.kind in (_Kind.SYMBOL, _Kind.MODULE):
                        return found
            return _MISSING
        return _MISSING if parts[0] in self.top_packages else _EXTERNAL

    def resolve_name(self, info: ModuleInfo, name: str) -> _Ref:
        """Resolve a bare global name as seen from module `info`."""
        if name in info.top_level:
            sid = info.top_level[name]
            return _Ref(_Kind.SYMBOL, sid) if sid else _Ref(_Kind.VARIABLE, name)
        binding = info.imports.get(name)
        if binding is not None:
            return self.lookup(binding.target)
        for source in info.star_imports:
            found = self.lookup(f"{source}.{name}")
            if found.kind in (_Kind.SYMBOL, _Kind.MODULE):
                return found
        if info.star_imports and any(
            self.lookup(source).kind is _Kind.EXTERNAL for source in info.star_imports
        ):
            return _EXTERNAL
        if name in BUILTIN_NAMES:
            return _EXTERNAL
        return _MISSING

    def resolve_dotted(self, info: ModuleInfo, parts: tuple[str, ...]) -> _Ref:
        ref = self.resolve_name(info, parts[0])
        if len(parts) == 1 or ref.kind in (_Kind.EXTERNAL, _Kind.MISSING, _Kind.VARIABLE):
            return ref
        if ref.kind is _Kind.MODULE:
            return self.lookup(".".join([ref.value, *parts[1:]]))
        symbol = self.symbols[ref.value]
        if symbol.kind is SymbolKind.CLASS and len(parts) == 2:
            found, is_open = self.find_in_mro(ref.value, parts[1])
            if found:
                return _Ref(_Kind.SYMBOL, found)
            return _EXTERNAL if is_open else _MISSING
        return _MISSING

    # Classes -------------------------------------------------------------------------

    def mro(self, class_id: str) -> tuple[list[str], bool]:
        """Repo classes in method lookup order, and whether any base is outside the repo."""
        cached = self._mro_cache.get(class_id)
        if cached is not None:
            return cached
        self._mro_cache[class_id] = ([class_id], False)  # cycle guard
        order = [class_id]
        is_open = False
        info = self.modules[self.symbols[class_id].module]
        for base in info.class_bases.get(class_id, []):
            ref = self.resolve_dotted(info, tuple(base.split(".")))
            base_symbol = self.symbols.get(ref.value) if ref.kind is _Kind.SYMBOL else None
            if base_symbol is None or base_symbol.kind is not SymbolKind.CLASS:
                is_open = is_open or base != "object"
                continue
            base_order, base_open = self.mro(base_symbol.id)
            order += [cls for cls in base_order if cls not in order]
            is_open = is_open or base_open
        self._mro_cache[class_id] = (order, is_open)
        return order, is_open

    def find_in_mro(self, class_id: str, name: str, skip_first: bool = False) -> tuple[str, bool]:
        order, is_open = self.mro(class_id)
        for cls in order[1:] if skip_first else order:
            candidate = f"{cls}.{name}"
            if candidate in self.symbols:
                return candidate, is_open
        return "", is_open

    def _callable(self, sid: str) -> Outcome:
        symbol = self.symbols[sid]
        if symbol.kind is SymbolKind.CLASS:
            init = f"{sid}.__init__"
            return Outcome("edge", init if init in self.symbols else sid)
        return Outcome("edge", sid)

    # Call sites ----------------------------------------------------------------------

    def _by_method_name(self, name: str) -> Outcome:
        candidates = self.methods_by_name.get(name, [])
        if name.startswith("__") or name in self.denylist:
            if candidates:
                return Outcome("unresolved", reason=f"common method name .{name}()")
            return _EXTERNAL_OUTCOME
        if len(candidates) == 1:
            return Outcome("edge", candidates[0], EdgeKind.LIKELY)
        if candidates:
            return Outcome("unresolved", reason=f"{len(candidates)} repo methods named {name}")
        return _EXTERNAL_OUTCOME

    def _from_ref(self, ref: _Ref, call: CallSite) -> Outcome:
        if ref.kind is _Kind.SYMBOL:
            return self._callable(ref.value)
        if ref.kind is _Kind.EXTERNAL:
            return _EXTERNAL_OUTCOME
        return Outcome("unresolved", reason=f"cannot resolve {call.text}")

    def resolve_call(self, info: ModuleInfo, call: CallSite) -> Outcome:
        caller = self.symbols[call.caller]
        local_names = info.local_names.get(call.caller, set())
        receiver = call.receiver
        if receiver is ReceiverKind.BARE:
            name = call.parts[0]
            if name in info.local_defs.get(call.caller, set()):
                return _INTERNAL_OUTCOME
            if caller.class_id and info.first_params.get(call.caller) == name:
                return self._callable(caller.class_id)  # cls() in a classmethod
            if name in local_names:
                return Outcome("unresolved", reason=f"local callable {name}")
            return self._from_ref(self.resolve_name(info, name), call)
        if receiver is ReceiverKind.DOTTED:
            if call.parts[0] in local_names:
                return self._by_method_name(call.method)
            ref = self.resolve_dotted(info, call.parts)
            if ref.kind is _Kind.MISSING and len(call.parts) > 1:
                first = self.resolve_name(info, call.parts[0])
                if first.kind in (_Kind.VARIABLE, _Kind.MISSING) or (
                    first.kind is _Kind.SYMBOL
                    and self.symbols[first.value].kind is not SymbolKind.CLASS
                ):
                    return self._by_method_name(call.method)
            if ref.kind is _Kind.VARIABLE:
                return self._by_method_name(call.method)
            return self._from_ref(ref, call)
        if receiver is ReceiverKind.SELF:
            if caller.class_id is None or len(call.parts) > 1:
                return self._by_method_name(call.method)
            found, is_open = self.find_in_mro(caller.class_id, call.method)
            if found:
                return Outcome("edge", found)
            if is_open:
                return _EXTERNAL_OUTCOME
            return self._by_method_name(call.method)
        if receiver is ReceiverKind.SUPER:
            if caller.class_id is None:
                return Outcome("unresolved", reason="super() outside a method")
            found, is_open = self.find_in_mro(caller.class_id, call.method, skip_first=True)
            if found:
                return Outcome("edge", found)
            if is_open or call.method == "__init__":
                return _EXTERNAL_OUTCOME
            return Outcome("unresolved", reason=f"super().{call.method}() not found")
        if receiver is ReceiverKind.LITERAL:
            return _EXTERNAL_OUTCOME
        if receiver is ReceiverKind.CHAIN:
            return self._by_method_name(call.method)
        return Outcome("unresolved", reason=f"dynamic call {call.text}")

    def external_name(self, info: ModuleInfo, call: CallSite) -> str:
        """Fully qualified name of a call into code outside the repo, or "" if unknown.

        Only names bound by an import (or builtins such as `open`) qualify; local
        variables, parameters and repo definitions never do.
        """
        if call.receiver not in (ReceiverKind.BARE, ReceiverKind.DOTTED) or not call.parts:
            return ""
        first = call.parts[0]
        if first in info.local_names.get(call.caller, set()) or first in info.local_defs.get(
            call.caller, set()
        ):
            return ""
        binding = info.imports.get(first)
        if binding is not None:
            target = ".".join([binding.target, *call.parts[1:]])
        elif first in info.top_level or first not in BUILTIN_NAMES:
            return ""
        else:
            target = ".".join(call.parts)
        return target if self.lookup(target).kind is _Kind.EXTERNAL else ""

    def external_use(self, info: ModuleInfo, call: CallSite) -> ExternalUse | None:
        found = classify(self.external_name(info, call), call)
        if found is None:
            return None
        category, detail = found
        return ExternalUse(call.caller, category, detail, call.line, call.text)


def _assign_module_names(
    paths: Iterable[str], roots: tuple[str, ...]
) -> dict[str, tuple[str, bool]]:
    names: dict[str, tuple[str, bool]] = {}
    used: set[str] = set()
    for path in sorted(paths):
        name, is_package = module_name(path, roots)
        if name in used:
            name = path[: -len(".py")].replace("/", ".")
            while name in used:
                name += "_"
        used.add(name)
        names[path] = (name, is_package)
    return names


def build_graph(
    files: dict[str, bytes],
    *,
    exclude: tuple[str, ...],
    src_roots: tuple[str, ...],
    denylist: frozenset[str],
) -> Graph:
    """Parse and resolve one snapshot (project-relative path to bytes)."""
    graph = Graph()
    kept = {path: data for path, data in files.items() if not is_excluded(path, exclude)}
    roots = detect_src_roots(kept, src_roots)
    for path, (name, is_package) in _assign_module_names(kept, roots).items():
        info = parse_module(kept[path], path, name, is_package)
        if info is None:
            graph.skipped.append(path)
            continue
        graph.modules[name] = info
        graph.symbols.update(info.symbols)
    resolver = Resolver(graph.modules, denylist)
    for info in graph.modules.values():
        for call in info.calls:
            outcome = resolver.resolve_call(info, call)
            if outcome.kind == "edge" and outcome.target != call.caller:
                edge = Edge(call.caller, outcome.target, outcome.edge)
                graph.edges[edge] = graph.edges.get(edge, 0) + 1
                graph.edge_args.setdefault(edge, []).append((call.line, call.args))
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
            target = _module_of(resolver, imported)
            if target and target != info.module:
                graph.module_imports.add((info.module, target))
    graph.skipped.sort()
    return graph


def _module_of(resolver: Resolver, dotted: str) -> str:
    """The repo module a dotted import name points into, or "" if none."""
    parts = dotted.split(".")
    for cut in range(len(parts), 0, -1):
        prefix = ".".join(parts[:cut])
        if prefix in resolver.modules:
            return prefix
    return ""
