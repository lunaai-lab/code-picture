"""Method names that are never matched by name alone.

`items.append(x)` must not become a "likely" edge to the repo's own `append`, so names that
builtin types or common stdlib classes also define are excluded from name matching.
"""

from __future__ import annotations

import builtins
from collections.abc import Iterable

_BUILTIN_TYPES: tuple[type, ...] = (
    object,
    dict,
    list,
    set,
    frozenset,
    str,
    bytes,
    bytearray,
    tuple,
    int,
    float,
    complex,
    memoryview,
)

# Common stdlib and protocol methods: files, sockets, DB-API, re, logging, threads, queues,
# json/pickle-style codecs, pathlib, datetime, and async primitives.
CURATED = frozenset(
    {
        "read",
        "readline",
        "readlines",
        "write",
        "writelines",
        "close",
        "flush",
        "seek",
        "tell",
        "truncate",
        "open",
        "send",
        "sendall",
        "recv",
        "connect",
        "bind",
        "listen",
        "accept",
        "execute",
        "executemany",
        "fetchone",
        "fetchall",
        "fetchmany",
        "cursor",
        "commit",
        "rollback",
        "match",
        "fullmatch",
        "search",
        "sub",
        "subn",
        "group",
        "groups",
        "groupdict",
        "finditer",
        "findall",
        "debug",
        "info",
        "warning",
        "warn",
        "error",
        "exception",
        "critical",
        "log",
        "parse",
        "dump",
        "dumps",
        "load",
        "loads",
        "run",
        "start",
        "stop",
        "join",
        "put",
        "put_nowait",
        "get_nowait",
        "wait",
        "set",
        "is_set",
        "acquire",
        "release",
        "notify",
        "notify_all",
        "submit",
        "result",
        "cancel",
        "done",
        "shutdown",
        "exists",
        "is_file",
        "is_dir",
        "mkdir",
        "unlink",
        "rename",
        "resolve",
        "read_text",
        "write_text",
        "read_bytes",
        "write_bytes",
        "iterdir",
        "glob",
        "rglob",
        "now",
        "today",
        "isoformat",
        "strftime",
        "strptime",
        "total_seconds",
        "timestamp",
        "gather",
        "sleep",
        "create_task",
        "run_until_complete",
        "encode",
        "decode",
        "hexdigest",
        "digest",
        "most_common",
        "elements",
        "appendleft",
        "popleft",
        "extendleft",
        "rotate",
        "assert_called_once_with",
        "assert_called_with",
        "assert_called_once",
        "assert_not_called",
    }
)


def _builtin_method_names() -> frozenset[str]:
    names: set[str] = set()
    for kind in _BUILTIN_TYPES:
        names.update(dir(kind))
    return frozenset(names)


BUILTIN_METHODS = _builtin_method_names()
BUILTIN_NAMES = frozenset(dir(builtins))


def build_denylist(extra: Iterable[str] = ()) -> frozenset[str]:
    return BUILTIN_METHODS | CURATED | frozenset(extra)
