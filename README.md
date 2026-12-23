# CodePicture

[![CI](https://github.com/lunacloud-ai-dev/code-picture/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/lunacloud-ai-dev/code-picture/actions/workflows/ci.yml?query=branch%3Amain)
[![Latest release](https://img.shields.io/endpoint?url=https%3A%2F%2Flunacloud-ai-dev.github.io%2Fcode-picture%2Fbadges%2Frelease.json)](https://github.com/lunacloud-ai-dev/code-picture/releases/latest)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](pyproject.toml)

[Project website](https://lunacloud-ai-dev.github.io/code-picture/) ·
[Latest release](https://github.com/lunacloud-ai-dev/code-picture/releases/latest) ·
[What's new](https://lunacloud-ai-dev.github.io/code-picture/#whats-new)

> **A picture is worth a thousand lines of code.**

Give reviewers a picture of a change before they read the diff.

![CodePicture HTML output for one commit of this repository: changed functions in yellow, their callers and callees grouped by module, call arguments and signatures on the edges](docs/screenshots/diff-overlay.png)

<details>
<summary>Same page in dark mode, edge labels off, searching for <code>default_base</code></summary>

![The same diagram in dark mode with edge labels off and three nodes matching default_base highlighted](docs/screenshots/diff-dark-search.png)

</details>

Real output of `codepicture diff . --base f42fa9c^1 --head f42fa9c --format html` (v0.2.1) on
commit `f42fa9c` of this repository.

CodePicture turns a pull request into a diagram that shows which functions it adds,
changes, or deletes, who calls them, and what they call. The goal is to answer
"what does this change touch?" in seconds instead of minutes of scrolling.

> **Status:** milestones 1 to 6 are released: the `codepicture` CLI (`diff`, `map`,
> working-tree view, Mermaid and zoomable HTML, edge labels, `help`), the installer for macOS,
> Linux and Windows, automatic releases, the `/code-picture` command for Claude Code, GitHub
> Copilot, Gemini CLI and Google Antigravity, the GitHub Action, Java (milestone 4), C#
> (milestone 5) and Rust (milestone 6). Rendered files are planned.
> Every validated merge to `main` ships a release; milestones below are named by feature,
> not by version number. Key decisions are recorded in
> [docs/adr/0001-v0-scope-and-architecture.md](docs/adr/0001-v0-scope-and-architecture.md),
> [docs/adr/0002-v0.1-implementation-decisions.md](docs/adr/0002-v0.1-implementation-decisions.md),
> [docs/adr/0003-local-worktree-and-claude-code-command.md](docs/adr/0003-local-worktree-and-claude-code-command.md),
> [docs/adr/0004-edge-labels.md](docs/adr/0004-edge-labels.md),
> [docs/adr/0006-code-picture-for-claude-and-copilot.md](docs/adr/0006-code-picture-for-claude-and-copilot.md),
> [docs/adr/0007-external-interactions.md](docs/adr/0007-external-interactions.md) and
> [docs/adr/0008-code-picture-for-gemini-and-antigravity.md](docs/adr/0008-code-picture-for-gemini-and-antigravity.md).

## Quick start

Download `codepicture-X.Y.Z.zip` (or `.tar.gz`) from the
[latest release](https://github.com/lunacloud-ai-dev/code-picture/releases/latest), unpack it, and
in the `codepicture-X.Y.Z/` folder run:

```bash
python3 -I install.py                              # py -3 -I install.py on Windows
codepicture diff . --head WORKTREE --open          # your uncommitted work, in the browser
codepicture diff . --base main --head HEAD         # Mermaid on stdout
codepicture diff . --out build/picture             # diff.mmd + diff.html (config formats)
codepicture map . --format html --out build/map    # module map
codepicture install-skill                          # adds /code-picture to Claude, Copilot, Gemini, Antigravity
codepicture install-action                         # adds the pull request GitHub Action to this repo
codepicture help                                   # version, commands and their usage
```

`install.py` puts a `codepicture` launcher on your PATH (macOS, Linux, Windows) and also
takes `--upgrade` (downloads the latest release) and `--uninstall`. For Java, C# or Rust add
`--extras java,csharp,rust` (or `all`): the tree-sitter parsers come from PyPI, pinned and
hash-checked, and `--upgrade` keeps them. At the end it asks whether to add the
[GitHub Action](#github-action) to one of your repositories; the default is no, and
`--github-action DIR` or `--no-github-action` answers in advance. The archive also holds the
wheel, so `pip install codepicture-X.Y.Z-py3-none-any.whl` into an environment of your own
works too. The `README.md` in the archive covers install, use, upgrade, uninstall and known
issues. Details: [docs/install.md](docs/install.md).

Without `--out`, one format goes to stdout (Mermaid unless `--format` says otherwise).
Several formats, or `--open`, without `--out` go to a new temp folder, and the Mermaid also
goes to stdout. Whenever files are written, stderr lists them with an impact summary: what
changed, added or was deleted, the affected callers, what the changes call, and unchanged
callers of deleted code. Exit codes: `0` ok, `1` git error,
`2` usage or config error.

## Known issues and limitations

Copied into every release archive's `README.md` and shown on the
[project site](https://lunacloud-ai-dev.github.io/code-picture/#known-issues) for the latest
release. Report bugs in [GitHub issues](https://github.com/lunacloud-ai-dev/code-picture/issues).

<!-- known-issues:start -->
- **Python, Java, C# and Rust only.** SVG, PNG and PDF output are not released yet.
- **Java, C# and Rust need the language extras** (tree-sitter). Without them those files are
  skipped with a footer hint. `install.py --extras java,csharp,rust` (or `all`) adds them as
  pinned, hash-checked wheels downloaded from PyPI, so it needs network access to PyPI (or
  your pip index) and a platform with prebuilt tree-sitter wheels.
- **C# files with preprocessor branches** (`#if`) that don't parse as one tree are skipped.
- **Rust macros and `#[path]` are not followed.** Items a macro generates, and calls inside
  macro arguments such as `vec![...]` or `println!(...)`, are not drawn; calls into them count
  as unresolved. Iterator chains (`a.iter().map(..)`) usually count as unresolved.
- **Java, C# and Rust resolution is syntax-only.** Calls resolve through imports, base classes and declared
  types; calls on generic, inferred or chained receivers (`a.b().c()`) become dashed "likely"
  edges or count as unresolved. Overloads share one node, and overriding methods in
  subclasses are not drawn.
- **Static analysis, so some calls are missing.** Calls through `getattr`, decorators that
  replace functions, monkey-patching and other dynamic dispatch are not drawn. They are
  counted in the "unresolved" footer, so a short caller list is not proof that nothing else
  calls a function.
- **Dashed "likely" edges can be wrong.** A method call on an object of unknown type is
  linked to the only method with that name in the repo, which may belong to another class.
- **Return types marked `~` are guessed** from `return` statements, not checked.
- **External interactions are matched by library name.** A call on a client object of
  unknown type (`session.get(url)`) is not marked; the call that creates it
  (`requests.Session()`) is. Internal wrapper libraries are not recognised. In Java, C# and
  Rust only declared types count: a local declared with `var` or `let` without a type is
  followed only when it is initialised with `new T(..)` (Rust: `T::new(..)`), and builder
  chains are marked once, where the builder is created (`new ProcessBuilder("git")`,
  `Command::new("git")`).
- **Files your Python cannot parse are skipped** (syntax errors, or syntax newer than the
  Python that runs `codepicture`). They are named in the footer. Install with the newest
  Python your code needs.
- **Heavily edited renames and moves** show as a delete plus an add.
- **Large changes are capped** at 40 nodes (`--max-nodes`). The rest collapse into module
  boxes plus an overflow table.
- **Editing files during a `--head WORKTREE` run** can give a mixed picture. Runs take
  seconds; run it again.
- **HTML files are a few MB**, because each one bundles Mermaid to work offline. Very large
  graphs can take a while to lay out in the browser.
- **GitHub may draw a `.mmd` file slightly differently**, because it uses its own Mermaid
  version.
- **Installer:** the python.org Python on macOS may lack CA certificates for the download
  (run "Install Certificates.command" from its Applications folder). On macOS and Linux, add
  `~/.local/bin` to `PATH` if the installer says so. On Windows, open a new terminal after
  installing so the new `PATH` applies, and note that the `.cmd` launcher expands `%VAR%` in
  arguments.
- **Readable text is shown as written.** Hidden characters and formatting from the analysed code
  are made visible or inert, but a name or argument can still contain ordinary words addressed
  to a reviewer or an AI agent. `/code-picture` tells the agent to ignore them; other agents
  that read a picture or PR comment need the same rule.
- **Secrets in code can still show.** Likely secret values in call arguments are shown as `***`,
  judged by common names and key formats. Others are drawn as written.
<!-- known-issues:end -->

## Problem

- Diffs are linear lists of files. Reviewers have to rebuild the structure in their head.
- It is hard to see the blast radius of a change: who calls the function that changed?
- Large PRs get rubber-stamped because the cost of understanding them is too high.

## Users

v0 targets **Luna.AI Lab's internal Python repositories** only. Open-source and fork
PRs are out of scope until the internal pilot succeeds.

| User | Wants to | CodePicture gives |
|------|----------|-------------------|
| Reviewer | Understand a PR quickly | PR overlay diagram in a PR comment |
| Approver / lead | Judge risk before merging | Impacted callers, plus an unresolved-call count |
| New contributor | Learn the layout | Repo map (byproduct of the same graph) |
| Developer (with or without an AI agent) | See what they are changing right now, before committing | `/code-picture` in Claude Code, GitHub Copilot, Gemini CLI or Antigravity, including uncommitted changes |

## Success criteria

Qualitative, but captured on purpose:

- The formal pilot starts with the GitHub Action (milestone 3). Until then, collect informal notes from
  local `codepicture` and `/code-picture` use.
- Every diagram comment ends with a prompt: react 👍 / 👎 and reply "what was missing?".
- After **10 to 20 reviewed PRs** on the pilot repo, review the reactions and replies and
  decide: continue, change course, or stop.
- Pilot repo: **Prompt-suite**, plus small synthetic fixture repos for snapshot tests.

## Scope

Seven milestones, each built and reviewed in its own implementation PR
([ADR 0003](docs/adr/0003-local-worktree-and-claude-code-command.md), Decision 4;
[ADR 0005](docs/adr/0005-java-csharp-rust-support.md), Decision 2). Version numbers come from
the automatic release flow ([docs/ci.md](docs/ci.md)), so the ADRs' `v0.x` labels map to
these milestones in order: v0.1 = 1, v0.2 = 2, v0.3 = 3, v0.4 to v0.6 = 4 to 6, v0.7 = 7.

### Milestone 1: CLI

1. **Diff overlay** (`codepicture diff`): changed, added, and deleted functions plus one hop
   of callers and callees, between two refs.
2. **Working-tree view** (`--head WORKTREE`): committed branch work plus staged, unstaged and
   new untracked `.py` files, compared with the default branch.
3. **Repo map** (`codepicture map`): module-level graph, built from the same analysis.
4. **Outputs:** Mermaid and zoomable, offline HTML (`--open` opens it in the browser).
5. **Styles:** `clean` and `sketch`.
6. **Edge labels:** call-site arguments and the callee's signature on each edge, with inferred
   return types marked `~` ([ADR 0004](docs/adr/0004-edge-labels.md)). `--no-edge-labels` or
   the HTML toggle hides them.
7. **`codepicture help`:** version, commands and their usage.
8. **Installer:** install, upgrade and uninstall on macOS, Linux and Windows
   ([docs/install.md](docs/install.md)).
9. **Automatic releases:** every validated merge to `main` ships a GitHub Release
   ([docs/ci.md](docs/ci.md)).

### Milestone 2: `/code-picture` command for Claude Code, Copilot, Gemini CLI and Antigravity

- One thin agent skill, `/code-picture [flags]`, that runs the CLI on the working tree,
  shows the Mermaid and a short summary in chat, and writes (or `--open`s) the HTML.
- Works in Claude Code, GitHub Copilot CLI, VS Code Copilot Chat, Gemini CLI and Google
  Antigravity from the same `SKILL.md`
  ([ADR 0006](docs/adr/0006-code-picture-for-claude-and-copilot.md),
  [ADR 0008](docs/adr/0008-code-picture-for-gemini-and-antigravity.md)).
- `codepicture install-skill` installs it for one or all.

### Milestone 3: GitHub Action

- `--format comment` (sticky PR comment Markdown, always `clean`) plus `--artifact-url`.
- Example workflow that posts one sticky comment per PR and uploads the HTML artifact.
- `codepicture install-action`, also offered by the installer, adds it to a repository.
- Starts the pilot on Prompt-suite (copy the example workflow there once released).
- Also in this timeframe: a refactor PR that puts Python behind a language-neutral
  `LanguageParser` interface, with no output change.

### Milestones 4 to 6: Java, C# and Rust

One milestone and one PR per language, in priority order: **Java, C#, Rust**. See [ADR 0005](docs/adr/0005-java-csharp-rust-support.md).

- Parsed with [tree-sitter](https://tree-sitter.github.io/tree-sitter/) through optional
  extras: `python3 -I install.py --extras java,csharp,rust` (or `all`) with the installer, or
  `pip install codepicture[java]`, `[csharp]`, `[rust]`, `[all]` in an environment of your own.
  Python keeps stdlib `ast`, and the core keeps zero runtime dependencies.
- Same diagram rules: one box per file, changed code plus one hop, 40-node cap.
- Calls resolve through imports, base classes, and **declared types** (`Repo repo` or
  `var repo = new Repo()` makes `repo.save()` a solid edge). Overloads merge into one node.
  Unknown receivers fall back to dashed "likely" edges, and the rest are counted.
- Files whose extra is not installed are skipped with a footer hint, not an error.

**Java:**

```bash
python3 -I install.py --extras java       # or: pip install "codepicture[java]" (pinned)
codepicture diff . --head WORKTREE         # .java and .py changes in one picture
```

- Boxes are files, named `<package>.<FileName>` (`com.acme.billing.Invoice`); nodes use the
  native name (`com.acme.billing.Invoice.total`) and show as `Invoice.total()`.
- Resolved: single-type, wildcard and static imports; same-package types; nested and
  inherited nested types; `this.`, `super.` and bare calls along repo base classes; declared
  types of parameters, locals, fields, `var x = new T()`, for-each and catch variables;
  `Type.CONSTANT.m()`; `new T()` (constructor, else the class) and `super(...)`.
- External (JDK and libraries) calls are not drawn or counted. Calls on lambda parameters
  and chains are "likely" edges when the method name is unique.
- Default excludes: `**/target/`, `**/build/`, `**/bin/`. Files with syntax errors are
  skipped and named in the footer.

**C#:** `pip install "codepicture[csharp]"`. Same rules as Java, plus:

- Boxes are files named `<namespace>.<FileName>`; ids are `Acme.Billing.Invoice.Total`.
  Block and file-scoped namespaces, several per file.
- `partial` classes are one class across files; each part's methods stay in their file's box.
- `using` namespaces, `using static` types and `using Alias = ...`; types in parent namespaces;
  `this.`, `base.` and `: base(...)`; declared types of parameters, locals, fields, properties,
  `var x = new T()`, `foreach`, `catch` and `out var`; record primary-constructor parameters.
- Field, property and event initialisers map to their type.
- Default excludes: `**/bin/`, `**/obj/`, `*.Designer.cs`, `*.g.cs`, `*.g.i.cs`, `*.generated.cs`.

**Rust:** `pip install "codepicture[rust]"`.

- Boxes are files named by module path: `src/billing/invoice.rs` is `crate::billing::invoice`
  (`mod.rs`, `lib.rs` and `main.rs` name their folder or crate). A crate whose `src/` is not at
  the repo root is named after its folder (`tools/report/src/lib.rs` is `report`). Inline
  `mod x { }` blocks add a path level in the same box.
- Ids are native paths: `crate::billing::invoice::total`, `crate::billing::Invoice::total` for
  methods in `impl` blocks. Structs, enums and traits are class nodes.
- `use` trees (`{a, b as c}`, `self`, globs), `crate::`, `self::`, `super::`, `Self::` and
  `Self { }`, trait default methods through `impl Trait for T`, and declared types of
  parameters, fields, `let x: T`, struct literals and `T::new()`/`T::default()`/`T::from(..)`.
- Calls on a `dyn Trait`/`impl Trait` with more than one impl draw a dashed "likely" edge to
  each impl, and so do unknown-receiver calls whose name several impls share.
- Default exclude: `**/target/`.

### Milestone 7: rendered files (planned)

- Rendered files: **SVG, PNG, PDF** through an optional extra (`pip install codepicture[render]`).
  The extra only adds the Python glue. It also needs Node and
  [mermaid-cli](https://github.com/mermaid-js/mermaid-cli) (`npm install -g @mermaid-js/mermaid-cli`),
  which pip cannot install. The Action installs both when these formats are configured.

### Later

- Type-aware call resolution (Jedi or Pyright) if feedback shows missing edges.
- Compiler-backed resolution for Java, C# or Rust if "likely" edges prove too noisy.
- Per-commit views inside a PR.

### Non-goals (v0)

- Languages other than Python, Java, C# and Rust.
- Cross-language calls (JNI, P/Invoke, FFI).
- Fork PRs and public open-source repos.
- Runtime tracing or dynamic dispatch resolution.
- A hosted service or web UI.
- JPEG output (compression blurs thin lines and text, so PNG is used instead).

## How it works

1. **Collect files:** list tracked `*.py` files with `git ls-files` (this respects `.gitignore`
   for free), then apply `exclude` globs such as tests and vendored code.
2. **Parse both sides:** parse **base and head** with Python's stdlib
   [`ast`](https://docs.python.org/3/library/ast.html). Added and changed code comes from
   head, deleted code from base, so callers of deleted functions stay visible.
   Code is only parsed, never imported or executed.
   Files that fail to parse (syntax errors, or syntax newer than the runner's Python) are
   skipped and reported as "N files skipped" in the footer.
3. **Resolve calls:**
   - Direct names and imports resolve to definitions in the repo (solid edges).
   - Method calls whose receiver type is unknown (`self.repo.save()`) are matched by method
     name **only if that name is unique in the repo**. These are drawn as **dashed
     "likely" edges**.
   - Names that are also methods of builtin types or common stdlib classes (`append`, `get`,
     `items`, `update`, `read`, `write`, `close`, and so on) are never matched by name, even if
     unique in the repo, because `list.append()` would otherwise point at the repo's own
     `append`. These calls count as unresolved. The denylist is built from `dir()` of builtin
     types plus a short curated list, and is extendable in config.
   - Everything else is unresolved and counted in a footer, for example
     "14 calls unresolved". Never guess silently.
4. **Diff mapping:** `git diff base...head`, map changed line ranges to the enclosing
   function or class using AST line numbers. Rules for edge cases:
   - Nested functions and lambdas map to their outermost named function.
   - Decorator lines map to the function or class they decorate.
   - Class-body lines outside methods map to the class.
   - Module-level statements (imports, constants, `if __name__ == "__main__"`) map to one
     "module-level changes" node per file.
5. **Select:** changed nodes plus one hop of callers and callees at function level.
   Everything else is collapsed to module boxes. Cap: **40 nodes** (configurable).
6. **Overflow:** nodes past the cap collapse into module boxes and are listed in a
   folded `<details>` table under the diagram. If the comment would exceed GitHub's
   65,536-character limit, post a summary table only.
7. **Render:** Mermaid text, HTML, PR comment (Action milestone), and (rendered-files milestone) SVG, PNG, PDF.

Java, C# and Rust (milestones 4 to 6) follow the same steps with tree-sitter in place of `ast`.
The differences are in [ADR 0005](docs/adr/0005-java-csharp-rust-support.md).

Example PR overlay:

```mermaid
flowchart LR
  subgraph billing
    calc_total:::changed --> apply_discount
    calc_total --> tax_rate:::added
  end
  submit_order["checkout.submit_order"] --> calc_total
  invoice_view["api.invoice_view"] -.likely.-> calc_total
  classDef changed fill:#ffe08a,stroke:#b58900
  classDef added fill:#b7eb8f,stroke:#389e0d
```

## Outputs and styles

| Format | Release | How |
|--------|---------|-----|
| Mermaid (`.mmd` / Markdown) | Available | Pure Python. Renders natively on GitHub ([docs](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams)). |
| HTML | Available | Zoomable (buttons, wheel, pinch, keys, fit, node search). Self-contained page with a **bundled, pinned mermaid.js** (MIT, a few MB) so it works offline and with no CDN. The Python code stays dependency-free; the JS ships as package data. |
| SVG, PNG, PDF | Planned (milestone 7) | `codepicture[render]` plus Node and mermaid-cli (headless Chromium), called as a subprocess. SVG zooms without blur in any viewer; PNG renders at 3x so viewer zoom stays readable. |

| Style | Effect |
|-------|--------|
| `clean` (default) | Standard Mermaid look |
| `sketch` | Hand-drawn look via Mermaid's `look: handDrawn` option ([config](https://mermaid.js.org/config/setup/interfaces/mermaid.MermaidConfig.html), Mermaid v11+) |

`style` applies to the HTML and rendered files only. The inline diagram in the PR comment
always uses `clean`, so it looks the same everywhere GitHub renders Mermaid.

### Edge labels

Each call edge between two drawn functions shows what flows along it
([ADR 0004](docs/adr/0004-edge-labels.md)):

```text
cart.items, rate=0.2            <- arguments at the call site (first call, "+N more calls")
(items: list[Item]) → Decimal   <- the callee's signature, without self/cls
```

- Parameter and return types come from type hints. Without a return hint, the return is
  inferred from `return` statements and marked `~` (`~float`, `~Box`, `~helper()`,
  `~total`, `~generator`); a function with no `return` value shows `→ None`.
- Constructors show the class: `Box()` → `(size) → Box`.
- Each line is cut to 40 characters. Edges into collapsed boxes and repo-map edges have
  no labels.
- On by default in Mermaid and HTML. Turn off with `--no-edge-labels` or
  `edge_labels = false`; the HTML also has a **Labels** toggle.

### External interactions

Code that leaves the program is highlighted so it stands out when you scan a picture
([ADR 0007](docs/adr/0007-external-interactions.md)). Each category has one icon and one
colour, the same in every diagram:

| Icon | Category | Colour | Detected from |
|------|----------|--------|---------------|
| 🌐 | Network | blue | `requests`, `httpx`, `aiohttp`, `urllib.request`, `socket`, `http.client`, `smtplib`, `grpc`, `boto3`, `paramiko`, ... |
| ⚙️ | External tool | purple | `subprocess.*`, `os.exec*`/`os.spawn*`, `asyncio.create_subprocess_exec`, `pexpect`, `webbrowser`; shows the program (`git`, `docker`) |
| 💻 | Shell / script | magenta | `shell=True`, `os.system`, `os.popen`, `create_subprocess_shell`, or a program that is a shell (`bash`, `sh`, `pwsh`, `cmd`) or a script (`.sh`, `.ps1`, `.bat`) |
| 📄 | File I/O | teal | `open()`, `os.remove`/`rename`/`mkdir`..., `shutil`, `tempfile`, `glob`, `zipfile`, `tarfile`, `Path.read_text()`/`write_text()`/... |
| 🗄️ | Database | brown | `sqlite3`, `psycopg`, `asyncpg`, `pymysql`, `pyodbc`, `sqlalchemy.create_engine`, `pymongo`, `redis`, ... |
| 🔑 | Environment | slate | `os.environ[...]`, `os.environ.get`, `os.getenv`, `os.putenv`, `dotenv`; shows the variable (`$API_TOKEN`) |

- The function (or module, in the map) that makes the call gets the icons in front of its
  name: `⚙️ 💻 build()`.
- Each category in use gets one coloured hexagon in an "External interactions" box. A thick
  arrow in the category colour runs from each function to it, labelled with what it touches
  (`git`, `requests.get`, `$HOME`; at most three, then `+N more`).
- The HTML legend lists the categories present, and an **External interactions** table
  lists each one with its function, call and `file:line`. The footer counts them.
- Names are resolved through the file's imports, so `import subprocess as sp; sp.run()`
  counts and a repo module that happens to be called `requests` does not. Method calls on
  objects of unknown type (`session.get(url)`) are not detected; the call that creates the
  client (`requests.Session()`, `sqlite3.connect()`) is.
- Java, C# and Rust use the same categories, icons and colours. Names resolve through
  imports, `using`/`use`, wildcard and static imports, `java.lang`, the SDK's implicit
  `System`/`System.IO`/`System.Net.Http` usings, and the declared types of fields, parameters
  and locals; a repo type with a library's name never counts. For example:

  | Category | Java | C# | Rust |
  |----------|------|----|------|
  | 🌐 Network | `java.net.http.HttpClient`, `Socket`, OkHttp, Apache HttpClient, `RestTemplate`, `WebClient`, gRPC, AWS SDK | `HttpClient`, `WebClient`, `WebRequest`, `System.Net.Sockets`, gRPC, AWS SDK | `reqwest`, `hyper`, `ureq`, `surf`, `tonic`, `std::net`, `tokio::net`, `aws_sdk_*` |
  | ⚙️ / 💻 Tool or shell | `new ProcessBuilder(..)`, `Runtime.getRuntime().exec(..)` | `Process.Start(..)`, `new ProcessStartInfo { FileName = .. }` | `std::process::Command::new(..)`, `tokio::process::Command::new(..)` |
  | 📄 File I/O | `java.nio.file.Files`, `FileInputStream`/`FileWriter`/..., `File.delete()`/`mkdirs()`/... | `File`, `Directory`, `FileStream`, `StreamReader`/`StreamWriter`, `FileInfo.Delete()`/... | `std::fs`, `tokio::fs`, `tempfile` |
  | 🗄️ Database | JDBC (`DriverManager`, `Connection`, `Statement`), Spring JDBC, Jedis, MongoDB | ADO.NET providers (SqlClient, Sqlite, Npgsql, MySQL), Dapper, StackExchange.Redis, MongoDB | `sqlx`, `diesel`, `rusqlite`, `postgres`, `mysql`, `redis`, `mongodb`, `sea_orm` |
  | 🔑 Environment | `System.getenv(..)` | `Environment.GetEnvironmentVariable(..)` | `std::env::var(..)`, `var_os`, `set_var`, `dotenvy` |
- On by default. Turn off with `--no-external` or `external = false`.

## Interfaces

### CLI

```bash
codepicture diff PATH --base main --head HEAD   # PR overlay between two refs
codepicture diff PATH --head WORKTREE           # committed + uncommitted work vs default branch
codepicture diff PATH --base HEAD --head WORKTREE   # only uncommitted changes
codepicture map  PATH                           # repo map
codepicture install-skill [--agent claude|copilot|gemini|antigravity|all] [--scope user|project]  # install /code-picture
codepicture install-action [PATH] [--ref TAG] [--sha256 HASH] [--force]  # add the GitHub Action workflow to a repo
codepicture help [COMMAND]                      # version, commands, usage; or one command's options
codepicture --version

  --format mermaid|html|comment    # repeatable; milestone 7 adds svg|png|pdf
  --style  clean|sketch
  --max-nodes 40
  --depth 1
  --out DIR                        # omit to write a single format to stdout
  --artifact-url URL               # optional workflow artifact link for --format comment
  --open                           # open the HTML in the default browser
  --no-untracked                   # WORKTREE: ignore new untracked .py files
  --no-edge-labels                 # hide call arguments and signatures on edges
  --no-external                    # do not highlight network, process, shell, file, db, env
```

`--base` defaults to `base` from config, then the remote default branch
(`origin/HEAD`), then `origin/main`, `main`, `origin/master`, `master`. Remote-tracking
branches come first because a local `main` is often behind. `--format comment` is rejected with
`--head WORKTREE`, because PR comments describe committed SHAs only.

`codepicture help` (same as `-h`, `-help` or `--help`) prints the version, each command with a
short description, and each command's usage. `codepicture help diff` (same as `diff -h`) lists
every option of one command.

### `/code-picture` command (Claude Code, Copilot, Gemini CLI and Antigravity)

```text
/code-picture                       # working tree vs default branch
/code-picture --base HEAD           # only uncommitted changes
/code-picture --style sketch --open # open the hand-drawn HTML in the browser
/code-picture map                   # repo map
```

One [agent skill](https://agentskills.io/specification) that works in
[Claude Code](https://code.claude.com/docs/en/skills),
[GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills),
[VS Code Copilot Chat](https://code.visualstudio.com/docs/agent-customization/agent-skills),
[Gemini CLI](https://geminicli.com/docs/cli/skills/) and
[Google Antigravity](https://antigravity.google/docs/skills/) (App, CLI, IDE, IDE extensions and
Remote Agents). Install it with `codepicture install-skill`:

| Command | Installs to |
|---------|-------------|
| `codepicture install-skill` | `~/.claude/skills/`, `~/.copilot/skills/`, `~/.gemini/skills/` and `~/.gemini/config/skills/` (every repo) |
| `codepicture install-skill --agent claude` | `~/.claude/skills/` |
| `codepicture install-skill --agent copilot` | `~/.copilot/skills/` |
| `codepicture install-skill --agent gemini` | `~/.gemini/skills/` |
| `codepicture install-skill --agent antigravity` | `~/.gemini/config/skills/` |
| `codepicture install-skill --scope project` | `<repo>/.claude/skills/` (Claude Code and Copilot) and `<repo>/.agents/skills/` (Antigravity and Gemini CLI) |

Pass `--agent copilot --scope project` to write `<repo>/.github/skills/`, or
`--agent gemini --scope project` to write `<repo>/.gemini/skills/` explicitly.

It passes its arguments to `codepicture diff . --head WORKTREE`, writes output to a temp
folder (never into the repo), then shows the Mermaid diagram, a short summary (what changed,
which callers it affects, and any unchanged code that still calls something deleted), and the
HTML path. `install-skill` refuses to overwrite a skill file that differs from the installed
version's copy (for example after an upgrade or a local edit) unless you pass `--force`. It
only runs `codepicture`, and only when the user types the command. Claude Code runs it without
asking; Copilot asks before each run unless you allow it, for example
`copilot --allow-tool='shell(codepicture:*)'`; Antigravity asks unless you add
`command(codepicture)` in `/permissions`; Gemini CLI asks unless you pick "Allow always" or add
a policy engine rule. See
[ADR 0003](docs/adr/0003-local-worktree-and-claude-code-command.md),
[ADR 0006](docs/adr/0006-code-picture-for-claude-and-copilot.md) and
[ADR 0008](docs/adr/0008-code-picture-for-gemini-and-antigravity.md).

### Configuration

`[tool.codepicture]` in `pyproject.toml`, or a root `.codepicture.toml` with the
same keys and no `tool.` prefix, for repos without a `pyproject.toml`. Having settings in
both is a config error. CLI flags override either.

A diff between two commits (the default `--head HEAD`, and the GitHub Action) reads the settings
from its **base** commit, so a change cannot alter how it is itself shown; the footer says when
the head's settings differ. `--head WORKTREE` and `map` read them from disk. The footer also
lists changed files that the settings leave out. See
[ADR 0009](docs/adr/0009-untrusted-repository-text.md).

```toml
[tool.codepicture]
formats        = ["mermaid", "html"]
style          = "clean"        # or "sketch"
max_nodes      = 40
depth          = 1
exclude        = ["tests/**", "vendor/**"]
denylist_extra = []             # optional extra method names to never name-match as likely
src_roots      = []             # optional override; auto-detects "src/" + repo root
base           = ""             # optional default --base; empty = auto-detect default branch
untracked      = true           # WORKTREE: include new untracked .py files
edge_labels    = true           # arguments and callee signature on call edges
external       = true           # highlight network, process, shell, file, database, env
languages      = []             # e.g. ["python", "java"]; empty = every language
exclude_defaults = true         # built-in excludes per language, such as **/target/ for Java
```

### GitHub Action

Run `codepicture install-action` in your repo, or say yes when the installer asks. It writes
`.github/workflows/codepicture.yml`, pinned to the release you have installed and the SHA-256
of its wheel; commit and push the file to turn the Action on. Run it again after an upgrade to
move the pin. A workflow you edited is only replaced with `--force`. To pin another release,
pass `--ref vX.Y.Z --sha256 HASH`, with the wheel's line from the `SHA256SUMS` file inside that
release's archive. By hand: copy
[examples/workflows/codepicture.yml](examples/workflows/codepicture.yml) there and set
`CODEPICTURE_REF` and `CODEPICTURE_SHA256`. This repo runs the same workflow on its own PRs
([.github/workflows/codepicture.yml](.github/workflows/codepicture.yml)), installed from the PR.

- **Two jobs:** `picture` checks out the PR with a read-only token, runs
  `codepicture diff --format html` and `--format comment --artifact-url ...`, and uploads both.
  `comment` has `pull-requests: write`, runs no PR code, and only upserts `comment.md` with
  `actions/github-script`. Fork PRs get no comment (their token is read-only).
- **Install:** the release wheel is checked against the pinned SHA-256, and the Java, C# and
  Rust parsers against the hash list inside that wheel, before anything is installed. Nothing
  is built from source, and a mismatch stops the job.
- **Trigger:** `pull_request` on every PR that touches Python, Java, C# or Rust files, with
  `paths: ['**.py', '**.java', '**.cs', '**.rs']`.
  (`*.py` would only match files at the repo root, because `*` does not match `/`.)
- **Permissions:** `permissions: {}` at the top; `contents: read` for `picture` and
  `pull-requests: write` for `comment` only. Never `pull_request_target`
  ([why](https://securitylab.github.com/resources/github-actions-preventing-pwn-requests/)).
- **Checkout:** `actions/checkout` with `fetch-depth: 0`, because the default fetches one
  commit and both `git diff base...head` and parsing base need history. Use
  `github.event.pull_request.base.sha` and `github.event.pull_request.head.sha` explicitly,
  not the default merge-commit checkout.
- **Concurrency:** `concurrency: { group: codepicture-${{ github.event.pull_request.number }}, cancel-in-progress: true }`
  so two quick pushes cannot race to edit the comment.
- **Comment:** one sticky comment, found by a hidden marker (`<!-- codepicture -->`) and updated
  on each push. It contains the inline Mermaid diagram, the unresolved-call and skipped-file
  footer, the feedback prompt, and a link to a **workflow artifact** with the configured
  files (HTML, plus SVG, PNG, PDF from milestone 7).
- **Artifact:** uploaded as a download. GitHub's browser preview for non-zipped artifacts
  (`actions/upload-artifact` v7, `archive: false`) only covers HTML without JS
  ([changelog](https://github.blog/changelog/2026-02-26-github-actions-now-supports-uploading-and-downloading-non-zipped-artifacts/)),
  so the interactive HTML must be downloaded and opened locally.
- **Feedback and versions:** the comment shows the head SHA it was built from ("Diagram for
  `abc1234`"). Reactions on an edited comment can refer to an older diagram; the pilot
  review accepts this noise and uses the replies ("what was missing?", which quote context)
  as the main signal.

## Tech choices

| Choice | Pick | Why | Trade-off |
|--------|------|-----|-----------|
| Language | Python 3.11+ | `ast` is in the stdlib | Slower than compiled tools on huge repos |
| Parser | stdlib `ast` | No dependencies, exact syntax | Can't infer receiver types; see dashed edges |
| Parser (Java, C#, Rust) | tree-sitter grammar wheels (optional extras) | No JVM, .NET or Rust toolchain needed | Syntax only: declared types, no inference |
| Core deps | None | Easy install in any CI | Rendering and non-Python languages live in optional extras |
| Rendering | mermaid-cli (milestone 7, optional) | Same engine family as GitHub (output matches only if versions match) | Needs Node plus Chromium, installed outside pip; roughly +1 min per run |
| Packaging | `pyproject.toml`, CLI entry point | Standard, pip-installable | None notable |
| Tests | pytest with fixture repos | Deterministic graph snapshots | Fixtures need upkeep |

## Known risks

- **Missing edges:** a missing caller is worse than no diagram, because "2 callers" reads as
  "safe". Mitigation: dashed likely edges plus an explicit unresolved count.
- **Dynamic Python:** `getattr`, decorators, monkey-patching. Counted as unresolved.
- **Big PRs:** node cap, module collapsing, `<details>` table, summary-only fallback.
- **False likely edges:** common method names would link unrelated code. Mitigation:
  builtin and stdlib name denylist.
- **Renames and moves:** git rename detection may miss heavy edits; treated as delete plus add.
- **Render dependency weight:** kept out of the core and out of milestones 1 to 6 on purpose.
- **Typed languages without a compiler:** chained and generic calls in Java and C# often stay
  "likely" or unresolved. The unresolved count shows how many.
- **Working tree changes during a run:** files are read one by one, so an agent editing at the
  same moment can produce a mixed picture. Runs take seconds; re-run if in doubt.

## Roadmap

What is not in a release yet. Released milestones (CLI, `/code-picture`, GitHub Action, Java,
C# and Rust) are described under [Scope](#scope); each ships in whatever version the
automatic release flow gives its merge.

- **Rendered files (planned, milestone 7):** SVG, PNG, PDF through `codepicture[render]`.
- **Later:** type-aware resolution, per-commit views.

## Development

CI runs lint, strict type checks, tests with coverage, security guards and a release
dry run on every PR. Every validated merge to `main` ships a GitHub Release, with the
version worked out from the commit titles. See [docs/ci.md](docs/ci.md).

The project page lives in [docs/index.html](docs/index.html) and is published to
GitHub Pages from `main` (see [docs/ci.md](docs/ci.md#project-site)).

## License

MIT, see [LICENSE](LICENSE).
