"""Rust through tree-sitter (`pip install codepicture[rust]`, ADR 0005).

Module paths come from the file path (`src/billing/invoice.rs` -> `crate::billing::invoice`,
`mod.rs`, `lib.rs`, `main.rs`) plus inline `mod x { }` blocks; a crate whose `src/` is not at
the repo root is named after its folder. Ids are `crate::billing::invoice::total` and
`crate::billing::invoice::Invoice::total` for methods in `impl` blocks. `#[path]` and items
made by macros are not followed: calls into them count as unresolved.
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from codepicture.external import NETWORK, RUST, classify, first_string
from codepicture.languages.treesitter import (
    TreeSitterLanguage,
    mark_overloads,
    own_lines,
    short,
    text,
)
from codepicture.languages.typed import Outcome, clean_type
from codepicture.models import (
    MODULE_LEVEL_NAME,
    CallSite,
    EdgeKind,
    ExternalUse,
    ImportBinding,
    ModuleInfo,
    ReceiverKind,
    Symbol,
    SymbolKind,
    TypeDecl,
)

SEP = "::"
_TYPE_ITEMS = {"struct_item", "enum_item", "union_item", "trait_item", "type_item"}
_LITERALS = {
    "string_literal",
    "raw_string_literal",
    "char_literal",
    "integer_literal",
    "float_literal",
    "boolean_literal",
}
_EXTERNAL = Outcome("external")

# Common std trait and type methods (ADR 0005, Decision 6).
DENYLIST = frozenset(
    """
    clone clone_from into from try_into try_from unwrap unwrap_or unwrap_or_else
    unwrap_or_default expect ok err ok_or ok_or_else map map_err and_then or_else filter
    is_some is_none is_ok is_err as_ref as_mut as_str as_slice as_bytes borrow borrow_mut
    to_string to_owned to_vec iter iter_mut into_iter collect len is_empty push push_str pop
    insert remove get get_mut contains contains_key keys values entry or_insert or_default
    extend append clear sort sort_by sort_by_key dedup retain drain split trim chars lines
    starts_with ends_with replace find position any all fold sum count min max rev zip
    enumerate skip take chain flat_map filter_map next peek fmt eq ne cmp partial_cmp hash
    default drop deref deref_mut lock read write send recv await poll join spawn
    """.split()
)


def _join(*parts: str) -> str:
    return SEP.join(part for part in parts if part)


def _parent(path: str) -> str:
    return path.rsplit(SEP, 1)[0] if SEP in path else ""


def module_path(path: str) -> str:
    """`src/a/b.rs` -> `crate::a::b`; `tools/x/src/lib.rs` -> `x`; no `src/` -> path parts."""
    parts = path.removesuffix(".rs").split("/")
    if "src" in parts:
        cut = len(parts) - 1 - parts[::-1].index("src")
        crate = "crate" if cut == 0 else parts[cut - 1].replace("-", "_")
        rest = parts[cut + 1 :]
        if rest and rest[-1] in ("mod", "lib", "main") and (rest[-1] == "mod" or len(rest) == 1):
            rest = rest[:-1]
        return _join(crate, *rest)
    if parts[-1] == "mod":
        parts = parts[:-1]
    return SEP.join(p.replace("-", "_") for p in parts)


def _crate(module: str) -> str:
    return module.split(SEP, 1)[0]


def _resolve_relative(written: str, module: str) -> str:
    """`crate::x`, `self::x`, `super::x` -> absolute; anything else is returned as written."""
    parts = written.split(SEP)
    if parts[0] == "crate":
        return _join(_crate(module), *parts[1:])
    base = module
    while parts and parts[0] in ("self", "super"):
        if parts.pop(0) == "super":
            base = _parent(base)
    if base != module or written.startswith("self"):
        return _join(base, *parts)
    return written


class _Extractor:
    def __init__(self, info: ModuleInfo) -> None:
        self.info = info
        self.overloads: dict[str, int] = {}

    def collect(self, root: Any) -> None:
        info = self.info
        mod_id = info.module_level_id
        file_level = [
            c
            for c in root.named_children
            if c.type in ("use_declaration", "extern_crate_declaration")
        ]
        if file_level:
            info.symbols[mod_id] = Symbol(
                mod_id,
                MODULE_LEVEL_NAME,
                MODULE_LEVEL_NAME,
                info.module,
                info.path,
                SymbolKind.MODULE_LEVEL,
                file_level[0].start_point[0] + 1,
                file_level[-1].end_point[0] + 1,
            )
        self._items(root.named_children, info.module)
        mark_overloads(info, self.overloads)

    def _items(self, nodes: list[Any], module: str) -> None:
        info = self.info
        for node in nodes:
            kind = node.type
            if kind == "use_declaration":
                if module == info.module:
                    own_lines(info, info.module_level_id, node)
                self._use(node.child_by_field_name("argument"), "", module)
            elif kind == "mod_item":
                body = node.child_by_field_name("body")
                if body is not None:  # `mod x;` alone points at another file
                    self._items(
                        body.named_children, _join(module, text(node.child_by_field_name("name")))
                    )
            elif kind == "function_item":
                self._function(node, module, decl=None, qualname="")
            elif kind in _TYPE_ITEMS:
                self._type(node, module)
            elif kind == "impl_item":
                self._impl(node, module)

    def _use(self, node: Any, prefix: str, module: str) -> None:
        if node is None:
            return
        kind = node.type
        line = node.start_point[0] + 1
        if kind == "scoped_use_list":
            path = node.child_by_field_name("path")
            inner = _join(prefix, text(path)) if path is not None else prefix
            self._use(node.child_by_field_name("list"), inner, module)
        elif kind == "use_list":
            for child in node.named_children:
                self._use(child, prefix, module)
        elif kind == "use_as_clause":
            target = _resolve_relative(
                _join(prefix, text(node.child_by_field_name("path"))), module
            )
            alias = text(node.child_by_field_name("alias"))
            self.info.imports[alias] = ImportBinding(alias, target, line)
            self.info.imported_modules.add(target)
        elif kind == "use_wildcard":
            inner = text(node).removesuffix("*").removesuffix(SEP)
            target = _resolve_relative(_join(prefix, inner), module)
            self.info.star_imports.append(target)
            self.info.imported_modules.add(target)
        else:  # identifier, scoped_identifier, self
            written = _join(prefix, text(node))
            if written.endswith(f"{SEP}self"):
                written = written.removesuffix(f"{SEP}self")
            target = _resolve_relative(written, module)
            local = target.rsplit(SEP, 1)[-1]
            self.info.imports[local] = ImportBinding(local, target, line)
            self.info.imported_modules.add(target)

    def _decl(self, type_id: str, name: str, module: str) -> TypeDecl:
        decl = self.info.types.get(type_id)
        if decl is None:
            decl = TypeDecl(type_id, name, package=module)
            self.info.types[type_id] = decl
        return decl

    def _type(self, node: Any, module: str) -> None:
        info = self.info
        name = text(node.child_by_field_name("name"))
        type_id = _join(module, name)
        decl = self._decl(type_id, name, module)
        info.symbols.setdefault(
            type_id,
            Symbol(
                type_id,
                name,
                type_id.removeprefix(f"{info.module}{SEP}"),
                info.module,
                info.path,
                SymbolKind.CLASS,
                node.start_point[0] + 1,
                node.end_point[0] + 1,
            ),
        )
        own_lines(info, type_id, node)
        body = node.child_by_field_name("body")
        if body is None:
            return
        if node.type == "trait_item":
            for item in body.named_children:
                if item.type in ("function_item", "function_signature_item"):
                    self._function(item, module, decl, name)
            return
        for field in body.named_children:
            if field.type == "field_declaration":
                type_node = field.child_by_field_name("type")
                if type_node is not None:
                    decl.fields[text(field.child_by_field_name("name"))] = _strip_ref(type_node)

    def _impl(self, node: Any, module: str) -> None:
        written = _strip_ref(node.child_by_field_name("type"))
        type_id = _resolve_relative(written, module)
        binding = self.info.imports.get(type_id.split(SEP)[0])
        if SEP not in written and binding is not None:
            type_id = binding.target
        elif SEP not in written:
            type_id = _join(module, written)
        name = type_id.rsplit(SEP, 1)[-1]
        decl = self._decl(type_id, name, _parent(type_id))
        trait = node.child_by_field_name("trait")
        if trait is not None:
            written_trait = _strip_ref(trait)
            trait_binding = self.info.imports.get(written_trait.split(SEP)[0])
            if trait_binding is not None:
                written_trait = _join(trait_binding.target, *written_trait.split(SEP)[1:])
            else:
                written_trait = _resolve_relative(written_trait, module)
            decl.bases.append(written_trait)
        body = node.child_by_field_name("body")
        qualname = type_id.removeprefix(f"{self.info.module}{SEP}")
        for item in body.named_children if body is not None else []:
            if item.type == "function_item":
                self._function(item, module, decl, qualname)

    def _function(self, node: Any, module: str, decl: TypeDecl | None, qualname: str) -> None:
        info = self.info
        name = text(node.child_by_field_name("name"))
        sid = _join(decl.id, name) if decl is not None else _join(module, name)
        params = node.child_by_field_name("parameters")
        locals_: dict[str, str] = {}
        rendered: list[str] = []
        for param in params.named_children if params is not None else []:
            if param.type == "parameter":
                pattern = text(param.child_by_field_name("pattern"))
                type_node = param.child_by_field_name("type")
                locals_[pattern.removeprefix("mut ")] = _strip_ref(type_node)
                rendered.append(f"{pattern}: {text(type_node)}")
        returns_node = node.child_by_field_name("return_type")
        returns = text(returns_node) if returns_node is not None else "()"
        signature = f"({', '.join(rendered)}) → {returns}"
        label = f"{qualname}{SEP}{name}" if qualname else sid.removeprefix(f"{info.module}{SEP}")
        if sid not in info.symbols:
            info.symbols[sid] = Symbol(
                sid,
                name,
                label,
                info.module,
                info.path,
                SymbolKind.METHOD if decl is not None else SymbolKind.FUNCTION,
                node.start_point[0] + 1,
                node.end_point[0] + 1,
                decl.id if decl is not None else None,
                signature,
            )
            self.overloads[sid] = 1
        else:
            self.overloads[sid] = self.overloads.get(sid, 1) + 1
        if decl is not None:
            decl.methods.setdefault(name, sid)
        own_lines(info, sid, node)
        body = node.child_by_field_name("body")
        if body is not None:
            self._calls(body, sid, locals_, module)

    def _calls(self, node: Any, caller: str, locals_: dict[str, str], module: str) -> None:
        stack = [node]
        while stack:
            current = stack.pop()
            kind = current.type
            if kind == "let_declaration":
                pattern = current.child_by_field_name("pattern")
                type_node = current.child_by_field_name("type")
                value = current.child_by_field_name("value")
                if pattern is not None and pattern.type in ("identifier", "mut_pattern"):
                    local = text(pattern).removeprefix("mut ").strip()
                    written = ""
                    if type_node is not None:
                        written = _strip_ref(type_node)
                    elif value is not None:
                        written = _constructed(value)
                    locals_[local] = written
            elif kind == "closure_expression":
                params = current.child_by_field_name("parameters")
                for param in params.named_children if params is not None else []:
                    locals_[text(param).split(":")[0].strip()] = ""
            elif kind == "call_expression":
                self._call(current, caller, locals_)
            elif kind == "struct_expression":
                written = text(current.child_by_field_name("name"))
                self._add(caller, ReceiverKind.NEW, (written,), current, written)
            elif kind in ("function_item", "macro_invocation") or kind in _TYPE_ITEMS:
                continue  # nested items are not drawn; macro bodies are token trees
            stack.extend(reversed(current.named_children))

    def _call(self, node: Any, caller: str, locals_: dict[str, str]) -> None:
        function = node.child_by_field_name("function")
        if function is None:
            return
        if function.type == "generic_function":
            function = function.child_by_field_name("function")
        if function.type == "identifier":
            self._add(caller, ReceiverKind.BARE, (text(function),), node)
        elif function.type == "scoped_identifier":
            parts = tuple(text(function).replace(" ", "").split(SEP))
            self._add(caller, ReceiverKind.DOTTED, parts, node)
        elif function.type == "field_expression":
            name = text(function.child_by_field_name("field"))
            value = function.child_by_field_name("value")
            if value.type == "self":
                self._add(caller, ReceiverKind.SELF, ("self", name), node)
            elif value.type == "identifier" and locals_.get(text(value)):
                self._add(
                    caller, ReceiverKind.DOTTED, (text(value), name), node, locals_[text(value)]
                )
            elif value.type == "field_expression" and _is_self_field(value):
                field = text(value.child_by_field_name("field"))
                self._add(caller, ReceiverKind.DOTTED, ("self", field, name), node)
            elif value.type in _LITERALS:
                self._add(caller, ReceiverKind.LITERAL, ("", name), node)
            else:
                self._add(caller, ReceiverKind.CHAIN, ("", name), node)
        else:
            self._add(caller, ReceiverKind.DYNAMIC, ("",), node)

    def _add(
        self,
        caller: str,
        receiver: ReceiverKind,
        parts: tuple[str, ...],
        node: Any,
        receiver_type: str = "",
    ) -> None:
        args = node.child_by_field_name("arguments")
        arg_text = short(text(args)[1:-1]) if args is not None else ""
        if receiver is ReceiverKind.NEW:
            receiver_type = parts[0]
            parts = (parts[0].rsplit(SEP, 1)[-1],)
        self.info.calls.append(
            CallSite(
                caller,
                receiver,
                parts,
                node.start_point[0] + 1,
                short(text(node)),
                arg_text,
                receiver_type,
                first_string(text(args)) if args is not None else "",
            )
        )


def _strip_ref(node: Any) -> str:
    """`&mut Foo<T>` -> `Foo`; `Box<dyn Trait>` stays `Box`."""
    value = text(node).replace(" ", "")
    value = value.lstrip("&").removeprefix("mut").removeprefix("dyn").removeprefix("impl")
    return clean_type(value) or ""


def _constructed(value: Any) -> str:
    """`Foo { .. }`, `Foo::new(..)`, `Foo::default()`, `Foo::from(..)`, `Foo::with_x(..)` -> `Foo`."""
    if value.type == "struct_expression":
        return text(value.child_by_field_name("name"))
    if value.type != "call_expression":
        return ""
    function = value.child_by_field_name("function")
    if function is None or function.type != "scoped_identifier":
        return ""
    owner, _, name = text(function).replace(" ", "").rpartition(SEP)
    constructor = name in ("new", "default") or name.startswith(("from", "with_"))
    return owner if constructor and owner.rsplit(SEP, 1)[-1][:1].isupper() else ""


def _is_self_field(node: Any) -> bool:
    value = node.child_by_field_name("value")
    return value is not None and value.type == "self"


@dataclass
class _TypeInfo:
    decl: TypeDecl
    info: ModuleInfo


class RustResolver:
    """Rust paths, `use` trees, `impl` blocks and traits (ADR 0005, Decision 4)."""

    def external_use(self, info: ModuleInfo, call: CallSite) -> ExternalUse | None:
        """External interactions (ADR 0007): paths through `use`, or a local's declared type."""
        name = self.external_name(info, call)
        if name.split(SEP, 1)[0].startswith("aws_sdk_"):
            found: tuple[str, str] | None = (NETWORK, name)
        else:
            found = classify(name, call, RUST)
        if found is None:
            return None
        category, detail = found
        return ExternalUse(call.caller, category, detail, call.line, call.text)

    def external_name(self, info: ModuleInfo, call: CallSite) -> str:
        """`std::fs::read` for `fs::read(..)` after `use std::fs;`; "" for repo or unknown paths."""
        if call.receiver not in (ReceiverKind.BARE, ReceiverKind.DOTTED, ReceiverKind.NEW):
            return ""
        symbol = self.symbols.get(call.caller)
        context = (symbol.class_id or "") if symbol is not None else ""
        if call.receiver is ReceiverKind.NEW:
            parts = tuple(call.receiver_type.split(SEP))
        elif call.receiver_type:
            parts = (*call.receiver_type.split(SEP), call.method)
        elif call.parts[0] == "self" and len(call.parts) == 3 and context in self.types:
            field = self.types[context].fields.get(call.parts[1])
            if field is None:
                return ""
            parts = (*field.split(SEP), call.method)
        else:
            parts = call.parts
        if parts[0] in ("crate", "self", "super", "Self"):
            return ""
        if self.resolve_call(info, call).kind in ("edge", "likely-many"):
            return ""
        scope = self._scope_of(info, call.caller)
        if self._known(self.resolve_path(SEP.join(parts[:-1]) or parts[0], info, scope, context)):
            return ""  # a repo module or type
        binding = info.imports.get(parts[0])
        if binding is not None:
            return _join(binding.target, *parts[1:])
        return SEP.join(parts)

    def __init__(self, modules: dict[str, ModuleInfo], denylist: frozenset[str]) -> None:
        self.modules = modules
        self.denylist = denylist
        self.symbols = {sid: s for info in modules.values() for sid, s in info.symbols.items()}
        self.types: dict[str, TypeDecl] = {}
        self.type_file: dict[str, ModuleInfo] = {}
        self.module_names: set[str] = set()
        self.methods_by_name: dict[str, list[str]] = {}
        for info in modules.values():
            self.module_names.add(info.module)
            for decl in info.types.values():
                self.module_names.add(decl.package)
                existing = self.types.get(decl.id)
                if existing is None:
                    self.types[decl.id] = TypeDecl(decl.id, decl.name, package=decl.package)
                    existing = self.types[decl.id]
                existing.bases += [b for b in decl.bases if b not in existing.bases]
                existing.fields.update(decl.fields)
                for name, sid in decl.methods.items():
                    existing.methods.setdefault(name, sid)
                if decl.id in info.symbols:
                    self.type_file[decl.id] = info
            for symbol in info.symbols.values():
                if symbol.kind is SymbolKind.METHOD:
                    ids = self.methods_by_name.setdefault(symbol.name, [])
                    if symbol.id not in ids:
                        ids.append(symbol.id)

        self.implementors: dict[str, list[str]] = {}
        for type_id in self.types:
            owner = self.type_file.get(type_id)
            for trait in self._trait_ids(type_id, owner) if owner is not None else []:
                self.implementors.setdefault(trait, []).append(type_id)

    def module_of(self, dotted: str) -> str:
        for candidate in (dotted, _parent(dotted), _parent(_parent(dotted))):
            if candidate in self.modules:
                return candidate
            if candidate in self.type_file:
                return self.type_file[candidate].module
        return ""

    def _scope_of(self, info: ModuleInfo, caller: str) -> str:
        symbol = self.symbols.get(caller)
        if symbol is None:
            return info.module
        if symbol.class_id:
            return (
                self.types[symbol.class_id].package
                if symbol.class_id in self.types
                else info.module
            )
        return _parent(symbol.id) or info.module

    def resolve_path(self, written: str, info: ModuleInfo, scope: str, context: str) -> str:
        """Absolute repo path for a written path, or "" if it is not in the repo."""
        parts = written.split(SEP)
        first = parts[0]
        if first == "Self" and context:
            return _join(context, *parts[1:])
        if first in ("crate", "self", "super"):
            return _resolve_relative(written, scope)
        binding = info.imports.get(first)
        if binding is not None:
            target = _join(binding.target, *parts[1:])
            nested = _join(info.module, target)  # `use shapes::x` names a child module
            return nested if not self._known(target) and self._known(nested) else target
        local = _join(scope, *parts)
        if self._known(local):
            return local
        for glob in info.star_imports:
            candidate = _join(glob, *parts)
            if self._known(candidate):
                return candidate
        absolute = _join(*parts)
        return absolute if self._known(absolute) else ""

    def _known(self, path: str) -> bool:
        return path in self.symbols or path in self.types or path in self.module_names

    def _trait_ids(self, type_id: str, info: ModuleInfo) -> list[str]:
        decl = self.types.get(type_id)
        if decl is None:
            return []
        scope = decl.package
        return [t for t in (self.resolve_path(b, info, scope, "") for b in decl.bases) if t]

    def _method(self, type_id: str, name: str, info: ModuleInfo) -> str:
        decl = self.types.get(type_id)
        if decl is None:
            return ""
        if name in decl.methods:
            return decl.methods[name]
        for trait in self._trait_ids(type_id, self.type_file.get(type_id, info)):
            trait_decl = self.types.get(trait)
            if trait_decl is not None and name in trait_decl.methods:
                return trait_decl.methods[name]
        return ""

    def _on_type(self, type_id: str, call: CallSite, info: ModuleInfo) -> Outcome:
        if not type_id or type_id not in self.types:
            return _EXTERNAL
        impls = self.implementors.get(type_id, [])
        if len(impls) > 1 and call.method in self.types[type_id].methods:
            # `dyn Trait` / `impl Trait`: any implementor may run (ADR 0005, Decision 4)
            targets = dict.fromkeys(self._method(impl, call.method, info) for impl in impls)
            return Outcome("likely-many", ",".join(t for t in targets if t))
        found = self._method(type_id, call.method, info)
        if found:
            return Outcome("edge", found)
        if call.method in self.denylist or self.types[type_id].bases:
            return _EXTERNAL  # derived or external trait methods (Clone, Display, ...)
        return Outcome("unresolved", reason=f"no method {call.method} on {type_id}")

    def _by_name(self, call: CallSite) -> Outcome:
        name = call.method
        candidates = self.methods_by_name.get(name, [])
        if name in self.denylist or not candidates:
            return Outcome("unresolved", reason=f"unknown receiver for {call.text}")
        if len(candidates) == 1:
            return Outcome("edge", candidates[0], EdgeKind.LIKELY)
        impls = [c for c in candidates if self.symbols[c].class_id not in self.implementors]
        return Outcome("likely-many", ",".join(impls or candidates))

    def resolve_call(self, info: ModuleInfo, call: CallSite) -> Outcome:
        symbol = self.symbols.get(call.caller)
        context = (symbol.class_id or "") if symbol is not None else ""
        scope = self._scope_of(info, call.caller)
        kind = call.receiver
        if kind is ReceiverKind.NEW:
            type_id = self.resolve_path(call.receiver_type, info, scope, context)
            return Outcome("edge", type_id) if type_id in self.types else _EXTERNAL
        if kind is ReceiverKind.SELF:
            return self._on_type(context, call, info) if context else self._by_name(call)
        if kind is ReceiverKind.BARE:
            target = self.resolve_path(call.method, info, scope, context)
            if target in self.symbols:
                return Outcome("edge", target)
            if target == "" and call.method[:1].isupper():
                return _EXTERNAL  # Some(..), Ok(..), Box::new is DOTTED
            return Outcome("unresolved", reason=f"unknown function {call.text}")
        if kind is ReceiverKind.DOTTED:
            if call.receiver_type:
                return self._on_type(
                    self.resolve_path(call.receiver_type, info, scope, context), call, info
                )
            if call.parts[0] == "self" and len(call.parts) == 3 and context:
                field = (
                    self.types[context].fields.get(call.parts[1]) if context in self.types else None
                )
                if field is None:
                    return self._by_name(call)
                field_scope = self.types[context].package
                return self._on_type(self.resolve_path(field, info, field_scope, ""), call, info)
            target = self.resolve_path(SEP.join(call.parts), info, scope, context)
            if target in self.symbols and self.symbols[target].kind is not SymbolKind.CLASS:
                return Outcome("edge", target)
            owner = self.resolve_path(SEP.join(call.parts[:-1]), info, scope, context)
            if owner in self.types:
                return self._on_type(owner, call, info)
            if owner and owner in self.module_names:
                return Outcome("unresolved", reason=f"unknown function {call.text}")
            return _EXTERNAL  # std::, external crates, macros-generated paths outside the repo
        if kind is ReceiverKind.LITERAL:
            return _EXTERNAL
        return self._by_name(call)


class RustLanguage(TreeSitterLanguage):
    name = "rust"
    label = "Rust"
    extra = "rust"
    extensions: tuple[str, ...] = (".rs",)
    default_excludes: tuple[str, ...] = ("**/target/",)
    denylist = DENYLIST

    def load(self) -> Any:
        import tree_sitter
        import tree_sitter_rust

        return tree_sitter.Parser(tree_sitter.Language(tree_sitter_rust.language()))

    def module_names(
        self, files: Mapping[str, bytes], src_roots: tuple[str, ...]
    ) -> dict[str, tuple[str, bool]]:
        names: dict[str, tuple[str, bool]] = {}
        used: set[str] = set()
        for path in sorted(files):
            name = module_path(path) or posixpath.basename(path).removesuffix(".rs")
            while name in used:
                name += "_"
            used.add(name)
            names[path] = (name, False)
        return names

    def extract(self, info: ModuleInfo, root: Any) -> None:
        info.package = info.module
        _Extractor(info).collect(root)

    def resolver(self, modules: dict[str, ModuleInfo], denylist: frozenset[str]) -> RustResolver:
        return RustResolver(modules, denylist)
