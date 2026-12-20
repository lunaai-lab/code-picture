"""Classify calls that leave the program: network, processes, shells, files, databases, env.

Detection works on the fully qualified name a call resolves to through the file's imports
(`import subprocess as sp; sp.run(...)` is `subprocess.run`), so a repo module that happens
to be called `requests` is never mistaken for the library. Method calls on objects whose
type is unknown (`session.get(url)`) are not detected, except a few `pathlib`-style file
methods (`.read_text()`, `.write_bytes()`, ...) that have no other common meaning.
"""

from __future__ import annotations

from dataclasses import dataclass

from codepicture.models import CallSite, ReceiverKind

NETWORK = "network"
PROCESS = "process"
SHELL = "shell"
FILE = "file"
DATABASE = "database"
ENV = "env"


@dataclass(frozen=True)
class CategoryStyle:
    icon: str
    title: str
    description: str
    fill: str
    stroke: str
    text: str

    @property
    def class_def(self) -> str:
        return f"fill:{self.fill},stroke:{self.stroke},color:{self.text},stroke-width:2px"


# Legend order. Hues avoid the green/yellow/red/grey used for change status.
CATEGORIES: dict[str, CategoryStyle] = {
    NETWORK: CategoryStyle(
        "\U0001f310", "Network", "HTTP, sockets, cloud SDKs", "#e6f4ff", "#0958d9", "#002c8c"
    ),
    PROCESS: CategoryStyle(
        "\u2699\ufe0f",
        "External tool",
        "runs another program (subprocess, os.exec*)",
        "#f9f0ff",
        "#531dab",
        "#22075e",
    ),
    SHELL: CategoryStyle(
        "\U0001f4bb",
        "Shell / script",
        "shell=True, os.system, bash -c, .sh/.ps1 scripts",
        "#fff0f6",
        "#c41d7f",
        "#520339",
    ),
    FILE: CategoryStyle(
        "\U0001f4c4",
        "File I/O",
        "open(), shutil, tempfile, Path.read_text()",
        "#e6fffb",
        "#08979c",
        "#00474f",
    ),
    DATABASE: CategoryStyle(
        "\U0001f5c4\ufe0f",
        "Database",
        "sqlite3, SQL drivers, Redis, MongoDB",
        "#fff2e8",
        "#ad4e00",
        "#612500",
    ),
    ENV: CategoryStyle(
        "\U0001f511",
        "Environment",
        "os.environ, os.getenv, dotenv",
        "#eef1f5",
        "#44546a",
        "#1c2530",
    ),
}

ORDER = {name: index for index, name in enumerate(CATEGORIES)}

# Dotted prefixes (module, or module.function); the longest match wins.
_PREFIXES: dict[str, str] = {
    **dict.fromkeys(
        (
            "socket",
            "socketserver",
            "http.client",
            "http.server",
            "urllib.request",
            "urllib3",
            "requests",
            "httpx",
            "aiohttp",
            "ftplib",
            "smtplib",
            "imaplib",
            "poplib",
            "telnetlib",
            "xmlrpc.client",
            "xmlrpc.server",
            "websocket",
            "websockets",
            "grpc",
            "boto3",
            "botocore",
            "paramiko",
            "asyncio.open_connection",
            "asyncio.open_unix_connection",
            "asyncio.start_server",
            "asyncio.start_unix_server",
        ),
        NETWORK,
    ),
    **dict.fromkeys(
        (
            "subprocess",
            "asyncio.create_subprocess_exec",
            "os.posix_spawn",
            "os.posix_spawnp",
            "os.startfile",
            "pty.spawn",
            "pexpect",
            "webbrowser",
        ),
        PROCESS,
    ),
    **dict.fromkeys(("os.system", "os.popen", "asyncio.create_subprocess_shell"), SHELL),
    **dict.fromkeys(
        (
            "open",
            "io.open",
            "os.open",
            "os.remove",
            "os.unlink",
            "os.rename",
            "os.renames",
            "os.replace",
            "os.mkdir",
            "os.makedirs",
            "os.rmdir",
            "os.removedirs",
            "os.listdir",
            "os.scandir",
            "os.walk",
            "os.chmod",
            "os.chown",
            "os.symlink",
            "os.link",
            "os.truncate",
            "shutil",
            "tempfile",
            "glob",
            "fileinput",
            "zipfile",
            "tarfile",
            "aiofiles",
        ),
        FILE,
    ),
    **dict.fromkeys(
        (
            "sqlite3",
            "dbm",
            "shelve",
            "psycopg",
            "psycopg2",
            "asyncpg",
            "pymysql",
            "MySQLdb",
            "mysql.connector",
            "pyodbc",
            "oracledb",
            "cx_Oracle",
            "duckdb",
            "sqlalchemy.create_engine",
            "sqlalchemy.ext.asyncio.create_async_engine",
            "pymongo",
            "motor",
            "redis",
            "cassandra",
            "elasticsearch",
        ),
        DATABASE,
    ),
    **dict.fromkeys(
        ("os.environ", "os.getenv", "os.getenvb", "os.putenv", "os.unsetenv", "dotenv"), ENV
    ),
}
# Not I/O even though their module is: lookups and pure helpers.
_NOT_EXTERNAL = frozenset(
    {
        "shutil.which",
        "shutil.get_terminal_size",
        "tempfile.gettempdir",
        "tempfile.gettempprefix",
        "glob.escape",
        "subprocess.list2cmdline",
        "socket.gethostname",
        "socket.htons",
        "socket.ntohs",
        "socket.htonl",
        "socket.ntohl",
    }
)
_PROCESS_STARTS = ("os.exec", "os.spawn")
_PATH_METHODS = frozenset(
    {"read_text", "write_text", "read_bytes", "write_bytes", "touch", "unlink", "rmdir"}
)
_SHELLS = frozenset(
    {"sh", "bash", "zsh", "dash", "ksh", "fish", "cmd", "powershell", "pwsh", "osascript"}
)
_SCRIPT_SUFFIXES = (".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd")
_EXCEPTION_SUFFIXES = ("Error", "Exception", "Warning")


def _category(qualified: str) -> str:
    if qualified in _NOT_EXTERNAL:
        return ""
    if qualified.rsplit(".", 1)[-1].endswith(_EXCEPTION_SUFFIXES):
        return ""  # requests.HTTPError(...) builds an exception, it does not connect
    if qualified.startswith(_PROCESS_STARTS):
        return PROCESS
    parts = qualified.split(".")
    for cut in range(len(parts), 0, -1):
        found = _PREFIXES.get(".".join(parts[:cut]))
        if found:
            return found
    return ""


def program_name(literal: str) -> str:
    """`git` for `"git status"`, `/usr/bin/git`, `git.exe` or `["git", "status"]`'s first item."""
    words = literal.split()
    if not words:
        return ""
    name = words[0].replace("\\", "/").rsplit("/", 1)[-1]
    lower = name.lower()
    return name[:-4] if lower.endswith(".exe") else name


def classify(qualified: str, call: CallSite) -> tuple[str, str] | None:
    """(category, detail) for a call, or None if it stays inside the program.

    `qualified` is the call's fully qualified external name, or "" when it is unknown.
    """
    if not qualified:
        if call.receiver in (ReceiverKind.CHAIN, ReceiverKind.DOTTED) and (
            call.method in _PATH_METHODS
        ):
            return FILE, f".{call.method}()"
        return None
    category = _category(qualified)
    if not category:
        return None
    if category in (PROCESS, SHELL):
        program = program_name(call.literal)
        if category == PROCESS and (
            call.shell or program.lower() in _SHELLS or program.lower().endswith(_SCRIPT_SUFFIXES)
        ):
            category = SHELL
        return category, program or qualified
    if category == ENV and call.literal:
        return ENV, f"${call.literal}"
    return category, qualified
