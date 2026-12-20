"""C# through tree-sitter (`pip install codepicture[csharp]`, ADR 0005).

Node ids are native qualified names (`Acme.Billing.Invoice.Total`); the box is the file,
named `<first namespace>.<FileStem>`. `partial` classes are one type across files, overloads
merge into one node, and field, property and event bodies map to their type. `using`
lines map to the file's module-level node. Files whose tree has an error node are skipped.
"""

from __future__ import annotations

import re
from typing import Any

from codepicture.external import CSHARP, first_string
from codepicture.languages.treesitter import (
    TreeSitterLanguage,
    mark_overloads,
    own_lines,
    short,
    text,
)
from codepicture.languages.typed import TypedResolver
from codepicture.models import (
    MODULE_LEVEL_NAME,
    CallSite,
    ImportBinding,
    ModuleInfo,
    ReceiverKind,
    Symbol,
    SymbolKind,
    TypeDecl,
)

_NAMESPACE = re.compile(rb"^\s*namespace\s+([A-Za-z_@][\w.]*)", re.MULTILINE)
_TYPES = {
    "class_declaration",
    "struct_declaration",
    "interface_declaration",
    "enum_declaration",
    "record_declaration",
    "record_struct_declaration",
}
_NAMESPACES = {"namespace_declaration", "file_scoped_namespace_declaration"}
_METHODS = {"method_declaration", "constructor_declaration", "local_function_statement"}
_LITERALS = {
    "string_literal",
    "verbatim_string_literal",
    "raw_string_literal",
    "interpolated_string_expression",
    "character_literal",
    "integer_literal",
    "real_literal",
    "boolean_literal",
    "null_literal",
}
_IMPLICIT_BASE = {"enum_declaration": "Enum", "struct_declaration": "ValueType"}

# object, string, collection, LINQ, Task and IDisposable members (ADR 0005, Decision 6).
DENYLIST = frozenset(
    """
    ToString Equals GetHashCode GetType ReferenceEquals MemberwiseClone Finalize CompareTo
    Clone Dispose DisposeAsync Parse TryParse Format Concat Join Split Trim TrimStart TrimEnd
    Replace Substring StartsWith EndsWith Contains IndexOf LastIndexOf ToUpper ToLower
    ToUpperInvariant ToLowerInvariant IsNullOrEmpty IsNullOrWhiteSpace PadLeft PadRight
    Add AddRange Remove RemoveAt RemoveAll Clear Insert Count Any All Select SelectMany Where
    First FirstOrDefault Last LastOrDefault Single SingleOrDefault ToList ToArray
    ToDictionary ToHashSet ToLookup OrderBy OrderByDescending ThenBy ThenByDescending GroupBy
    Sum Max Min Average Aggregate Distinct Skip Take Reverse Zip Concat Cast OfType AsEnumerable
    TryGetValue ContainsKey ContainsValue GetValueOrDefault Keys Values ForEach Find FindAll
    Exists Sort GetEnumerator MoveNext Reset Current Wait WaitAll WhenAll WhenAny Run Delay
    ConfigureAwait GetAwaiter GetResult FromResult Invoke BeginInvoke EndInvoke DynamicInvoke
    Write WriteLine WriteAsync WriteLineAsync Read ReadLine ReadToEnd ReadAsync Close Flush
    Append AppendLine AppendFormat
    """.split()
)


def _type_name(node: Any) -> str:
    return text(node).replace(" ", "")


class _Extractor:
    def __init__(self, info: ModuleInfo) -> None:
        self.info = info
        self.overloads: dict[str, int] = {}

    def collect(self, root: Any) -> None:
        info = self.info
        mod_id = info.module_level_id
        usings = [c for c in root.named_children if c.type == "using_directive"]
        file_level = [c for c in root.named_children if c.type not in _TYPES | _NAMESPACES]
        file_level = [c for c in file_level if c.type != "comment"]
        if file_level:
            self._module_level(file_level[0], file_level[-1])
            for child in file_level:
                own_lines(info, mod_id, child)
        for using in usings:
            self._using(using)
        self._members(root.named_children, namespace="")
        mark_overloads(info, self.overloads)

    def _module_level(self, first: Any, last: Any) -> None:
        """The file's module-level node, widened to cover `first`..`last`."""
        info = self.info
        mod_id = info.module_level_id
        start, end = first.start_point[0] + 1, last.end_point[0] + 1
        existing = info.symbols.get(mod_id)
        if existing is not None:
            start, end = min(start, existing.start_line), max(end, existing.end_line)
        info.symbols[mod_id] = Symbol(
            mod_id,
            MODULE_LEVEL_NAME,
            MODULE_LEVEL_NAME,
            info.module,
            info.path,
            SymbolKind.MODULE_LEVEL,
            start,
            end,
        )

    def _members(self, nodes: list[Any], namespace: str) -> None:
        for node in nodes:
            if node.type in _NAMESPACES:
                name = _type_name(node.child_by_field_name("name"))
                inner = f"{namespace}.{name}" if namespace else name
                if node.type == "file_scoped_namespace_declaration":
                    header = node.children[0]
                    self._module_level(header, header)
                    own_lines(self.info, self.info.module_level_id, header)
                    self._members(node.named_children, inner)
                    continue
                body = node.child_by_field_name("body")
                if body is not None:
                    for using in body.named_children:
                        if using.type == "using_directive":
                            self._using(using)
                    self._members(body.named_children, inner)
            elif node.type in _TYPES:
                self._type(node, outer="", namespace=namespace)

    def _using(self, node: Any) -> None:
        names = [c for c in node.named_children if c.type in ("identifier", "qualified_name")]
        if not names:
            return
        body = text(node)
        target = _type_name(names[-1])
        line = node.start_point[0] + 1
        alias = node.child_by_field_name("name")
        if alias is not None and len(names) > 1 or "=" in body:
            local = text(names[0]) if alias is None else text(alias)
            self.info.imports[local] = ImportBinding(local, target, line)
        else:
            self.info.star_imports.append(target)  # namespace, or a type for `using static`
            if any(c.type == "static" for c in node.children):
                self.info.static_imports.append(target)
        self.info.imported_modules.add(target)

    def _type(self, node: Any, outer: str, namespace: str) -> None:
        info = self.info
        name = text(node.child_by_field_name("name"))
        prefix = outer or namespace
        type_id = f"{prefix}.{name}" if prefix else name
        qualname = type_id.removeprefix(f"{namespace}.") if namespace else type_id
        decl = TypeDecl(type_id, name, outer=outer, package=namespace)
        if node.type in _IMPLICIT_BASE:
            decl.bases.append(_IMPLICIT_BASE[node.type])
        info.types.setdefault(type_id, decl)
        decl = info.types[type_id]  # partial parts in one file share the declaration
        info.symbols.setdefault(
            type_id,
            Symbol(
                type_id,
                name,
                qualname,
                info.module,
                info.path,
                SymbolKind.CLASS,
                node.start_point[0] + 1,
                node.end_point[0] + 1,
            ),
        )
        own_lines(info, type_id, node)
        for child in node.named_children:
            if child.type == "base_list":
                decl.bases += [
                    _type_name(c) for c in child.named_children if c.type != "argument_list"
                ]
            elif child.type == "parameter_list":  # record primary constructor
                for written, param in _parameters(child):
                    decl.fields[param] = written
        body = node.child_by_field_name("body")
        if body is None:
            return
        for member in body.named_children:
            kind = member.type
            if kind in _TYPES:
                self._type(member, outer=type_id, namespace=namespace)
            elif kind in ("method_declaration", "constructor_declaration"):
                self._method(member, decl, qualname)
            elif kind in ("field_declaration", "event_field_declaration"):
                declaration = next(
                    (c for c in member.named_children if c.type == "variable_declaration"), None
                )
                if declaration is not None:
                    written = _type_name(declaration.child_by_field_name("type"))
                    for declarator in declaration.named_children:
                        if declarator.type == "variable_declarator":
                            decl.fields[text(declarator.child_by_field_name("name"))] = written
                self._calls(member, type_id, {}, decl)
            elif kind == "property_declaration":
                written = _type_name(member.child_by_field_name("type"))
                decl.fields[text(member.child_by_field_name("name"))] = written
                self._calls(member, type_id, {}, decl)
            elif kind == "enum_member_declaration":
                decl.fields[text(member.child_by_field_name("name"))] = name
            else:  # indexers, operators, events, destructors: calls belong to the type
                self._calls(member, type_id, {}, decl)

    def _method(self, node: Any, decl: TypeDecl, type_qualname: str) -> None:
        info = self.info
        is_ctor = node.type == "constructor_declaration"
        name = decl.name if is_ctor else text(node.child_by_field_name("name"))
        sid = f"{decl.id}.{name}"
        params = node.child_by_field_name("parameters")
        pairs = _parameters(params) if params is not None else []
        locals_ = {param: written for written, param in pairs}
        returns = decl.name if is_ctor else _type_name(node.child_by_field_name("returns"))
        signature = f"({', '.join(f'{w} {p}' for w, p in pairs)}) → {returns}"
        if sid not in info.symbols:
            info.symbols[sid] = Symbol(
                sid,
                name,
                f"{type_qualname}.{name}",
                info.module,
                info.path,
                SymbolKind.METHOD,
                node.start_point[0] + 1,
                node.end_point[0] + 1,
                decl.id,
                signature,
            )
            self.overloads[sid] = 1
        else:
            self.overloads[sid] = self.overloads.get(sid, 1) + 1
        if is_ctor:
            decl.ctor = sid
        else:
            decl.methods.setdefault(name, sid)
        own_lines(info, sid, node)
        for child in node.named_children:
            if child.type == "constructor_initializer":
                head = child.children[1] if len(child.children) > 1 else None
                if head is not None and head.type == "base":
                    for base in decl.bases[:1]:
                        self._add(sid, ReceiverKind.NEW, (base,), child, base)
                self._calls(child, sid, locals_, decl, skip_self=True)
            elif child.type in ("block", "arrow_expression_clause"):
                self._calls(child, sid, locals_, decl)

    def _calls(
        self,
        node: Any,
        caller: str,
        locals_: dict[str, str],
        decl: TypeDecl,
        skip_self: bool = False,
    ) -> None:
        stack = list(reversed(node.named_children)) if skip_self else [node]
        while stack:
            current = stack.pop()
            kind = current.type
            if kind == "variable_declaration":
                written = _type_name(current.child_by_field_name("type"))
                for declarator in current.named_children:
                    if declarator.type != "variable_declarator":
                        continue
                    local_type = written
                    if written == "var":
                        local_type = ""
                        values = [
                            c
                            for c in declarator.named_children
                            if c.type == "object_creation_expression"
                        ]
                        if values:
                            local_type = _type_name(values[0].child_by_field_name("type"))
                    locals_[text(declarator.child_by_field_name("name"))] = local_type
            elif kind in ("foreach_statement", "catch_declaration", "declaration_expression"):
                type_node = current.child_by_field_name("type")
                name_node = current.child_by_field_name("left") or current.child_by_field_name(
                    "name"
                )
                if name_node is not None and name_node.type == "identifier":
                    written = _type_name(type_node) if type_node is not None else ""
                    locals_[text(name_node)] = "" if written == "var" else written
            elif kind == "lambda_expression":
                for param in current.named_children:
                    if param.type in ("implicit_parameter", "identifier"):
                        locals_[text(param)] = ""
                        break
            elif kind == "invocation_expression":
                self._invocation(current, caller, locals_)
            elif kind == "object_creation_expression":
                written = _type_name(current.child_by_field_name("type"))
                self._add(caller, ReceiverKind.NEW, (written,), current, written)
            elif kind in _TYPES or kind == "local_function_statement":
                if kind == "local_function_statement":
                    stack.extend(reversed(current.named_children))
                continue
            stack.extend(reversed(current.named_children))

    def _invocation(self, node: Any, caller: str, locals_: dict[str, str]) -> None:
        function = node.child_by_field_name("function")
        if function is None:
            return
        if function.type in ("identifier", "generic_name"):
            self._add(caller, ReceiverKind.BARE, (_simple(function),), node)
            return
        if function.type != "member_access_expression":
            self._add(caller, ReceiverKind.CHAIN, ("", _last_name(function)), node)
            return
        name = _simple(function.child_by_field_name("name"))
        obj = function.child_by_field_name("expression")
        if obj is None:
            self._add(caller, ReceiverKind.CHAIN, ("", name), node)
        elif obj.type == "this":
            self._add(caller, ReceiverKind.SELF, ("this", name), node)
        elif obj.type == "base":
            self._add(caller, ReceiverKind.SUPER, ("base", name), node)
        elif _is_dotted(obj):
            parts = (*text(obj).replace(" ", "").split("."), name)
            receiver_type = ""
            if len(parts) == 2 and parts[0] in locals_:
                receiver_type = locals_[parts[0]]
                if not receiver_type:
                    self._add(caller, ReceiverKind.CHAIN, parts, node)
                    return
            self._add(caller, ReceiverKind.DOTTED, parts, node, receiver_type)
        elif obj.type in _LITERALS or obj.type == "predefined_type":
            self._add(caller, ReceiverKind.LITERAL, ("", name), node)
        else:
            self._add(caller, ReceiverKind.CHAIN, ("", name), node)

    def _add(
        self,
        caller: str,
        receiver: ReceiverKind,
        parts: tuple[str, ...],
        node: Any,
        receiver_type: str = "",
    ) -> None:
        args = node.child_by_field_name("arguments")
        if args is None:
            args = next((c for c in node.named_children if c.type == "argument_list"), None)
        arg_text = short(text(args)[1:-1]) if args is not None else ""
        # `new ProcessStartInfo { FileName = "git" }`: the program may be in the initializer
        literal_source = text(node) if receiver is ReceiverKind.NEW else ""
        if receiver is ReceiverKind.NEW:
            receiver_type, parts = parts[0], (parts[0].split("<")[0].rsplit(".", 1)[-1],)
        if args is not None and not literal_source:
            literal_source = text(args)
        self.info.calls.append(
            CallSite(
                caller,
                receiver,
                parts,
                node.start_point[0] + 1,
                short(text(node)),
                arg_text,
                receiver_type,
                first_string(literal_source),
            )
        )


def _parameters(node: Any) -> list[tuple[str, str]]:
    """(type, name) pairs; `params T[] xs` hangs off the list itself in this grammar."""
    pairs: list[tuple[str, str]] = []
    for param in node.named_children:
        if param.type == "parameter":
            type_node = param.child_by_field_name("type")
            written = _type_name(type_node) if type_node is not None else ""
            pairs.append((written, text(param.child_by_field_name("name"))))
    loose_types = node.children_by_field_name("type")
    loose_names = node.children_by_field_name("name")
    for type_node, name_node in zip(loose_types, loose_names, strict=False):
        pairs.append((f"params {_type_name(type_node)}", text(name_node)))
    return pairs


def _simple(node: Any) -> str:
    if node.type == "generic_name":
        return text(node.named_children[0])
    return text(node)


def _last_name(node: Any) -> str:
    names = [c for c in node.named_children if c.type in ("identifier", "generic_name")]
    if node.type == "member_binding_expression" or not names:
        name = node.child_by_field_name("name")
        if name is not None:
            return _simple(name)
    for child in reversed(node.named_children):
        found = _last_name(child) if child.named_children else ""
        if child.type in ("member_binding_expression", "member_access_expression") and found:
            return found
    return _simple(names[-1]) if names else ""


def _is_dotted(node: Any) -> bool:
    """`a`, `a.b`, `this.a`: plain names only, no calls or indexing in the receiver."""
    if node.type in ("identifier", "this"):
        return True
    if node.type == "member_access_expression":
        obj = node.child_by_field_name("expression")
        return obj is not None and _is_dotted(obj)
    return False


class CSharpResolver(TypedResolver):
    parent_packages = True
    external_rules = CSHARP
    # SDK projects' implicit global usings (ImplicitUsings) that hold I/O types
    implicit_packages = ("System", "System.IO", "System.Net.Http")


class CSharpLanguage(TreeSitterLanguage):
    name = "csharp"
    label = "C#"
    extra = "csharp"
    extensions: tuple[str, ...] = (".cs",)
    default_excludes: tuple[str, ...] = (
        "**/bin/",
        "**/obj/",
        "*.Designer.cs",
        "*.g.cs",
        "*.g.i.cs",
        "*.generated.cs",
    )
    denylist = DENYLIST
    package_pattern = _NAMESPACE

    def load(self) -> Any:
        import tree_sitter
        import tree_sitter_c_sharp

        return tree_sitter.Parser(tree_sitter.Language(tree_sitter_c_sharp.language()))

    def extract(self, info: ModuleInfo, root: Any) -> None:
        _Extractor(info).collect(root)

    def resolver(self, modules: dict[str, ModuleInfo], denylist: frozenset[str]) -> CSharpResolver:
        return CSharpResolver(modules, denylist)
