"""Extract symbols, imports, base classes and call sites with stdlib `ast`.

Source is parsed, never imported or executed. Nested functions, lambdas and classes defined
inside a function fold into their outermost named function or method.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from dataclasses import replace

from codepicture.models import (
    MODULE_LEVEL_NAME,
    CallSite,
    ImportBinding,
    ModuleInfo,
    ReceiverKind,
    Symbol,
    SymbolKind,
)
from codepicture.textsafe import mask_secrets

_FuncDef = ast.FunctionDef | ast.AsyncFunctionDef
_FUNC_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)
_DEF_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_LITERALS = (
    ast.Constant,
    ast.JoinedStr,
    ast.List,
    ast.Dict,
    ast.Set,
    ast.Tuple,
    ast.ListComp,
    ast.DictComp,
    ast.SetComp,
    ast.BinOp,
)
_BUILTIN_CONSTRUCTORS = frozenset(
    {"str", "bytes", "bytearray", "list", "dict", "set", "frozenset", "tuple", "int", "float"}
)


def detect_src_roots(paths: Iterable[str], configured: tuple[str, ...]) -> tuple[str, ...]:
    """Configured roots, else `src` when the repo has a src/ layout. The repo root is implied."""
    if configured:
        return configured
    return ("src",) if any(path.startswith("src/") for path in paths) else ()


def module_name(path: str, roots: tuple[str, ...]) -> tuple[str, bool]:
    """Dotted module name for a project-relative path, and whether it is a package."""
    rel = path
    for root in sorted(roots, key=len, reverse=True):
        if root and path.startswith(root + "/"):
            rel = path[len(root) + 1 :]
            break
    parts = rel[: -len(".py")].split("/")
    is_package = parts[-1] == "__init__"
    if is_package and len(parts) > 1:
        parts = parts[:-1]
    return ".".join(parts), is_package


def _span(node: _FuncDef | ast.ClassDef) -> tuple[int, int]:
    start = min([node.lineno, *(dec.lineno for dec in node.decorator_list)])
    return start, node.end_lineno or node.lineno


def _dotted(node: ast.expr) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _base_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Subscript):  # Generic[T], Base[int]
        node = node.value
    return _dotted(node)


def _target_names(target: ast.expr) -> Iterable[str]:
    for node in ast.walk(target):
        if isinstance(node, ast.Name):
            yield node.id


def _resolve_relative(module: str, is_package: bool, level: int, name: str | None) -> str:
    package = module.split(".") if is_package else module.split(".")[:-1]
    if level > 1:
        package = package[: max(0, len(package) - (level - 1))]
    parts = [*package, *([name] if name else [])]
    return ".".join(part for part in parts if part)


_MAX_RETURNS = 3
_LITERAL_TYPES = {
    ast.List: "list",
    ast.ListComp: "list",
    ast.Dict: "dict",
    ast.DictComp: "dict",
    ast.Set: "set",
    ast.SetComp: "set",
    ast.Tuple: "tuple",
    ast.JoinedStr: "str",
    ast.Compare: "bool",
}


def _param(arg: ast.arg) -> str:
    return f"{arg.arg}: {ast.unparse(arg.annotation)}" if arg.annotation else arg.arg


def _own_nodes(node: _FuncDef) -> list[ast.AST]:
    """Nodes of a function body, not of functions, lambdas or classes nested in it."""
    found: list[ast.AST] = []
    stack: list[ast.AST] = list(node.body)
    while stack:
        current = stack.pop()
        found.append(current)
        if not isinstance(current, (*_DEF_TYPES, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(current))
    return found


def _value_type(value: ast.expr) -> str:
    """A best-effort name for what a `return` statement returns."""
    if isinstance(value, ast.Constant):
        return "None" if value.value is None else type(value.value).__name__
    if isinstance(value, ast.Call):
        name = _dotted(value.func)
        if name is None:
            return "?"
        last = name.rsplit(".", 1)[-1]
        return name if last[:1].isupper() else f"{name}()"  # Foo(...) vs helper(...)
    if isinstance(value, ast.BinOp):
        for side in (value.left, value.right):  # `total * 0.9` -> float
            if isinstance(side, ast.Constant) and type(side.value) in (int, float):
                return "float" if isinstance(side.value, float) else _value_type(value.left)
        return _value_type(value.left)
    if isinstance(value, ast.UnaryOp) and isinstance(value.op, ast.Not):
        return "bool"
    for literal, name in _LITERAL_TYPES.items():
        if isinstance(value, literal):
            return name
    return _dotted(value) or "?"


def _returns(node: _FuncDef) -> str:
    """Annotated return type, else one inferred from return statements (marked `~`)."""
    if node.returns is not None:
        return ast.unparse(node.returns)
    own = _own_nodes(node)
    if any(isinstance(item, (ast.Yield, ast.YieldFrom)) for item in own):
        return "~generator"
    returns = sorted(
        (item for item in own if isinstance(item, ast.Return)),
        key=lambda item: (item.lineno, item.col_offset),
    )
    kinds = ["None" if item.value is None else _value_type(item.value) for item in returns]
    if not kinds:
        return "None"
    unique = list(dict.fromkeys(kinds))
    shown = " | ".join(unique[:_MAX_RETURNS]) + (" | ..." if len(unique) > _MAX_RETURNS else "")
    return f"~{shown}"


def _signature(node: _FuncDef, bound: bool, constructs: str) -> str:
    """`(items: list, *, rate: float) → Decimal`, without self/cls."""
    args = node.args
    positional = [*args.posonlyargs, *args.args][1 if bound else 0 :]
    params = [_param(arg) for arg in positional]
    if args.vararg is not None:
        params.append("*" + _param(args.vararg))
    elif args.kwonlyargs:
        params.append("*")
    params += [_param(arg) for arg in args.kwonlyargs]
    if args.kwarg is not None:
        params.append("**" + _param(args.kwarg))
    returns = constructs or _returns(node)
    return f"({', '.join(params)}) → {returns}"


class _Extractor:
    def __init__(self, info: ModuleInfo, line_count: int) -> None:
        self.info = info
        info.line_owner = [""] * (line_count + 2)

    # Symbols -------------------------------------------------------------------------

    def _add_symbol(self, symbol: Symbol, start: int, end: int) -> None:
        self.info.symbols.setdefault(symbol.id, symbol)
        owner = self.info.line_owner
        for line in range(start, min(end, len(owner) - 1) + 1):
            owner[line] = symbol.id

    def collect(self, tree: ast.Module) -> None:
        info = self.info
        mod_id = info.module_level_id
        module_stmts = [stmt for stmt in tree.body if not isinstance(stmt, _DEF_TYPES)]
        if module_stmts:
            start = module_stmts[0].lineno
            end = max(stmt.end_lineno or stmt.lineno for stmt in module_stmts)
            symbol = Symbol(
                mod_id,
                MODULE_LEVEL_NAME,
                MODULE_LEVEL_NAME,
                info.module,
                info.path,
                SymbolKind.MODULE_LEVEL,
                start,
                end,
            )
            for stmt in module_stmts:
                self._add_symbol(symbol, stmt.lineno, stmt.end_lineno or stmt.lineno)
        for stmt in tree.body:
            if isinstance(stmt, _FUNC_TYPES):
                symbol_id = self._function(stmt, prefix="", class_id=None)
                info.top_level[stmt.name] = symbol_id
            elif isinstance(stmt, ast.ClassDef):
                info.top_level[stmt.name] = self._class(stmt, prefix="")
            else:
                for node in ast.walk(stmt):
                    self._import(node)
                    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                        info.top_level.setdefault(node.id, "")
                self._calls(stmt, mod_id, None)

    def _function(self, node: _FuncDef, prefix: str, class_id: str | None) -> str:
        info = self.info
        qualname = f"{prefix}{node.name}"
        symbol_id = f"{info.module}.{qualname}"
        start, end = _span(node)
        kind = SymbolKind.METHOD if class_id else SymbolKind.FUNCTION
        args = node.args
        positional = [*args.posonlyargs, *args.args]
        is_static = any(_dotted(dec) == "staticmethod" for dec in node.decorator_list)
        bound = bool(class_id and positional and not is_static)
        class_name = prefix.rstrip(".").rsplit(".", 1)[-1]
        signature = _signature(node, bound, class_name if node.name == "__init__" else "")
        self._add_symbol(
            Symbol(
                symbol_id,
                node.name,
                qualname,
                info.module,
                info.path,
                kind,
                start,
                end,
                class_id,
                signature,
            ),
            start,
            end,
        )
        if bound:
            info.first_params[symbol_id] = positional[0].arg
        local_names = info.local_names.setdefault(symbol_id, set())
        local_defs = info.local_defs.setdefault(symbol_id, set())
        for arg in [*positional, *args.kwonlyargs, args.vararg, args.kwarg]:
            if arg is not None:
                local_names.add(arg.arg)
        for child in ast.walk(node):
            self._import(child)
            if child is node:
                continue
            if isinstance(child, _DEF_TYPES):
                local_defs.add(child.name)
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                local_names.add(child.id)
            elif isinstance(child, ast.arg):
                local_names.add(child.arg)
        self._calls(node, symbol_id, symbol_id)
        return symbol_id

    def _class(self, node: ast.ClassDef, prefix: str) -> str:
        info = self.info
        qualname = f"{prefix}{node.name}"
        class_id = f"{info.module}.{qualname}"
        start, end = _span(node)
        self._add_symbol(
            Symbol(
                class_id,
                node.name,
                qualname,
                info.module,
                info.path,
                SymbolKind.CLASS,
                start,
                end,
                signature=f"(...) → {node.name}",
            ),
            start,
            end,
        )
        info.class_bases[class_id] = [
            name for name in (_base_name(base) for base in node.bases) if name
        ]
        for expr in [*node.decorator_list, *node.bases, *(kw.value for kw in node.keywords)]:
            self._calls(expr, class_id, None)
        for stmt in node.body:
            if isinstance(stmt, _FUNC_TYPES):
                self._function(stmt, prefix=f"{qualname}.", class_id=class_id)
            elif isinstance(stmt, ast.ClassDef):
                self._class(stmt, prefix=f"{qualname}.")
            else:
                for child in ast.walk(stmt):
                    self._import(child)
                self._calls(stmt, class_id, None)
        return class_id

    # Imports -------------------------------------------------------------------------

    def _import(self, node: ast.AST) -> None:
        info = self.info
        if isinstance(node, ast.Import):
            for alias in node.names:
                info.imported_modules.add(alias.name)
                if alias.asname:
                    binding = ImportBinding(alias.asname, alias.name, node.lineno)
                else:
                    top = alias.name.split(".")[0]
                    binding = ImportBinding(top, top, node.lineno)
                info.imports.setdefault(binding.local, binding)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                source = _resolve_relative(info.module, info.is_package, node.level, node.module)
            else:
                source = node.module or ""
            for alias in node.names:
                if alias.name == "*":
                    info.star_imports.append(source)
                    info.imported_modules.add(source)
                    continue
                target = f"{source}.{alias.name}" if source else alias.name
                info.imported_modules.add(target)
                local = alias.asname or alias.name
                info.imports.setdefault(local, ImportBinding(local, target, node.lineno))

    # Calls ---------------------------------------------------------------------------

    def _calls(self, root: ast.AST, caller: str, method_id: str | None) -> None:
        first_param = self.info.first_params.get(method_id or "")
        for node in ast.walk(root):
            if isinstance(node, ast.Call):
                self.info.calls.append(_call_site(node, caller, first_param))
            elif isinstance(node, ast.Subscript):
                site = _env_read(node, caller)
                if site is not None:
                    self.info.env_reads.append(site)


def _short(text: str, limit: int = 80) -> str:
    text = mask_secrets(text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _call_args(node: ast.Call) -> str:
    """The call's arguments as written, e.g. `cart.items, rate=0.2`."""
    parts = [ast.unparse(arg) for arg in node.args]
    for keyword in node.keywords:
        value = ast.unparse(keyword.value)
        parts.append(f"{keyword.arg}={value}" if keyword.arg else f"**{value}")
    return _short(", ".join(parts))


def _first_literal(node: ast.Call) -> str:
    """The first positional argument if it is a string, or the first string of a list/tuple."""
    first: ast.expr | None = node.args[0] if node.args else None
    if first is None:
        first = next((kw.value for kw in node.keywords if kw.arg == "args"), None)
    if isinstance(first, (ast.List, ast.Tuple)) and first.elts:
        first = first.elts[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return _short(first.value)
    return ""


def _shell_true(node: ast.Call) -> bool:
    return any(
        kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True
        for kw in node.keywords
    )


def _call_site(node: ast.Call, caller: str, first_param: str | None) -> CallSite:
    return replace(
        _call_target(node, caller, first_param),
        args=_call_args(node),
        literal=_first_literal(node),
        shell=_shell_true(node),
    )


def _env_read(node: ast.Subscript, caller: str) -> CallSite | None:
    """`os.environ["KEY"]` or `environ["KEY"]` as a pseudo call site, else None."""
    name = _dotted(node.value)
    if name is None or name.rsplit(".", 1)[-1] != "environ":
        return None
    key = node.slice
    literal = key.value if isinstance(key, ast.Constant) and isinstance(key.value, str) else ""
    parts = tuple(name.split("."))
    receiver = ReceiverKind.BARE if len(parts) == 1 else ReceiverKind.DOTTED
    return CallSite(caller, receiver, parts, node.lineno, name, literal=_short(literal))


def _call_target(node: ast.Call, caller: str, first_param: str | None) -> CallSite:
    func = node.func
    text = _short(ast.unparse(func))
    line = node.lineno
    if isinstance(func, ast.Name):
        return CallSite(caller, ReceiverKind.BARE, (func.id,), line, text)
    if not isinstance(func, ast.Attribute):
        return CallSite(caller, ReceiverKind.DYNAMIC, (), line, text)
    attrs: list[str] = []
    base: ast.expr = func
    while isinstance(base, ast.Attribute):
        attrs.append(base.attr)
        base = base.value
    attrs.reverse()
    parts = tuple(attrs)
    if isinstance(base, ast.Name):
        if first_param and base.id == first_param:
            return CallSite(caller, ReceiverKind.SELF, parts, line, text)
        return CallSite(caller, ReceiverKind.DOTTED, (base.id, *parts), line, text)
    if isinstance(base, ast.Call) and isinstance(base.func, ast.Name):
        if base.func.id == "super" and len(parts) == 1:
            return CallSite(caller, ReceiverKind.SUPER, parts, line, text)
        if base.func.id in _BUILTIN_CONSTRUCTORS:
            return CallSite(caller, ReceiverKind.LITERAL, parts, line, text)
    if isinstance(base, _LITERALS):
        return CallSite(caller, ReceiverKind.LITERAL, parts, line, text)
    return CallSite(caller, ReceiverKind.CHAIN, parts, line, text)


def parse_module(source: bytes, path: str, module: str, is_package: bool) -> ModuleInfo | None:
    """Parse one file. Returns None if it cannot be parsed (syntax, encoding, nesting)."""
    try:
        tree = ast.parse(source, filename=path)
    except (SyntaxError, ValueError, UnicodeDecodeError, RecursionError, MemoryError):
        return None
    info = ModuleInfo(module=module, path=path, is_package=is_package)
    extractor = _Extractor(info, source.count(b"\n") + 1)
    try:
        extractor.collect(tree)
    except RecursionError:
        return None
    return info
