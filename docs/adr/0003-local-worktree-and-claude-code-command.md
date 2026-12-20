# ADR 0003: working-tree view, `/code-picture` command, HTML zoom, and release order

- **Status:** Accepted
- **Date:** 2026-12-19
- **Deciders:** Emre
- **Amends:** [ADR 0001](0001-v0-scope-and-architecture.md) Decision 1 (release order) and
  Decision 4 (render release); [ADR 0002](0002-v0.1-implementation-decisions.md) Decision 3
  (`WORKTREE` mode) and Decision 7 (HTML viewer)

## Context

v0 was scoped around PRs: the CLI diffs two git refs and a GitHub Action posts a sticky
comment. Emre wants to see the picture **while working**, from inside Claude Code, at any
time. That picture must include code that is not committed yet, whether a person or an AI
agent wrote it.

ADR 0002 already sketches `--head WORKTREE`, but it has three gaps:

- It lists files with `git ls-files`, so **new untracked `.py` files are missing**. New
  files are common when an agent scaffolds code.
- It needs an explicit `--base`. There is no sensible default for "what am I working on".
- Nothing runs it from Claude Code.

Separately, as the analysed code grows, the HTML diagram needs obvious zoom controls, not
only wheel zoom.

## Decision 1: complete `WORKTREE` mode

`codepicture diff PATH --head WORKTREE` shows **committed branch work plus every
uncommitted change**, compared with a base.

- **Head side** is the files on disk:
  - Tracked `*.py` files from `git ls-files`, read from disk. This covers both staged and
    unstaged edits, because the disk holds the newest version.
  - **Untracked, non-ignored** `*.py` files from `git ls-files --others --exclude-standard`.
    They count as `added`. `--no-untracked` (config `untracked = false`) turns this off.
  - Tracked files deleted on disk count as `deleted`.
  - `exclude` globs apply as usual.
- **Base side** is read from git objects at `merge-base(base, HEAD)`, as in ref mode.
- **Hunks** come from `git diff --unified=0 <merge_base> -- '*.py'` (working tree against a
  commit, so staged and unstaged together). Untracked files have no hunks and are mapped as
  whole-file additions.
- **Default base** (new, used when `--base` is not given, in both modes):
  1. `base` from `[tool.codepicture]`, if set.
  2. Otherwise the remote default branch from `git symbolic-ref refs/remotes/origin/HEAD`.
  3. Otherwise `origin/main`, `main`, `origin/master`, then `master`. Remote-tracking
     branches come before local ones (amended 2026-12-19, Emre): a local `main` is often
     behind, and a stale base pulls already-merged commits into the diagram.
  4. Otherwise exit with a clear error that asks for `--base`.

  `--base HEAD` shows **only** the uncommitted changes.
- **Header:** instead of a head SHA, the diagram says
  ``Working tree on `abc1234` (uncommitted changes included)``.
- **Mid-edit files:** files that do not parse are skipped and counted, as in ref mode.
  This is more common locally, so the footer names up to five skipped paths.
- **No snapshot guarantee:** files are read one by one. If an agent edits files during the
  run, the picture can mix versions. Runs take seconds, so this is accepted and documented.
- **`--format comment` is rejected** with `WORKTREE`. PR comments are for committed SHAs
  only.

**Not in v0.1:** a staged-only view (`--head INDEX`). Add it if users ask.

## Decision 2: `/code-picture` Claude Code skill

> **Amended by [ADR 0006](0006-code-picture-for-claude-and-copilot.md):** the same skill also
> runs in GitHub Copilot. The body drops `$ARGUMENTS`, the file moves to
> `assets/skill/code-picture/SKILL.md`, and `install-skill` gains `--agent claude|copilot|all`.

Ship a Claude Code **skill** named `code-picture`. Users type `/code-picture [flags]` in
Claude Code. Skills are the current format for custom commands; a
`.claude/skills/<name>/SKILL.md` file becomes `/<name>`
([docs](https://code.claude.com/docs/en/skills)).

- **Thin wrapper:** the skill only runs the CLI. All logic stays in Python, so the CLI, the
  Action and the skill always agree.
- **Default run** (no arguments):

  ```bash
  codepicture diff . --head WORKTREE --format mermaid --format html --out <tmp dir>
  ```

  `<tmp dir>` is a fresh folder under the system temp directory, so output never shows up in
  `git status` or in the next diagram.
- **Pass-through flags:** everything after `/code-picture` goes to the CLI unchanged
  (`$ARGUMENTS`), for example `--base main`, `--head HEAD`, `--style sketch`,
  `--max-nodes 60`, `--depth 2`, `--format html`, `--open`. A first argument of `map` runs
  `codepicture map` instead.
- **Output in chat:**
  1. The Mermaid diagram in a fenced `mermaid` block. It renders where the Claude Code
     client renders Mermaid; elsewhere it stays readable as text.
  2. A short summary in plain words: what changed, who calls it, and the unresolved and
     skipped counts from the footer.
  3. The path to the HTML file, which is the reliable, zoomable view.
- **`--open`** (new CLI flag): after writing, open the HTML file in the default browser with
  stdlib `webbrowser`. Without `--out`, `--open` writes HTML to a temp folder.
- **Missing CLI:** if `codepicture` is not on `PATH`, the skill says how to install it and
  stops. It never installs anything itself.
- **Permissions:** `allowed-tools: Bash(codepicture *)`, so the skill can run the CLI without
  a prompt but nothing else.
- **Who can trigger it:** `disable-model-invocation: true`. Only the user runs it, so Claude
  does not redraw diagrams unasked during a session.
- **Distribution:**
  - The skill file ships as package data (`src/codepicture/assets/claude/SKILL.md`).
  - `codepicture install-skill [--scope user|project]` copies it to
    `~/.claude/skills/code-picture/SKILL.md` (default `user`, works in every repo) or
    `<repo>/.claude/skills/code-picture/SKILL.md` (shared with the team). It refuses to
    overwrite a changed file unless `--force`.
  - This repo dogfoods it in `.claude/skills/code-picture/`.

**Consequences:** one more subcommand and one small file to maintain. The skill depends on a
local `codepicture` install, which is acceptable for an internal pilot.

## Decision 3: zoom controls in the HTML viewer

ADR 0002 already gives the HTML viewer wheel zoom, drag pan and fit/reset. Make zoom obvious
and usable on large graphs:

- **Toolbar:** `+`, `-`, **Fit**, **100%** buttons and a live zoom percentage.
- **Keyboard:** `+` / `=` zoom in, `-` zoom out, `0` fit, arrow keys pan.
- **Zoom range:** 10% to 800%, centred on the cursor for wheel zoom and on the view centre
  for buttons and keys. Pinch zoom on trackpads and touch screens.
- **Opens fitted:** the whole graph fits the window on load.
- **Find a node:** a search box highlights matching node labels and zooms to the first
  match. Useful once a graph has dozens of nodes.
- **Crisp at any zoom:** the diagram stays SVG in the page, so text does not blur.
- **No new dependencies:** the pan/zoom code is a small inline script, not a library, so the
  page stays one offline file.

**Image formats (v0.4, see Decision 4):** SVG is vector, so any viewer zooms it without blur. PNG is rendered
at a 3x scale factor by default (`png_scale` in config) so viewer zoom stays readable. The
docs recommend SVG or HTML for large graphs.

## Decision 4: release order, one implementation PR each

Emre wants the tool usable locally first, then from Claude Code, then on PRs.

| Release | Scope | PR |
|---------|-------|----|
| v0.1 | CLI: `diff` (refs and `WORKTREE`), `map`, Mermaid and zoomable HTML, `clean`/`sketch`, `--open`, default base, config | PR 1 |
| v0.2 | `/code-picture` skill, `install-skill`, dogfood copy in `.claude/skills/` | PR 2 |
| v0.3 | `--format comment`, `--artifact-url`, example and dogfood Action workflows, pilot on Prompt-suite | PR 3 |
| v0.4 | SVG, PNG, PDF via `codepicture[render]` (was v0.2 in ADR 0001) | later |

Repo CI (`ruff`, `mypy`, `pytest`) lands with v0.1, because every later PR needs it.

**Trade-off:** ADR 0001 shipped the Action first because reviewers will not run a CLI, and the
pilot's feedback loop (👍 / 👎 on PR comments) needs the Action. With this order the formal
pilot starts at v0.3. The local CLI and command still give early, informal feedback from the
people writing the code, and the Action becomes a thin layer on a CLI that is already in use.

## Consequences

- Users can see a picture of what they, or an agent, are changing right now, before any
  commit or PR, with one command in Claude Code.
- The CLI gains `--open`, `--no-untracked`, a default base, and `install-skill`. Config gains
  `base` and `untracked`.
- Tests gain fixture cases for untracked, staged-only, unstaged-only and deleted-on-disk
  files, the default-base fallback chain, and the `comment` plus `WORKTREE` rejection.
