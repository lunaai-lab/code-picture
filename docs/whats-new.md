# What's new (user-facing summary)

Curated for the project site (same format as Prompt-suite's). One section per release,
newest first, with only changes users notice: skip CI, tests, refactors and internal chores.
Headings are `## <version> - <date>` with optional `### Added`, `### Changed`, `### Fixed`.
The site build shows the newest few releases up to the one being deployed. Every release
gets an entry: a curated section here wins; otherwise the build writes one from the
release's commit titles (`feat:`/`fix:`, or titles starting with "Add ..." / "Fix ..."),
or "Under-the-hood improvements" when there are none. Add a curated section when the
commit titles are not clear to a user. Technical detail stays in `CHANGELOG.md`.

## Unreleased

### Changed

- **Likely secrets are hidden in pictures.** Values of names such as `password` or `token`, and well-known key formats, appear as `***`. This is a safety net: keep secrets out of code.
- **Safer installer cleanup.** Upgrading and uninstalling only remove environments the installer made itself.
- **The GitHub Action checks what it installs.** The workflow now holds the checksum of the release it uses, and the job stops if a download does not match. Run `codepicture install-action` in your repository after upgrading to get it.
- **Safer with code you don't trust.** Names from the code can no longer add formatting, mentions or hidden text to the picture or the pull request comment. Invisible characters are shown as visible codes, and names that mix look-alike letters are listed.
- **Pull request pictures use the settings of the base branch.** Changed files that your settings leave out are now listed under the picture.
- **`/code-picture` treats code as data.** The agent is told not to follow instructions found in names or arguments. Run `codepicture install-skill --force` to update your copy.
- **New home: `lunacloud-ai-dev/code-picture`.** The project moved from `lunaai-lab`. Links, the project site and `install.py --upgrade` now use the new address; old GitHub links still redirect.

### Added

- **The installer offers the GitHub Action.** Answer yes and it adds the pull request workflow to the repository you choose, pinned to your release; commit and push it to turn it on. Already installed? Run `codepicture install-action` in the repository.
- **External interactions in Java, C# and Rust.** Network calls, external tools, shell scripts, file I/O, databases and environment variables get the same icons and colours as in Python, for example `new ProcessBuilder("git")`, `File.ReadAllText(..)` or `std::env::var("API_TOKEN")`.
- **`/code-picture` in Gemini CLI and Google Antigravity.** `codepicture install-skill` now installs `/code-picture` for Gemini CLI (`--agent gemini`) and Google Antigravity (`--agent antigravity` — App, CLI, IDE, IDE extensions and Remote Agents) alongside Claude Code and GitHub Copilot. `--scope project` writes `.claude/skills/` and `.agents/skills/` so all four tools discover it.
- **The installer sets up Java, C# and Rust too.** Run `install.py --extras java,csharp,rust` (or `--extras all`) and the parsers are downloaded and hash-checked for you; `--upgrade` keeps them. No separate `pip install` needed.
- **Rust.** Install `codepicture[rust]` for the same pictures in Rust code. A call on a trait with several implementations shows a dashed edge to each one.
- **C#.** Install `codepicture[csharp]` for the same pictures in C# code, including `partial` classes split across files.
- **Java.** Install `codepicture[java]` and Java changes get the same pictures as Python: changed methods, their callers and callees, one box per file. Calls are followed through imports, base classes and declared types.

## 0.5.0 - 2026-12-20

### Added

- **GitHub Action for pull requests.** Copy `examples/workflows/codepicture.yml` into your repo and every PR that touches Python gets one comment with the picture, a summary of what it affects and a link to the zoomable HTML. React 👍 or 👎 to tell us if it helped.

## 0.4.0 - 2026-12-20

### Added

- **`/code-picture` in Claude Code and GitHub Copilot.** Run `codepicture install-skill` once, then type `/code-picture` in your agent at any time to see your changes, committed or not, as a picture compared with the default branch, with a short summary of what changed and what it affects. `/code-picture --base HEAD` shows only uncommitted changes; `/code-picture map` draws the whole repo.

## 0.2.0 - 2026-12-20

### Added

- **One-line install for macOS, Linux and Windows.** Download `install.py` and run `python3 -I install.py`. It installs the latest release into a private environment, checks it against `SHA256SUMS`, and adds a `codepicture` command. `--upgrade` and `--uninstall` do what they say.
- **`codepicture help`** shows the version, the commands and how to use each one. `-h`, `-help` and `--help` work too.
- **Edge labels.** Each call arrow shows the arguments at the call and the called function's signature. Turn them off with `--no-edge-labels` or the Labels toggle in the HTML page.

## 0.1.0 - 2026-12-19

### Added

- **First release: the `codepicture` CLI for Python repositories.** `codepicture diff` draws the functions a change adds, changes or deletes, plus their callers and callees. `--head WORKTREE` includes your uncommitted work. `codepicture map` draws the whole repository by module.
- **Mermaid and an offline, zoomable HTML page**, in `clean` or hand-drawn `sketch` style, with node search and light or dark theme.
