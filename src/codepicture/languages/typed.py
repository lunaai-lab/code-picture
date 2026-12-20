"""Call resolution shared by the statically typed languages (ADR 0005, Decision 4).

Tiers, in order:

1. Names and imports that point at repo definitions: solid edge.
2. `this.m()` / `super.m()` along statically known base types: solid edge.
3. Declared type: `x.m()` where `x` is a parameter, local or field with a declared repo type
   (or a local initialised with `new T()`): solid edge.
4. `new T()` links to `T`'s constructor, or to `T` when it has none.
5. External types (JDK, BCL, std, third-party): external, not counted.
6. Unknown receivers: "likely" edge when exactly one repo method has the name and it is not
   denylisted.
7. Everything else is unresolved and counted.

Overloads are already merged into one symbol per name and type by the parsers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from codepicture.external import JAVA, Rules, classify
from codepicture.models import (
    CallSite,
    EdgeKind,
    ExternalUse,
    ModuleInfo,
    ReceiverKind,
    SymbolKind,
    TypeDecl,
)

_GENERIC = re.compile(r"<.*>")
_MAX_DEPTH = 20


@dataclass(frozen=True)
class Outcome:
    kind: str  # edge, external, internal or unresolved
    target: str = ""
    edge: EdgeKind = EdgeKind.SOLID
    reason: str = ""


_EXTERNAL = Outcome("external")


def clean_type(name: str) -> str:
    """`List<Item>` -> `List`, `Item[]` -> "" (arrays have no repo methods), `a.B` kept."""
    name = _GENERIC.sub("", name).strip()
    if name.endswith("]") or not name:
        return ""
    return name.removesuffix("?")


class TypedResolver:
    """Resolve calls for one typed language over all of its parsed files."""

    separator = "."  # between package, type and member in ids
    parent_packages = False  # C#: code in A.B also sees types declared in namespace A
    external_rules: Rules = JAVA  # external-interaction table (ADR 0007)
    implicit_packages: tuple[str, ...] = ("java.lang",)  # visible without an import

    def __init__(self, modules: dict[str, ModuleInfo], denylist: frozenset[str]) -> None:
        self.modules = modules
        self.denylist = denylist
        self.types: dict[str, TypeDecl] = {}
        self.type_file: dict[str, ModuleInfo] = {}
        self.methods_by_name: dict[str, list[str]] = {}
        self._direct: dict[str, list[str]] = {}
        for info in modules.values():
            for decl in info.types.values():
                existing = self.types.get(decl.id)
                if existing is None:
                    self.types[decl.id] = decl
                    self.type_file[decl.id] = info
                else:  # C# partial: merge members into the first part
                    existing.bases += [b for b in decl.bases if b not in existing.bases]
                    existing.fields.update(decl.fields)
                    for name, sid in decl.methods.items():
                        existing.methods.setdefault(name, sid)
                    existing.ctor = existing.ctor or decl.ctor
            for symbol in info.symbols.values():
                if symbol.kind is SymbolKind.METHOD and symbol.class_id:
                    ids = self.methods_by_name.setdefault(symbol.name, [])
                    if symbol.id not in ids:
                        ids.append(symbol.id)

    # Imports and types -------------------------------------------------------------------

    def module_of(self, dotted: str) -> str:
        """The repo file that declares the imported type, or "" (for the repo map)."""
        dotted = dotted.removesuffix(".*")
        for candidate in (dotted, dotted.rsplit(".", 1)[0]):
            info = self.type_file.get(candidate)
            if info is not None:
                return info.module
        return ""

    # External interactions (ADR 0007) ------------------------------------------------------

    def external_use(self, info: ModuleInfo, call: CallSite) -> ExternalUse | None:
        found = classify(self.external_name(info, call), call, self.external_rules)
        if found is None:
            return None
        category, detail = found
        return ExternalUse(call.caller, category, detail, call.line, call.text)

    def external_name(self, info: ModuleInfo, call: CallSite) -> str:
        """Fully qualified library name of a call (`<Type>.new` for constructors), or "".

        Only written types count: imports, wildcard imports, implicit packages and declared
        types of locals, parameters and fields. Calls that resolve into the repo never do.
        """
        caller = info.symbols.get(call.caller)
        context = ""
        if caller is not None:
            context = caller.class_id or (caller.id if caller.kind is SymbolKind.CLASS else "")
        kind = call.receiver
        if kind is ReceiverKind.CHAIN and call.text.startswith(
            ("Runtime.getRuntime().exec", "java.lang.Runtime.getRuntime().exec")
        ):
            return "java.lang.Runtime.exec" if self.external_rules is JAVA else ""
        if kind not in (ReceiverKind.NEW, ReceiverKind.DOTTED, ReceiverKind.BARE):
            return ""
        if self.resolve_call(info, call).kind == "edge":
            return ""
        if kind is ReceiverKind.NEW:
            owner = self._external_type(call.receiver_type, info, context)
            return f"{owner}.new" if owner else ""
        if kind is ReceiverKind.BARE:  # static import / `using static`
            binding = info.imports.get(call.method)
            if binding is not None:
                return binding.target
            for owner in info.static_imports:
                candidate = f"{self._external_type(owner, info, context)}.{call.method}"
                if self.external_rules.lookup(candidate):
                    return candidate
            return ""
        if call.receiver_type:
            owner = self._external_type(call.receiver_type, info, context)
            return f"{owner}.{call.method}" if owner else ""
        receiver = call.parts[:-1]
        if receiver and receiver[0] == "this":
            receiver = receiver[1:]
        if len(receiver) == 1 and context:
            field = self.field_type(context, receiver[0])
            if field is not None:
                written, owner_info, owner_context = field
                owner = self._external_type(written, owner_info, owner_context)
                return f"{owner}.{call.method}" if owner else ""
        owner = self._external_type(".".join(receiver), info, context)
        return f"{owner}.{call.method}" if owner else ""

    def _external_type(self, written: str, info: ModuleInfo, context: str) -> str:
        """Qualified name of a type (or static member path) outside the repo, or ""."""
        name = clean_type(written).removeprefix("global::")
        if not name or self.resolve_type(name, info, context):
            return ""
        first, _, rest = name.partition(".")
        binding = info.imports.get(first)
        if binding is not None:
            return f"{binding.target}.{rest}" if rest else binding.target
        rules = self.external_rules
        if not rules.knows(first):
            for package in [*info.star_imports, *self.implicit_packages]:
                candidate = f"{package}.{first}"
                if rules.knows(candidate):
                    return f"{candidate}.{rest}" if rest else candidate
        return name

    def _enclosing(self, type_id: str) -> list[str]:
        chain: list[str] = []
        current = type_id
        while current and current in self.types and len(chain) < _MAX_DEPTH:
            chain.append(current)
            current = self.types[current].outer
        return chain

    def resolve_type(
        self, name: str, info: ModuleInfo, context: str, *, inherited: bool = True
    ) -> str:
        """Repo type id for a type name used in `info` inside type `context`; "" if external."""
        name = clean_type(name)
        if not name:
            return ""
        first, _, rest = name.partition(".")
        base = self._resolve_simple(first, info, context, inherited)
        if base:
            return self._nested(base, rest)
        if rest and name in self.types:  # fully qualified
            return name
        if rest:
            for cut in range(name.count("."), 0, -1):
                head, *tail = name.rsplit(".", cut)
                if head in self.types:
                    return self._nested(head, ".".join(tail))
        return ""

    def _nested(self, base: str, rest: str) -> str:
        if not rest:
            return base
        candidate = f"{base}.{rest}"
        return candidate if candidate in self.types else ""

    def _resolve_simple(self, name: str, info: ModuleInfo, context: str, inherited: bool) -> str:
        for outer in self._enclosing(context):  # nested types and the type itself
            if self.types[outer].name == name:
                return outer
            candidate = f"{outer}.{name}"
            if candidate in self.types:
                return candidate
            for base in self._bases(outer) if inherited else ():  # inherited nested types
                candidate = f"{base}.{name}"
                if candidate in self.types:
                    return candidate
        binding = info.imports.get(name)
        if binding is not None:
            return binding.target if binding.target in self.types else ""
        package = self.types[context].package if context in self.types else info.package
        for scope in self._scopes(package):
            candidate = f"{scope}.{name}" if scope else name
            if candidate in self.types:
                return candidate
        for package in info.star_imports:
            candidate = f"{package}.{name}" if package else name
            if candidate in self.types:
                return candidate
        return ""

    def _direct_bases(self, type_id: str) -> list[str]:
        """Repo types named in `type_id`'s extends/implements list ("" for external ones)."""
        cached = self._direct.get(type_id)
        if cached is None:
            decl = self.types[type_id]
            info = self.type_file[type_id]
            cached = [
                self.resolve_type(written, info, decl.outer or type_id, inherited=False)
                for written in decl.bases
            ]
            self._direct[type_id] = cached
        return cached

    def _scopes(self, package: str) -> list[str]:
        if not self.parent_packages:
            return [package]
        parts = package.split(".") if package else []
        return [".".join(parts[:cut]) for cut in range(len(parts), -1, -1)]

    def _bases(self, type_id: str) -> list[str]:
        """Repo base types of `type_id`, nearest first (transitively); external ones dropped."""
        found: list[str] = []
        queue = [type_id] if type_id in self.types else []
        while queue and len(found) < 10 * _MAX_DEPTH:
            current = queue.pop(0)
            for base in self._direct_bases(current):
                if base and base != type_id and base not in found:
                    found.append(base)
                    queue.append(base)
        return found

    def _has_external_base(self, type_id: str) -> bool:
        return any("" in self._direct_bases(tid) for tid in [type_id, *self._bases(type_id)])

    def find_method(self, type_id: str, name: str) -> str:
        for tid in [type_id, *self._bases(type_id)]:
            sid = self.types[tid].methods.get(name)
            if sid:
                return sid
        return ""

    def field_type(self, type_id: str, name: str) -> tuple[str, ModuleInfo, str] | None:
        """(written type, file, context type) of a field on the type or its repo bases."""
        for tid in [type_id, *self._bases(type_id)]:
            written = self.types[tid].fields.get(name)
            if written is not None:
                decl = self.types[tid]
                return written, self.type_file[tid], decl.outer or tid
        return None

    # Calls ---------------------------------------------------------------------------------

    def _method_on(self, type_id: str, call: CallSite) -> Outcome:
        if type_id == "":
            return _EXTERNAL
        sid = self.find_method(type_id, call.method)
        if sid:
            return Outcome("edge", sid)
        if self._has_external_base(type_id) or call.method in self.denylist:
            return _EXTERNAL  # inherited from a library type, or Object/String-like methods
        return Outcome("unresolved", reason=f"no method {call.method} on {type_id}")

    def _by_method_name(self, call: CallSite) -> Outcome:
        name = call.method
        candidates = self.methods_by_name.get(name, [])
        if name in self.denylist or not candidates:
            return Outcome("unresolved", reason=f"unknown receiver for {call.text}")
        return self.likely(candidates, call)

    def likely(self, candidates: list[str], call: CallSite) -> Outcome:
        if len(candidates) == 1:
            return Outcome("edge", candidates[0], EdgeKind.LIKELY)
        return Outcome("unresolved", reason=f"ambiguous method name {call.method}")

    def resolve_call(self, info: ModuleInfo, call: CallSite) -> Outcome:
        caller = info.symbols.get(call.caller)
        context = ""
        if caller is not None:
            context = caller.class_id or (caller.id if caller.kind is SymbolKind.CLASS else "")
        kind = call.receiver
        if kind is ReceiverKind.NEW:
            type_id = self.resolve_type(call.receiver_type, info, context)
            if not type_id:
                return _EXTERNAL
            return Outcome("edge", self.types[type_id].ctor or type_id)
        if kind is ReceiverKind.SUPER:
            for base in self._bases(context) if context else []:
                found = self.find_method(base, call.method)
                if found:
                    return Outcome("edge", found)
            return _EXTERNAL if context else Outcome("unresolved", reason=call.text)
        if kind is ReceiverKind.SELF:
            if not context:
                return Outcome("unresolved", reason=f"no enclosing type for {call.text}")
            return self._method_on(context, call)
        if kind is ReceiverKind.BARE:
            return self._bare(info, call, context)
        if call.receiver_type:
            return self._method_on(self.resolve_type(call.receiver_type, info, context), call)
        if kind is ReceiverKind.DOTTED:
            return self._dotted(info, call, context)
        if kind is ReceiverKind.LITERAL:
            return _EXTERNAL
        return self._by_method_name(call)

    def _bare(self, info: ModuleInfo, call: CallSite, context: str) -> Outcome:
        for outer in self._enclosing(context):
            found = self.find_method(outer, call.method)
            if found:
                return Outcome("edge", found)
        binding = info.imports.get(call.method)  # static import
        if binding is not None:
            owner, _, member = binding.target.rpartition(".")
            if owner in self.types:
                return self._method_on(
                    owner, CallSite(call.caller, call.receiver, (member,), 0, "")
                )
            return _EXTERNAL
        for package in info.star_imports:  # static wildcard import of a repo type
            if package in self.types:
                found = self.find_method(package, call.method)
                if found:
                    return Outcome("edge", found)
        if call.method in self.denylist or (
            context and any(self._has_external_base(t) for t in self._enclosing(context))
        ):
            return _EXTERNAL
        return Outcome("unresolved", reason=f"unknown function {call.text}")

    def _dotted(self, info: ModuleInfo, call: CallSite, context: str) -> Outcome:
        receiver = call.parts[:-1]
        if receiver and receiver[0] == "this":
            receiver = receiver[1:]
        if len(receiver) == 1 and context:
            found = self.field_type(context, receiver[0])
            if found is not None:
                written, owner_info, owner_context = found
                return self._method_on(self.resolve_type(written, owner_info, owner_context), call)
        type_id = self.resolve_type(".".join(receiver), info, context)
        if type_id:
            return self._method_on(type_id, call)
        if len(receiver) > 1:  # Type.CONSTANT.m(): a static field or enum constant
            owner = self.resolve_type(".".join(receiver[:-1]), info, context)
            found = self.field_type(owner, receiver[-1]) if owner else None
            if found is not None:
                written, owner_info, owner_context = found
                return self._method_on(self.resolve_type(written, owner_info, owner_context), call)
        if receiver and receiver[0][:1].isupper():
            return _EXTERNAL  # a type outside the repo, e.g. Math.max(), System.out.println()
        return self._by_method_name(call)
