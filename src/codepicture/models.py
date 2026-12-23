"""Data shared by analysis and rendering."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from codepicture.textsafe import clean_name, mixes_alphabets


class SymbolKind(StrEnum):
    FUNCTION = "function"
    METHOD = "method"
    CLASS = "class"
    MODULE_LEVEL = "module_level"


class ChangeStatus(StrEnum):
    UNCHANGED = "unchanged"
    ADDED = "added"
    CHANGED = "changed"
    DELETED = "deleted"


class EdgeKind(StrEnum):
    SOLID = "solid"
    LIKELY = "likely"
    IMPORT = "import"


class ReceiverKind(StrEnum):
    BARE = "bare"  # foo()
    DOTTED = "dotted"  # a.b.c() where `a` is a plain name
    SELF = "self"  # self.m()
    CLS = "cls"  # cls.m()
    SUPER = "super"  # super().m()
    LITERAL = "literal"  # "x".join(), [].append()
    CHAIN = "chain"  # foo().bar(), x[0].m()
    DYNAMIC = "dynamic"  # f()(), (lambda: 0)()
    NEW = "new"  # new Foo() in Java / C#


MODULE_LEVEL_NAME = "<module>"


@dataclass(frozen=True)
class Symbol:
    """A function, method, class, or the module-level code of one file."""

    id: str
    name: str
    qualname: str
    module: str
    path: str
    kind: SymbolKind
    start_line: int
    end_line: int
    class_id: str | None = None
    signature: str = ""

    @property
    def label(self) -> str:
        if self.kind is SymbolKind.MODULE_LEVEL:
            return "module-level code"
        if self.kind is SymbolKind.CLASS:
            return self.qualname
        return f"{self.qualname}()"


@dataclass(frozen=True)
class ImportBinding:
    """`local` names `target`, a fully qualified dotted name (relative imports resolved)."""

    local: str
    target: str
    line: int


@dataclass(frozen=True)
class CallSite:
    caller: str
    receiver: ReceiverKind
    parts: tuple[str, ...]
    line: int
    text: str
    args: str = ""
    receiver_type: str = ""  # typed languages: declared type of a local/parameter receiver
    literal: str = ""  # first positional argument when it is a string (or a list of them)
    shell: bool = False  # called with `shell=True`

    @property
    def method(self) -> str:
        return self.parts[-1] if self.parts else ""


@dataclass
class TypeDecl:
    """A class, interface, enum, record or struct in a typed language (Java, C#, Rust)."""

    id: str  # qualified name, e.g. com.acme.Invoice or com.acme.Invoice.Line
    name: str
    outer: str = ""  # id of the enclosing type, if nested
    package: str = ""  # package / namespace the type is declared in
    bases: list[str] = field(default_factory=list)  # as written; resolved in the file's scope
    fields: dict[str, str] = field(default_factory=dict)  # field name -> type as written
    methods: dict[str, str] = field(default_factory=dict)  # method name -> symbol id
    ctor: str = ""  # constructor symbol id, if declared


@dataclass
class ModuleInfo:
    """Everything the parser extracts from one file."""

    module: str
    path: str
    is_package: bool
    symbols: dict[str, Symbol] = field(default_factory=dict)
    imports: dict[str, ImportBinding] = field(default_factory=dict)
    star_imports: list[str] = field(default_factory=list)
    static_imports: list[str] = field(default_factory=list)  # types of `import static T.*`
    imported_modules: set[str] = field(default_factory=set)
    class_bases: dict[str, list[str]] = field(default_factory=dict)
    top_level: dict[str, str] = field(default_factory=dict)
    local_names: dict[str, set[str]] = field(default_factory=dict)
    local_defs: dict[str, set[str]] = field(default_factory=dict)
    first_params: dict[str, str] = field(default_factory=dict)
    calls: list[CallSite] = field(default_factory=list)
    env_reads: list[CallSite] = field(default_factory=list)  # `os.environ[...]` subscripts
    line_owner: list[str] = field(default_factory=list)
    package: str = ""  # typed languages: package / namespace of the file
    types: dict[str, TypeDecl] = field(default_factory=dict)  # typed languages, by id

    @property
    def module_level_id(self) -> str:
        return f"{self.module}.{MODULE_LEVEL_NAME}"

    def owner_of(self, line: int) -> str:
        """Symbol id that owns a 1-based line; "" for blank lines and comments between defs."""
        if 1 <= line < len(self.line_owner):
            return self.line_owner[line]
        return ""


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    kind: EdgeKind


@dataclass(frozen=True)
class ExternalUse:
    """A call that leaves the program: network, process, shell, file, database, env."""

    caller: str
    category: str
    detail: str
    line: int
    text: str


@dataclass(frozen=True)
class Unresolved:
    call: CallSite
    path: str
    reason: str


@dataclass
class Graph:
    """Resolved symbols and call edges of one snapshot of the repository."""

    modules: dict[str, ModuleInfo] = field(default_factory=dict)
    symbols: dict[str, Symbol] = field(default_factory=dict)
    edges: dict[Edge, int] = field(default_factory=dict)
    edge_args: dict[Edge, list[tuple[int, str]]] = field(default_factory=dict)
    unresolved: list[Unresolved] = field(default_factory=list)
    module_imports: set[tuple[str, str]] = field(default_factory=set)
    skipped: list[str] = field(default_factory=list)
    external: list[ExternalUse] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # e.g. a missing language extra


@dataclass(frozen=True)
class UnresolvedStats:
    outgoing: int = 0
    potential_callers: int = 0
    examples: tuple[Unresolved, ...] = ()

    @property
    def total(self) -> int:
        return self.outgoing + self.potential_callers

    def describe(self) -> str:
        if self.total == 0:
            return "0 calls unresolved"
        noun = "call" if self.total == 1 else "calls"
        return (
            f"{self.total} {noun} unresolved "
            f"({self.outgoing} outgoing, {self.potential_callers} potential callers)"
        )


@dataclass(frozen=True)
class ViewNode:
    id: str
    label: str
    group: str
    status: ChangeStatus = ChangeStatus.UNCHANGED
    collapsed: int = 0
    title: str = ""
    role: str = ""  # diff only: "changed", "caller" or "callee"
    # (category, details) pairs in legend order, e.g. (("process", ("git",)),)
    external: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @property
    def categories(self) -> tuple[str, ...]:
        return tuple(category for category, _ in self.external)


@dataclass(frozen=True)
class ViewEdge:
    source: str
    target: str
    kind: EdgeKind
    label: tuple[str, ...] = ()


@dataclass(frozen=True)
class OverflowRow:
    label: str
    group: str
    status: ChangeStatus
    role: str
    id: str = ""  # symbol id (diff view)


@dataclass(frozen=True)
class ExternalRow:
    """One external interaction listed under the diagram."""

    category: str
    node: str
    detail: str
    call: str
    where: str


@dataclass
class View:
    """What a renderer draws: already selected, capped and collapsed."""

    kind: str  # "diff" or "map"
    title: str
    nodes: list[ViewNode] = field(default_factory=list)
    edges: list[ViewEdge] = field(default_factory=list)
    overflow: list[OverflowRow] = field(default_factory=list)
    unresolved: UnresolvedStats = field(default_factory=UnresolvedStats)
    unresolved_label: str = ""
    skipped: list[str] = field(default_factory=list)
    empty_message: str = ""
    external: list[ExternalRow] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # our own words, never repository text
    left_out: list[str] = field(default_factory=list)  # changed files the settings exclude

    def footer_lines(self, quote: Callable[[str], str] = clean_name) -> list[str]:
        """Counts and warnings. `quote` makes repository text safe for the output format."""
        lines = [self.unresolved_label or self.unresolved.describe()]
        if self.skipped:
            count = len(self.skipped)
            noun = "file" if count == 1 else "files"
            lines.append(
                f"{count} {noun} skipped (could not read or parse): {_some(self.skipped, quote)}"
            )
        if self.left_out:
            count = len(self.left_out)
            noun = "file" if count == 1 else "files"
            lines.append(
                f"{count} changed {noun} left out by the settings: {_some(self.left_out, quote)}"
            )
        mixed = sorted(name for name in self._names() if mixes_alphabets(name))
        if mixed:
            noun = "name mixes" if len(mixed) == 1 else "names mix"
            lines.append(
                f"{len(mixed)} {noun} look-alike letters from different alphabets: "
                f"{_some(mixed, quote)}"
            )
        if self.overflow:
            lines.append(f"{len(self.overflow)} nodes collapsed past the node cap")
        if self.external:
            counts: dict[str, int] = {}
            for row in self.external:
                counts[row.category] = counts.get(row.category, 0) + 1
            parts = ", ".join(f"{count} {category}" for category, count in counts.items())
            noun = "interaction" if len(self.external) == 1 else "interactions"
            lines.append(f"{len(self.external)} external {noun}: {parts}")
        return lines + self.notes

    def _names(self) -> set[str]:
        drawn = {node.id for node in self.nodes if not node.collapsed}
        return drawn | {row.id or row.label for row in self.overflow}


def _some(names: list[str], quote: Callable[[str], str]) -> str:
    more = f", and {len(names) - 5} more" if len(names) > 5 else ""
    return ", ".join(quote(name) for name in names[:5]) + more
