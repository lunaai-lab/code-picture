"""Language plug-ins behind one interface (ADR 0005, Decision 7).

Everything after parsing and resolving (diff mapping, selection, rendering) is
language-neutral. A language supplies:

- the file extensions it owns and built-in default excludes,
- module (node-id prefix) names for its files,
- `parse(path, source, module, is_package) -> ModuleInfo | None` (None = skipped file),
- a call resolver over the parsed modules, and its base denylist for "likely" edges,
- whether it can run here (`available()`), and the extra that installs it if not.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from codepicture.languages.python import PythonLanguage
from codepicture.models import CallSite, EdgeKind, ExternalUse, ModuleInfo


class Outcome(Protocol):
    """How one call site resolved: `kind` is edge, external, internal or unresolved."""

    @property
    def kind(self) -> str: ...
    @property
    def target(self) -> str: ...
    @property
    def edge(self) -> EdgeKind: ...
    @property
    def reason(self) -> str: ...


class CallResolver(Protocol):
    def resolve_call(self, info: ModuleInfo, call: CallSite) -> Outcome: ...

    def module_of(self, dotted: str) -> str:
        """The repo module an import name points into, or "" if none."""
        ...

    def external_use(self, info: ModuleInfo, call: CallSite) -> ExternalUse | None:
        """Network, process, shell, file, database or env access by this call (ADR 0007)."""
        ...


class LanguageParser(Protocol):
    name: str
    extensions: tuple[str, ...]
    default_excludes: tuple[str, ...]
    extra: str  # pip extra that installs the parser; "" when built in

    def available(self) -> bool: ...

    def base_denylist(self) -> frozenset[str]: ...

    def module_names(
        self, paths: Iterable[str], src_roots: tuple[str, ...]
    ) -> dict[str, tuple[str, bool]]: ...

    def parse(
        self, path: str, source: bytes, module: str, is_package: bool
    ) -> ModuleInfo | None: ...

    def resolver(
        self, modules: dict[str, ModuleInfo], denylist: frozenset[str]
    ) -> CallResolver: ...


LANGUAGES: tuple[LanguageParser, ...] = (PythonLanguage(),)
EXTENSIONS: tuple[str, ...] = tuple(ext for lang in LANGUAGES for ext in lang.extensions)


def language_for(path: str) -> LanguageParser | None:
    for lang in LANGUAGES:
        if path.endswith(lang.extensions):
            return lang
    return None
