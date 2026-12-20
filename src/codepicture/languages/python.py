"""Python: stdlib `ast` parsing and the tiered resolver in `parser.py` / `resolver.py`."""

from __future__ import annotations

from collections.abc import Mapping

from codepicture.denylist import build_denylist
from codepicture.models import ModuleInfo
from codepicture.parser import detect_src_roots, module_name, parse_module
from codepicture.resolver import Resolver


class PythonLanguage:
    name: str = "python"
    extensions: tuple[str, ...] = (".py",)
    default_excludes: tuple[str, ...] = ()
    extra: str = ""
    label: str = "Python"

    def available(self) -> bool:
        return True

    def base_denylist(self) -> frozenset[str]:
        return build_denylist()

    def module_names(
        self, files: Mapping[str, bytes], src_roots: tuple[str, ...]
    ) -> dict[str, tuple[str, bool]]:
        """Dotted module names; a clash (`a.py` vs `a/__init__.py`) falls back to the path."""
        paths = sorted(files)
        roots = detect_src_roots(paths, src_roots)
        names: dict[str, tuple[str, bool]] = {}
        used: set[str] = set()
        for path in paths:
            name, is_package = module_name(path, roots)
            if name in used:
                name = path[: -len(".py")].replace("/", ".")
                while name in used:
                    name += "_"
            used.add(name)
            names[path] = (name, is_package)
        return names

    def parse(self, path: str, source: bytes, module: str, is_package: bool) -> ModuleInfo | None:
        return parse_module(source, path, module, is_package)

    def resolver(self, modules: dict[str, ModuleInfo], denylist: frozenset[str]) -> Resolver:
        return Resolver(modules, denylist)
