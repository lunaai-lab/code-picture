"""Java through tree-sitter (`pip install codepicture[java]`, ADR 0005).

Node ids are native qualified names (`com.acme.Invoice.total`); the box is the file, named
`<package>.<FileStem>`. Overloads merge into one node per name and type. Field initialisers
and static blocks map to their class; `package` and `import` lines to the file's
module-level node. Files whose tree has an error node are skipped, like Python syntax errors.
"""

from __future__ import annotations

import re
from typing import Any

from codepicture.external import first_string
from codepicture.languages.treesitter import (
    TreeSitterLanguage,
    mark_overloads,
    own_lines,
    short,
    text,
)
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

_PACKAGE = re.compile(rb"^\s*package\s+([A-Za-z_][\w.]*)\s*;", re.MULTILINE)
_TYPES = {
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "record_declaration",
    "annotation_type_declaration",
}
_LITERALS = {
    "string_literal",
    "character_literal",
    "decimal_integer_literal",
    "decimal_floating_point_literal",
    "true",
    "false",
    "null_literal",
    "array_creation_expression",
}

# Object, String and common collection, stream and Optional methods (ADR 0005, Decision 6).
DENYLIST = frozenset(
    """
    equals hashCode toString getClass clone finalize notify notifyAll wait compareTo
    length charAt substring indexOf lastIndexOf isEmpty isBlank trim strip split format
    replace replaceAll startsWith endsWith contains toLowerCase toUpperCase matches concat
    valueOf join chars getBytes intern repeat lines formatted
    get set add addAll remove removeAll removeIf put putAll putIfAbsent getOrDefault
    containsKey containsValue keySet values entrySet size clear iterator forEach of copyOf
    stream parallelStream map filter flatMap reduce collect toList toArray sorted distinct
    limit skip findFirst findAny anyMatch allMatch noneMatch count min max peek
    orElse orElseGet orElseThrow ifPresent isPresent empty ofNullable
    close read write flush append next hasNext apply accept test run call getKey getValue
    sort subList indexOf asList println print printf
    """.split()
)


class _Extractor:
    def __init__(self, info: ModuleInfo) -> None:
        self.info = info
        self.overloads: dict[str, int] = {}

    def _own(self, sid: str, node: Any) -> None:
        own_lines(self.info, sid, node)

    def collect(self, root: Any) -> None:
        info = self.info
        mod_id = info.module_level_id
        file_level = [child for child in root.named_children if child.type not in _TYPES]
        file_level = [child for child in file_level if child.type != "line_comment"]
        file_level = [child for child in file_level if child.type != "block_comment"]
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
        for child in root.named_children:
            if child.type == "package_declaration":
                self._own(mod_id, child)
            elif child.type == "import_declaration":
                self._own(mod_id, child)
                self._import(child)
            elif child.type in _TYPES:
                self._type(child, outer="")
        mark_overloads(info, self.overloads)

    def _import(self, node: Any) -> None:
        body = text(node).removeprefix("import").strip().removesuffix(";").strip()
        static = body.startswith("static ")
        name = body.removeprefix("static ").replace(" ", "")
        line = node.start_point[0] + 1
        if name.endswith(".*"):
            self.info.star_imports.append(name[:-2])
            if static:
                self.info.static_imports.append(name[:-2])
        else:
            local = name.rsplit(".", 1)[-1]
            self.info.imports[local] = ImportBinding(local, name, line)
        self.info.imported_modules.add(name.rsplit(".", 1)[0] if static else name)

    def _type(self, node: Any, outer: str) -> None:
        info = self.info
        name = text(node.child_by_field_name("name"))
        prefix = outer or info.package
        type_id = f"{prefix}.{name}" if prefix else name
        qualname = type_id.removeprefix(f"{info.package}.") if info.package else type_id
        decl = TypeDecl(type_id, name, outer=outer, package=info.package)
        implicit = {"enum_declaration": "Enum", "record_declaration": "Record"}
        if node.type in implicit:  # java.lang base: values(), ordinal(), equals(), ...
            decl.bases.append(implicit[node.type])
        info.types[type_id] = decl
        info.symbols[type_id] = Symbol(
            type_id,
            name,
            qualname,
            info.module,
            info.path,
            SymbolKind.CLASS,
            node.start_point[0] + 1,
            node.end_point[0] + 1,
        )
        self._own(type_id, node)
        superclass = node.child_by_field_name("superclass")
        if superclass is not None:
            decl.bases += [text(c) for c in superclass.named_children]
        for child in node.named_children:
            if child.type in ("super_interfaces", "extends_interfaces"):
                for type_list in child.named_children:
                    decl.bases += [text(c) for c in type_list.named_children]
        params = node.child_by_field_name("parameters")  # record components
        if params is not None:
            for param in params.named_children:
                if param.type == "formal_parameter":
                    decl.fields[text(param.child_by_field_name("name"))] = text(
                        param.child_by_field_name("type")
                    )
        body = node.child_by_field_name("body")
        if body is None:
            return
        for member in body.named_children:
            if member.type in _TYPES:
                self._type(member, outer=type_id)
            elif member.type in ("method_declaration", "constructor_declaration"):
                self._method(member, decl, qualname)
            elif member.type == "field_declaration":
                written = text(member.child_by_field_name("type"))
                for declarator in member.children_by_field_name("declarator"):
                    decl.fields[text(declarator.child_by_field_name("name"))] = written
                self._calls(member, type_id, {}, decl)
            elif member.type == "enum_body_declarations":
                for inner in member.named_children:
                    if inner.type in ("method_declaration", "constructor_declaration"):
                        self._method(inner, decl, qualname)
                    elif inner.type in _TYPES:
                        self._type(inner, outer=type_id)
            elif member.type == "enum_constant":
                decl.fields[text(member.child_by_field_name("name"))] = name
                self._calls(member, type_id, {}, decl)
            elif member.type in ("static_initializer", "block"):
                self._calls(member, type_id, {}, decl)

    def _method(self, node: Any, decl: TypeDecl, type_qualname: str) -> None:
        info = self.info
        is_ctor = node.type == "constructor_declaration"
        name = decl.name if is_ctor else text(node.child_by_field_name("name"))
        sid = f"{decl.id}.{name}"
        params = node.child_by_field_name("parameters")
        locals_: dict[str, str] = {}
        rendered: list[str] = []
        for param in params.named_children if params is not None else []:
            if param.type in ("formal_parameter", "spread_parameter"):
                type_node = param.child_by_field_name("type") or param.named_children[0]
                name_node = param.child_by_field_name("name") or param.named_children[-1]
                written = text(type_node)
                if param.type == "spread_parameter":
                    written += "..."
                    name_node = param.named_children[-1]
                    if name_node.type == "variable_declarator":
                        name_node = name_node.child_by_field_name("name")
                locals_[text(name_node)] = written
                rendered.append(f"{written} {text(name_node)}")
        returns = decl.name if is_ctor else text(node.child_by_field_name("type"))
        signature = f"({', '.join(rendered)}) → {returns}"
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
            self.overloads[sid] += 1
        if is_ctor:
            decl.ctor = sid
        else:
            decl.methods.setdefault(name, sid)
        self._own(sid, node)
        body = node.child_by_field_name("body")
        if body is not None:
            self._calls(body, sid, locals_, decl)

    def _calls(self, node: Any, caller: str, locals_: dict[str, str], decl: TypeDecl) -> None:
        stack = [node]
        while stack:
            current = stack.pop()
            kind = current.type
            if kind == "local_variable_declaration":
                written = text(current.child_by_field_name("type"))
                for declarator in current.children_by_field_name("declarator"):
                    value = declarator.child_by_field_name("value")
                    local_type = written
                    if written == "var":
                        local_type = ""
                        if value is not None and value.type == "object_creation_expression":
                            local_type = text(value.child_by_field_name("type"))
                    locals_[text(declarator.child_by_field_name("name"))] = local_type
            elif kind == "enhanced_for_statement":
                written = text(current.child_by_field_name("type"))
                locals_[text(current.child_by_field_name("name"))] = (
                    "" if written == "var" else written
                )
            elif kind == "catch_formal_parameter":
                types = [c for c in current.named_children if c.type == "catch_type"]
                caught = [text(t) for t in types[0].named_children] if types else []
                name_node = current.child_by_field_name("name")
                if name_node is not None:  # a multi-catch has no single type
                    locals_[text(name_node)] = caught[0] if len(caught) == 1 else ""
            elif kind == "lambda_expression":
                params = current.child_by_field_name("parameters")
                if params is not None and params.type == "identifier":
                    locals_[text(params)] = ""
            elif kind == "method_invocation":
                self._invocation(current, caller, locals_)
            elif kind == "object_creation_expression":
                written = text(current.child_by_field_name("type"))
                self._add(caller, ReceiverKind.NEW, (written,), current, written)
            elif kind == "explicit_constructor_invocation":
                head = current.child_by_field_name("constructor")
                if head is not None and head.type == "super":
                    for base in decl.bases[:1]:
                        self._add(caller, ReceiverKind.NEW, (base,), current, base)
            elif kind in _TYPES:
                continue  # local classes are not drawn
            stack.extend(reversed(current.named_children))

    def _invocation(self, node: Any, caller: str, locals_: dict[str, str]) -> None:
        name = text(node.child_by_field_name("name"))
        obj = node.child_by_field_name("object")
        if obj is None:
            self._add(caller, ReceiverKind.BARE, (name,), node)
            return
        if obj.type == "this":
            self._add(caller, ReceiverKind.SELF, ("this", name), node)
        elif obj.type == "super":
            self._add(caller, ReceiverKind.SUPER, ("super", name), node)
        elif obj.type in ("identifier", "field_access") and _is_dotted(obj):
            parts = (*text(obj).replace(" ", "").split("."), name)
            receiver_type = ""
            if len(parts) == 2 and parts[0] in locals_:
                receiver_type = locals_[parts[0]]
                if not receiver_type:
                    self._add(caller, ReceiverKind.CHAIN, parts, node)
                    return
            self._add(caller, ReceiverKind.DOTTED, parts, node, receiver_type)
        elif obj.type in _LITERALS:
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
        arg_text = short(text(args)[1:-1]) if args is not None else ""
        if receiver is ReceiverKind.NEW:
            receiver_type, parts = parts[0], (parts[0].split("<")[0].rsplit(".", 1)[-1],)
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


def _is_dotted(node: Any) -> bool:
    """`a`, `a.b`, `this.a`: plain names only, no calls or indexing in the receiver."""
    if node.type in ("identifier", "this"):
        return True
    if node.type == "field_access":
        obj = node.child_by_field_name("object")
        return obj is not None and _is_dotted(obj)
    return False


class JavaLanguage(TreeSitterLanguage):
    name = "java"
    label = "Java"
    extra = "java"
    extensions: tuple[str, ...] = (".java",)
    default_excludes: tuple[str, ...] = ("**/target/", "**/build/", "**/bin/")
    denylist = DENYLIST
    package_pattern = _PACKAGE

    def load(self) -> Any:
        import tree_sitter
        import tree_sitter_java

        return tree_sitter.Parser(tree_sitter.Language(tree_sitter_java.language()))

    def extract(self, info: ModuleInfo, root: Any) -> None:
        _Extractor(info).collect(root)
