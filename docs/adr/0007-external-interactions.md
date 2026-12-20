# ADR 0007: highlight external interactions

- **Status:** Accepted
- **Date:** 2026-12-20
- **Deciders:** Emre
- **Amends:** [ADR 0004](0004-edge-labels.md) (adds a second kind of labelled edge) and the
  HTML legend from [ADR 0002](0002-v0.1-implementation-decisions.md)

## Context

When reviewing a change, the riskiest lines are often the ones that leave the program:
an HTTP call, running `git` or a shell script, writing a file, opening a database, reading
a secret from the environment. The diagram showed calls between repo functions only, so
these were invisible unless the reviewer opened the code. Emre asked for every external
interaction to be highlighted, with one consistent colour and icon per kind.

## Decision 1: six categories, detected from resolved import names

| Category | Icon | Colour (stroke) | Examples |
|----------|------|-----------------|----------|
| `network` | 🌐 | blue `#0958d9` | `requests`, `httpx`, `aiohttp`, `urllib.request`, `socket`, `grpc`, `boto3` |
| `process` (External tool) | ⚙️ | purple `#531dab` | `subprocess.*`, `os.exec*`, `os.spawn*`, `pexpect`, `webbrowser` |
| `shell` (Shell / script) | 💻 | magenta `#c41d7f` | `shell=True`, `os.system`, `os.popen`, `bash -c`, `.sh`/`.ps1`/`.bat` |
| `file` (File I/O) | 📄 | teal `#08979c` | `open`, `shutil`, `tempfile`, `os.remove`, `Path.read_text()` |
| `database` | 🗄️ | brown `#ad4e00` | `sqlite3`, `psycopg`, `pymysql`, `sqlalchemy.create_engine`, `redis` |
| `env` (Environment) | 🔑 | slate `#44546a` | `os.environ[...]`, `os.getenv`, `dotenv` |

- Hues avoid the green, yellow, red and grey that mean added, changed, deleted and
  collapsed.
- A call counts when its name, resolved through the file's imports (aliases and
  `from x import y` included), starts with a listed module or function. Builtins (`open`)
  count only when not shadowed by a local name, parameter or repo definition. A repo
  module with a library's name (a local `requests.py`) never counts.
- `process` becomes `shell` when the call passes `shell=True`, or its program (first string
  argument, or first item of a list) is a shell (`sh`, `bash`, `zsh`, `cmd`, `powershell`,
  `pwsh`, ...) or a script (`.sh`, `.ps1`, `.bat`, `.cmd`, ...).
- The detail shown is the program for `process`/`shell` (`git`, from `/usr/bin/git` or
  `git.exe`), the variable for `env` (`$API_TOKEN`), else the qualified name
  (`requests.get`).
- Excluded: exception constructors (`requests.HTTPError(...)`) and pure helpers such as
  `shutil.which`, `tempfile.gettempdir`, `subprocess.list2cmdline`.
- Without type inference, a method call on an object of unknown type (`session.get(url)`)
  is not detected. The exception is a small set of `pathlib` file methods with no other
  common meaning (`read_text`, `write_text`, `read_bytes`, `write_bytes`, `touch`,
  `unlink`, `rmdir`), counted when the call does not resolve to a repo method.

## Decision 2: icons on the function plus one coloured node per category

Options: icons on function labels plus coloured category nodes; icons only; category nodes
only. **Decision: both** (Emre). Change status already owns the node fill colour, so
category colour needs its own nodes and edges; the icons keep the information on the
function itself.

- Function (diff) or module (map) labels get the icons in legend order: `⚙️ 💻 build()`.
  Collapsed boxes carry the icons of what they hide.
- Each category in use gets one hexagon (`{{"🌐 Network"}}`) in an "External interactions"
  subgraph, filled with a light tint of its colour.
- One thick arrow (`==>`) per node and category, coloured with `linkStyle`, labelled with
  up to three details (`+N more`). Labels follow `--no-edge-labels`.
- The category nodes are not counted against `max_nodes` (at most six).
- HTML: one legend entry per category present, and an **External interactions** table
  (kind, function, detail, call, `file:line`). Mermaid comments and the CLI summary count
  them per category.
- On by default; `--no-external` and `external = false` turn it off.

## Decision 3: Python, Java, C# and Rust

Detection is part of the language interface (`CallResolver.external_use`). Python shipped
first; Java, C# and Rust followed (amended 2026-12-20) with their own prefix tables in
`external.py` (`JAVA`, `CSHARP`, `RUST`) and the same categories, icons and colours.

- A table maps qualified-name prefixes to a category; the longest match wins, and an entry
  with no category marks a name as explicitly not external (builder methods, `Path`,
  `HttpRequest`), so includes and exclusions live in one table.
- Constructors are named `<Type>.new` (Rust: `Type::new`, its usual spelling), so a table
  can say "constructing `ProcessBuilder` runs a program" while its other methods do not.
  The detail shown is `new java.io.FileWriter`.
- Names come from what is written: imports, wildcard imports, static imports
  (`import static`, `using static`), Java's implicit `java.lang`, C#'s SDK implicit usings
  that hold I/O types (`System`, `System.IO`, `System.Net.Http`), Rust `use` trees, and the
  declared types of fields, parameters and locals (plus `var x = new T()` /
  `let x = T::new()`). No other inference. A call that resolves into the repo, or a repo
  type or module with a library's name, never counts.
- The program for `process`/`shell` and the variable for `env` come from the first string
  literal in the arguments (C#: in the whole `new` expression, so
  `new ProcessStartInfo { FileName = "git" }` shows `git`).
- `Runtime.getRuntime().exec(..)` is the one chained call recognised.

| Category | Java | C# | Rust |
|----------|------|----|------|
| `network` | `java.net.http.HttpClient`, `Socket.new`, OkHttp, Apache HttpClient, Spring `RestTemplate`/`WebClient`, `io.grpc`, AWS SDK | `HttpClient`, `WebClient`, `WebRequest`, `System.Net.Sockets`, `Grpc`, `Amazon` | `reqwest`, `hyper`, `ureq`, `surf`, `tonic`, `std::net`, `tokio::net`, `aws_sdk_*` |
| `process` / `shell` | `ProcessBuilder.new`, `Runtime.exec` | `Process.Start`, `ProcessStartInfo.new` | `std::process::Command::new`, `tokio::process::Command::new` |
| `file` | `java.nio.file.Files`, `File*Stream.new`, `FileReader`/`FileWriter.new`, `File.delete`/`mkdirs`/... | `System.IO.File`, `Directory`, `FileStream`/`StreamReader`/`StreamWriter.new`, `FileInfo.Delete`/... | `std::fs`, `tokio::fs`, `tempfile` |
| `database` | `java.sql` (`DriverManager`, `Connection`, `Statement`), Spring JDBC, Jedis, `com.mongodb` | SqlClient, Sqlite, `DbConnection`, Npgsql, MySQL, Dapper, StackExchange.Redis, MongoDB | `sqlx`, `diesel`, `rusqlite`, `postgres`, `mysql`, `redis`, `mongodb`, `sea_orm` |
| `env` | `System.getenv` | `Environment.Get/SetEnvironmentVariable(s)` | `std::env::var`/`var_os`/`vars`/`set_var`/`remove_var`, `dotenv(y)` |

## Consequences

- Reviewers see at a glance which changed code talks to the outside world, and to what.
- Detection is name-based and can miss calls through wrappers or objects of unknown type;
  the wrapper function in the repo is flagged instead, which is usually what matters.
- A per-repo table of extra modules (for example an internal HTTP client) is a possible
  follow-up config key.
