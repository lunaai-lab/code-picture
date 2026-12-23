# Changelog

Versions follow [Semantic Versioning](https://semver.org/). Releases are tagged `v<version>`.
Every merge to `main` that passes validation is released automatically; the version comes
from the commit titles since the last tag (see `docs/ci.md`). Add user-visible changes under
`## Unreleased`. Each GitHub Release lists its commits, plus this file's `## X.Y.Z` section
when one exists for that version.

## Unreleased

- Values that look like secrets are shown as `***` in labels: string values of names such as
  `password`, `token` or `api_key`, credentials in URLs and connection strings, and well-known
  key formats.
- Uncommitted work (`--head WORKTREE`) and `map` no longer read files through links that leave the
  repository, or anything that is not a regular file. Files over 10 MB are skipped. Both are
  listed in the footer.
- A crafted `exclude` pattern can no longer make a run hang.
- `install.py --upgrade` and `--uninstall` remove only environments the installer made, even when
  `--home` names a folder with other `venv-*` folders.
- Added `SECURITY.md` with how to report a vulnerability.

## 0.13.0

- The GitHub Action installs the release wheel, checked against a SHA-256 in the workflow, and
  the parsers from a hash list inside that wheel; it no longer builds from source, and runs pip
  outside the checkout in isolated mode. `codepicture install-action` writes the hash (from
  pip's install record, or `--sha256`), updates an unedited v0.12 workflow, and accepts only
  release tags from v0.13.0 for `--ref`; commit SHAs are no longer accepted.

## 0.12.2

- `install.py` runs every Python step in isolated mode (`-I`) and calls PowerShell by its full
  path, so files in the folder it is started from are never used.

## 0.12.1

- Text from the analysed repository is shown as inert, visible text in every output (ADR 0009):
  names in the PR comment are code spans, labels cannot carry Mermaid syntax, and hidden
  characters (zero-width, bidirectional, tag, terminal control) appear as visible escapes.
  Names that mix look-alike letters from different alphabets are listed in the footer.
- A diff between two commits, as in the GitHub Action, uses the `codepicture` settings of its
  **base**. Settings changed in the diff apply once merged, and the footer says when they
  differ. Uncommitted work (`--head WORKTREE`) and `map` still use the settings on disk.
- The footer lists changed files that the settings leave out of the picture.
- `/code-picture` tells the agent to treat all output as data, and pre-approves only
  `codepicture diff`, `map` and `--version`. Run `codepicture install-skill --force` to update
  an installed copy.
- Fixed: files with unusual names or contents could be matched to the wrong function, and a
  file name that is not valid UTF-8 stopped the output. On Windows, `git` is taken from `PATH`
  only.

## 0.12.0

- `install.py` asks at the end of an install whether to add the GitHub Action to a repository
  (default no; the current git repository is suggested). `--github-action DIR` and
  `--no-github-action` answer in advance; it never asks without a terminal, in CI, or with
  `--quiet` or `--upgrade`. New command `codepicture install-action [PATH] [--ref REF] [--force]`
  writes `.github/workflows/codepicture.yml` pinned to the installed release, moves an older
  release pin, and keeps an edited workflow unless `--force` is given.

## 0.11.1

- The repository moved to `lunacloud-ai-dev/code-picture`: README, project site
  (`https://lunacloud-ai-dev.github.io/code-picture/`), install guide, release-archive README,
  `/code-picture` skill, example workflow and `install.py` (`--upgrade`/`--version` downloads)
  now point there.

## 0.11.0

- External interactions are highlighted in Java, C# and Rust too, with the same six
  categories, icons and colours as Python: JDK/BCL/std network, process, file, database and
  environment APIs and common libraries (OkHttp, Spring, JDBC, Dapper, Npgsql, `reqwest`,
  `sqlx`, ...), resolved through imports, static imports and declared types. Constructors
  that start a program or open a file count (`new ProcessBuilder("git")`,
  `Command::new("git")`, `new FileWriter(..)`); builder methods do not. See ADR 0007.

## 0.10.0

- `codepicture install-skill` now supports **Gemini CLI** (`--agent gemini`:
  `~/.gemini/skills/` or `.gemini/skills/`) and **Google Antigravity** (`--agent antigravity`:
  `~/.gemini/config/skills/` or `.agents/skills/`), reusing the same packaged `SKILL.md`
  (ADR 0008). `--agent all` writes all four user folders for `--scope user`, and
  `.claude/skills/` plus `.agents/skills/` for `--scope project` (covering Claude Code,
  Copilot, Gemini CLI and Antigravity without redundant copies). This repo also dogfoods
  `.agents/skills/code-picture/SKILL.md`.

## 0.9.0

- `install.py --extras java,csharp,rust` (or `all`) installs the language parsers into the
  installer's private venv: exact pins from the wheel's metadata, SHA-256 hashes from
  `requirements-extras.txt` (now in every release archive, covered by its `SHA256SUMS`),
  `pip --require-hashes --only-binary :all: --no-deps` from PyPI. `--extras none` removes them,
  `--upgrade` keeps them, and `install.json` records them. The installer CI job installs a
  bundle with `--extras all` and draws the Java, C# and Rust fixtures with it.

## 0.8.0

- External interactions are highlighted: functions that call the network, run an external
  tool, run a shell or script, touch files, a database or environment variables get a
  category icon (🌐 ⚙️ 💻 📄 🗄️ 🔑), and each category gets one coloured node with
  coloured arrows labelled by what is called (`git`, `requests.get`, `$HOME`). The HTML
  adds a legend entry per category and an External interactions table with `file:line`.
  On by default; `--no-external` or `external = false` turns it off. See ADR 0007.

## 0.7.0

- Rust support through the optional `codepicture[rust]` extra (tree-sitter-rust 0.24.2):
  module paths from files (`mod.rs`, `lib.rs`, `main.rs`, workspace crates) and inline `mod`,
  `use` trees with aliases and globs, `crate::`/`self::`/`super::`, `impl` blocks, `Self::`,
  trait default methods, locals typed by `let x: T`, struct literals and `T::new()`. Trait calls
  with more than one impl draw one dashed "likely" edge per impl. Macros and `#[path]` are not
  followed. Default exclude `**/target/`.
- C# support through the optional `codepicture[csharp]` extra (tree-sitter-c-sharp 0.25.0):
  block and file-scoped namespaces, `partial` classes as one type, `using`/`using static`/
  aliases, parent-namespace lookup, `base.`/`: base(...)`, declared types (incl. properties,
  `foreach`, `catch`, `out var`, record parameters), merged overloads. Default excludes
  `**/bin/`, `**/obj/`, `*.Designer.cs`, `*.g.cs`, `*.g.i.cs`, `*.generated.cs`.
- Shared tree-sitter base (`languages/treesitter.py`) for Java, C# and Rust.

## 0.6.0

- Java support through the optional `codepicture[java]` extra (tree-sitter 0.27.0,
  tree-sitter-java 0.23.5; the core still has no dependencies). Per ADR 0005: file boxes,
  native qualified ids, merged overloads, declared-type resolution, `.java` files skipped
  with an install hint when the extra is missing, files with syntax errors skipped.
- Config: root `.codepicture.toml` as an alternative to `[tool.codepicture]` (both is an
  error), `languages` and `exclude_defaults` keys; Java default excludes `**/target/`,
  `**/build/`, `**/bin/`.
- Empty diagrams now say "No functions changed." / "No source files found." (were
  Python-specific).
- Example and dogfood Action workflows also trigger on `**.java` and install `[all]`.

## 0.5.0

- GitHub Action: `--format comment` renders the sticky PR comment (marker, head SHA, `clean`
  Mermaid, impact summary, `<details>` overflow table, footer, artifact link, 👍/👎 prompt,
  summary-only fallback past 65,536 characters) and `--artifact-url URL` links the HTML.
  `--format comment` is an error with `map` or `--head WORKTREE` (skipped when it only comes
  from config). `examples/workflows/codepicture.yml` for pilot repos; this repo dogfoods it.
- A full-SHA `--base` is shown as a short SHA in the diagram title.

## 0.4.0

- `/code-picture` command for Claude Code, GitHub Copilot CLI and VS Code Copilot Chat: one
  shared agent skill (ADR 0006) that runs `codepicture diff . --head WORKTREE` and shows the
  Mermaid diagram, a short impact summary and the HTML path. `codepicture install-skill
  [--agent claude|copilot|all] [--scope user|project] [--force]` installs it; this repo
  dogfoods it in `.claude/skills/code-picture/`.
- Several `--format`s without `--out` now write to a new temp folder (and print the Mermaid
  on stdout) instead of failing with "needs --out".
- When files are written, stderr adds an impact summary: changed, added and deleted
  functions, affected callers, callees, and unchanged callers of deleted code.

## 0.3.0

- Release assets are now only `codepicture-X.Y.Z.zip`, `codepicture-X.Y.Z.tar.gz` and
  `SHA256SUMS`. Each archive holds the wheel, the sdist, `install.py`/`install.sh`/
  `install.ps1`, `LICENSE`, an inner `SHA256SUMS` and a `README.md` on install, use,
  upgrade, uninstall and known issues. `install.py` run from the unpacked folder installs
  the bundled wheel with no download; `--upgrade` and `--version` download the release zip
  and take the wheel out of it (older releases with a wheel asset still work).
- Known issues and limitations: a new README section, copied into every release archive and
  shown on the project site as a collapsed subchapter for the latest release.
- Project site and README stay current after each release without commits: the Pages job
  fills in the latest version, release date, download links and a What's new chapter
  (curated in `docs/whats-new.md`, else written from the release's commit titles), and the
  README shows a live latest-release badge.

## 0.2.0

- Releases: every validated merge to `main` now ships a GitHub Release, as in Prompt-suite.
  The version is worked out from the commit titles since the last tag (`feat!:` or
  `BREAKING CHANGE:` major, `feat:` or an "Add ..." title minor, anything else patch);
  `__version__` no longer needs a manual bump.
- Installer for macOS, Linux and Windows: `install.py` (with `install.sh` and `install.ps1`
  wrappers) installs the latest release into a private venv with a `codepicture` launcher,
  checks the wheel against `SHA256SUMS`, and takes `--upgrade` and `--uninstall`. The scripts
  are attached to each GitHub Release. See docs/install.md.
- Help: `codepicture help [COMMAND]`, `-h`, `-help` and `--help` show the version, the
  commands with short descriptions, and each command's usage.
- Edge labels: each call edge shows the call-site arguments and the callee's signature
  (type hints, else a `~` return type inferred from `return` statements). On by default;
  `--no-edge-labels`, `edge_labels = false`, and a Labels toggle in the HTML.

## 0.1.0

First release: the `codepicture` CLI for Python repositories.

- `codepicture diff`: changed, added and deleted functions plus callers and callees
  (`--depth`, default 1) between two refs. Base and head are both parsed from git objects,
  so callers of deleted functions stay visible.
- Working-tree mode (`--head WORKTREE`): staged, unstaged and untracked `.py` files
  (`--no-untracked` to skip new files). The default base is config `base`, then
  `origin/HEAD`, `origin/main`, `main`, `origin/master`, `master`.
- Call resolution with stdlib `ast`: imports (absolute, relative, aliased, re-exports, star),
  `self`/`cls`/`super()` along repo base classes, `Foo()` to `Foo.__init__`, dashed
  "likely" edges for unique method names, a builtin/stdlib denylist, and an unresolved-call
  footer (outgoing and potential callers). Files that do not parse are skipped and named.
- 40-node cap (`--max-nodes`): changed nodes first, then callers, then callees; the rest
  collapse into per-module boxes plus an overflow table.
- `codepicture map`: module graph with call and import-only edges; large repos collapse
  into package boxes.
- Output: Mermaid and a self-contained offline HTML viewer (bundled Mermaid 12.4.1, zoom
  buttons, wheel, pinch, drag, keys, fit, node search, clean/sketch and light/dark toggles).
- Config in `[tool.codepicture]`; CLI flags override it.
- CI/CD pipeline: lint, type check, tests with coverage, security guards, build, and
  GitHub Releases on version bumps.
- Spec: ADR 0005 plans Java (v0.4), C# (v0.5) and Rust (v0.6) support through tree-sitter
  extras; rendered SVG, PNG and PDF move to v0.7.
- Project site in `docs/`, published to GitHub Pages from `main` by the CI `pages` job.
