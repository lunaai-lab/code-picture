"""Shared plumbing for the tree-sitter languages (Java, C#, Rust): loading, naming, parsing.

tree-sitter is imported only inside the loader, so the core never needs it (ADR 0005).
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from codepicture.languages.typed import TypedResolver
from codepicture.models import ModuleInfo, Symbol
from codepicture.textsafe import mask_secrets

if TYPE_CHECKING:
    from codepicture.languages import CallResolver

ARG_LIMIT = 80


def text(node: Any) -> str:
    return str(node.text.decode("utf-8", "replace"))


def short(value: str) -> str:
    value = mask_secrets(" ".join(value.split()))
    return value if len(value) <= ARG_LIMIT else value[: ARG_LIMIT - 3] + "..."


def own_lines(info: ModuleInfo, sid: str, node: Any) -> None:
    owner = info.line_owner
    start, end = node.start_point[0] + 1, node.end_point[0] + 1
    for line in range(start, min(end, len(owner) - 1) + 1):
        owner[line] = sid


def mark_overloads(info: ModuleInfo, counts: dict[str, int]) -> None:
    """Merged overloads keep the first signature plus `(+N overloads)` (ADR 0005, Decision 8)."""
    for sid, count in counts.items():
        if count > 1:
            symbol = info.symbols[sid]
            info.symbols[sid] = Symbol(
                symbol.id,
                symbol.name,
                symbol.qualname,
                symbol.module,
                symbol.path,
                symbol.kind,
                symbol.start_line,
                symbol.end_line,
                symbol.class_id,
                f"{symbol.signature} (+{count - 1} overloads)",
            )


class TreeSitterLanguage:
    """Base for one tree-sitter language; subclasses set the class attributes and `extract`."""

    name: str = ""
    label: str = ""
    extra: str = ""
    extensions: tuple[str, ...] = ()
    default_excludes: tuple[str, ...] = ()
    denylist: frozenset[str] = frozenset()
    package_pattern: re.Pattern[bytes] = re.compile(rb"(?!)")

    def __init__(self, loader: Callable[[], Any] | None = None) -> None:
        self._loader = loader or self.load
        self._parser: Any = None
        self._missing = False

    def load(self) -> Any:  # pragma: no cover - overridden
        raise ImportError(self.name)

    def available(self) -> bool:
        if self._parser is None and not self._missing:
            try:
                self._parser = self._loader()
            except ImportError:
                self._missing = True
        return self._parser is not None

    def base_denylist(self) -> frozenset[str]:
        return self.denylist

    def package_of(self, source: bytes) -> str:
        match = self.package_pattern.search(source)
        return match.group(1).decode() if match else ""

    def module_names(
        self, files: Mapping[str, bytes], src_roots: tuple[str, ...]
    ) -> dict[str, tuple[str, bool]]:
        """`<package>.<FileStem>`, made unique with `_` on a clash."""
        names: dict[str, tuple[str, bool]] = {}
        used: set[str] = set()
        for path in sorted(files):
            package = self.package_of(files[path])
            stem = posixpath.basename(path).rsplit(".", 1)[0]
            name = f"{package}.{stem}" if package else stem
            while name in used:
                name += "_"
            used.add(name)
            names[path] = (name, False)
        return names

    def parse(self, path: str, source: bytes, module: str, is_package: bool) -> ModuleInfo | None:
        if not self.available():
            return None
        tree = self._parser.parse(source)
        if tree.root_node.has_error:
            return None  # partial trees would draw a misleading picture
        info = ModuleInfo(module=module, path=path, is_package=False)
        info.package = self.package_of(source)
        info.line_owner = [""] * (source.count(b"\n") + 3)
        self.extract(info, tree.root_node)
        return info

    def extract(self, info: ModuleInfo, root: Any) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def resolver(self, modules: dict[str, ModuleInfo], denylist: frozenset[str]) -> CallResolver:
        return TypedResolver(modules, denylist)
