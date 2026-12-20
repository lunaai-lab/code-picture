"""Classify calls that leave the program: network, processes, shells, files, databases, env.

Detection works on the fully qualified name a call resolves to through the file's imports
(`import subprocess as sp; sp.run(...)` is `subprocess.run`), so a repo module that happens
to be called `requests` is never mistaken for the library. Method calls on objects whose
type is unknown (`session.get(url)`) are not detected, except a few Python `pathlib`-style
file methods (`.read_text()`, `.write_bytes()`, ...) that have no other common meaning.

Java, C# and Rust use the same categories with their own tables (`JAVA`, `CSHARP`, `RUST`).
Their resolvers name a constructor call `<Type>.new` (Rust: `Type::new`, its usual spelling),
so a table can say "constructing X is external" while X's other methods are not.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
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
_PREFIXES.update(
    dict.fromkeys(
        (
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
        ),
        "",
    )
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


class Rules:
    """A table of qualified-name prefixes -> category; the longest match wins.

    A category of "" marks a name as explicitly not external (e.g. a builder's methods
    under a constructor that is), so includes and exclusions live in one table.
    """

    def __init__(self, table: Mapping[str, str], sep: str = ".") -> None:
        self.table = dict(table)
        self.sep = sep
        self._stems = {
            sep.join(key.split(sep)[:cut]) for key in table for cut in range(1, key.count(sep) + 1)
        }

    def lookup(self, qualified: str) -> str | None:
        """Category of the longest matching prefix, "" if excluded, None if nothing matches."""
        parts = qualified.split(self.sep)
        for cut in range(len(parts), 0, -1):
            found = self.table.get(self.sep.join(parts[:cut]))
            if found is not None:
                return found
        return None

    def knows(self, name: str) -> bool:
        """True if `name` is in the table or a prefix of an entry (`java.net.Socket`)."""
        return self.lookup(name) is not None or name in self._stems

    def category(self, qualified: str) -> str:
        parts = qualified.split(self.sep)
        name = parts[-2] if parts[-1] == "new" and len(parts) > 1 else parts[-1]
        if name.endswith(_EXCEPTION_SUFFIXES):
            return ""  # requests.HTTPError(...) builds an exception, it does not connect
        if self is PYTHON and qualified.startswith(_PROCESS_STARTS):
            return PROCESS
        return self.lookup(qualified) or ""


PYTHON = Rules(_PREFIXES)


def _table(**groups: tuple[str, ...]) -> dict[str, str]:
    """`network=(...), file=(...), none=(...)` -> one prefix table ("none" = not external)."""
    table: dict[str, str] = {}
    for category, names in groups.items():
        table.update(dict.fromkeys(names, "" if category == "none" else category))
    return table


JAVA = Rules(
    _table(
        network=(
            "java.net.http.HttpClient",
            "java.net.Socket.new",
            "java.net.ServerSocket.new",
            "java.net.DatagramSocket.new",
            "java.net.URL.openConnection",
            "java.net.URL.openStream",
            "java.net.HttpURLConnection",
            "java.net.URLConnection",
            "java.nio.channels.SocketChannel",
            "java.nio.channels.ServerSocketChannel",
            "okhttp3.OkHttpClient",
            "okhttp3.Call",
            "org.apache.http",
            "org.apache.hc",
            "org.springframework.web.client.RestTemplate",
            "org.springframework.web.reactive.function.client.WebClient",
            "io.grpc",
            "software.amazon.awssdk",
            "com.amazonaws",
        ),
        process=("java.lang.ProcessBuilder.new", "java.lang.Runtime.exec"),
        file=(
            "java.nio.file.Files",
            "java.io.FileInputStream.new",
            "java.io.FileOutputStream.new",
            "java.io.FileReader.new",
            "java.io.FileWriter.new",
            "java.io.PrintWriter.new",
            "java.io.RandomAccessFile.new",
            *(
                f"java.io.File.{name}"
                for name in (
                    "delete",
                    "mkdir",
                    "mkdirs",
                    "createNewFile",
                    "createTempFile",
                    "renameTo",
                    "list",
                    "listFiles",
                    "exists",
                    "length",
                )
            ),
        ),
        database=(
            "java.sql.DriverManager",
            "java.sql.Connection",
            "java.sql.Statement",
            "java.sql.PreparedStatement",
            "java.sql.CallableStatement",
            "javax.sql.DataSource",
            "org.springframework.jdbc",
            "redis.clients.jedis",
            "com.mongodb",
        ),
        env=("java.lang.System.getenv",),
        none=(
            "java.net.http.HttpRequest",
            "java.net.http.HttpResponse",
            "java.net.URI",
            "java.net.URL.new",
            "okhttp3.Request",
            "okhttp3.RequestBody",
            "okhttp3.MediaType",
            "java.lang.ProcessBuilder",
            "java.nio.file.Paths",
            "java.nio.file.Path",
            "java.io.File.new",
        ),
    )
)

CSHARP = Rules(
    _table(
        network=(
            "System.Net.Http.HttpClient",
            "System.Net.WebClient",
            "System.Net.WebRequest",
            "System.Net.HttpWebRequest",
            "System.Net.Sockets",
            "System.Net.Dns",
            "Grpc",
            "Amazon",
        ),
        process=(
            "System.Diagnostics.Process.Start",
            "System.Diagnostics.ProcessStartInfo.new",
        ),
        file=(
            "System.IO.File",
            "System.IO.Directory",
            "System.IO.FileStream.new",
            "System.IO.StreamReader.new",
            "System.IO.StreamWriter.new",
            *(
                f"System.IO.{owner}.{name}"
                for owner in ("FileInfo", "DirectoryInfo")
                for name in (
                    "Create",
                    "CreateText",
                    "Delete",
                    "MoveTo",
                    "CopyTo",
                    "Open",
                    "OpenRead",
                    "OpenWrite",
                    "OpenText",
                    "AppendText",
                    "GetFiles",
                    "GetDirectories",
                    "EnumerateFiles",
                )
            ),
        ),
        database=(
            "System.Data.SqlClient",
            "Microsoft.Data.SqlClient",
            "Microsoft.Data.Sqlite",
            "System.Data.SQLite",
            "System.Data.Common.DbConnection",
            "System.Data.Common.DbCommand",
            "Npgsql",
            "MySql.Data",
            "MySqlConnector",
            "Dapper",
            "StackExchange.Redis",
            "MongoDB.Driver",
        ),
        env=(
            "System.Environment.GetEnvironmentVariable",
            "System.Environment.GetEnvironmentVariables",
            "System.Environment.SetEnvironmentVariable",
            "System.Environment.ExpandEnvironmentVariables",
        ),
        none=(
            "System.Net.Http.HttpRequestMessage",
            "System.Net.Http.HttpResponseMessage",
            "System.IO.Path",
        ),
    )
)

RUST = Rules(
    _table(
        network=(
            "reqwest",
            "hyper",
            "ureq",
            "surf",
            "tonic",
            "std::net::TcpStream",
            "std::net::TcpListener",
            "std::net::UdpSocket",
            "tokio::net",
        ),
        process=("std::process::Command::new", "tokio::process::Command::new"),
        file=("std::fs", "tokio::fs", "tempfile"),
        database=(
            "sqlx",
            "diesel",
            "rusqlite",
            "postgres",
            "tokio_postgres",
            "mysql",
            "redis",
            "mongodb",
            "sea_orm",
        ),
        env=(
            "std::env::var",
            "std::env::var_os",
            "std::env::vars",
            "std::env::vars_os",
            "std::env::set_var",
            "std::env::remove_var",
            "dotenvy",
            "dotenv",
        ),
        none=("std::process::Command", "std::process::exit", "std::env::args"),
    ),
    sep="::",
)

_STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')


def first_string(source: str) -> str:
    """Contents of the first `"..."` literal in a piece of source (also `@"..."`, `r"..."`)."""
    match = _STRING.search(source)
    if match is None:
        return ""
    return match.group(1).replace('\\"', '"').replace("\\\\", "\\")


def program_name(literal: str) -> str:
    """`git` for `"git status"`, `/usr/bin/git`, `git.exe` or `["git", "status"]`'s first item."""
    words = literal.split()
    if not words:
        return ""
    name = words[0].replace("\\", "/").rsplit("/", 1)[-1]
    lower = name.lower()
    return name[:-4] if lower.endswith(".exe") else name


def classify(qualified: str, call: CallSite, rules: Rules = PYTHON) -> tuple[str, str] | None:
    """(category, detail) for a call, or None if it stays inside the program.

    `qualified` is the call's fully qualified external name, or "" when it is unknown.
    """
    if not qualified:
        if (
            rules is PYTHON
            and call.receiver in (ReceiverKind.CHAIN, ReceiverKind.DOTTED)
            and call.method in _PATH_METHODS
        ):
            return FILE, f".{call.method}()"
        return None
    category = rules.category(qualified)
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
    if rules.sep == "." and qualified.endswith(".new"):
        return category, f"new {qualified.removesuffix('.new')}"
    return category, qualified
