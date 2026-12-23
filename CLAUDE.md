# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`codepicture`: a CLI that turns a Python git diff (or a whole repo) into a call-graph
diagram (Mermaid + self-contained offline HTML). Pure stdlib, **zero runtime dependencies**,
Python ≥ 3.11. Code under analysis is only parsed with `ast`, never imported or executed.
README.md is the product spec (including future releases); ADRs in `docs/adr/` record
decisions. Read the relevant ADR before changing behavior it covers.

## Commands

```bash
# Tools (hash-locked, same as CI)
pip install --require-hashes -r .github/security/requirements-ci.txt -r .github/security/requirements-test.txt

pytest --cov                                    # tests + branch coverage, fail_under = 95
pytest tests/test_git.py::test_name        # single test (pythonpath=src is set in pyproject)
ruff check . && ruff format --check .           # lint + format (line length 100)
mypy                                            # strict, covers src AND tests

# Security guards (blocking in CI)
python3 -I .github/scripts/check_workflows.py .github/workflows
python3 -I .github/scripts/redflag_scan.py .
python3 -I .github/scripts/check_site.py docs
python3 -I -m unittest discover -s .github/scripts -p 'test_*.py'

# Installer end-to-end (what the CI `installer` job runs; needs a built wheel in dist/)
python tests/e2e_install.py dist [--network]

# Run the CLI from source
python -m codepicture diff . --head WORKTREE    # uncommitted work vs default branch
python -m codepicture map . --format html --out build/map
```

Exit codes: `0` ok, `1` git error, `2` usage/config error.

## Architecture

Pipeline (`pipeline.py` glues it): **git → parse → resolve → diff-map → select → render**.

- `git.py`: all git access via `subprocess` with arg lists. Reads files from **git objects**
  (`read_commit`), not checkouts, so base and head are both parsed without touching the
  working tree. `WORKTREE` is a pseudo-ref for staged + unstaged + untracked files.
  `default_base` order: config `base`, `origin/HEAD`, `origin/main`, `main`, `origin/master`, `master`.
- `languages/`: the `LanguageParser` interface (ADR 0005) and registry (`LANGUAGES`,
  `EXTENSIONS`); `languages/python.py` wraps `parser.py` + `resolver.py`. `graph.py` builds one
  `Graph` from all languages (per-language default excludes and base denylist; `denylist`
  arg = extra names). `git.py` lists files by `EXTENSIONS`. New languages plug in here.
- `parser.py`: `ast` → `ModuleInfo` (symbols, imports, call sites, signatures, inferred returns).
- `resolver.py`: builds a `Graph`. Imports (incl. relative/aliased/star/re-exports),
  `self`/`cls`/`super()` along repo base classes, `Foo()` → `Foo.__init__`. Unknown-receiver
  method calls become dashed **"likely"** edges only if the name is unique in the repo and not
  in `denylist.py` (builtin/stdlib method names). Everything else is counted as unresolved —
  never guess silently.
- `diff_mapper.py`: maps diff hunks to symbols (nested → outermost named function, decorators →
  decorated def, class body → class, module-level → one per-file node). Added/changed come from
  head, deleted from base (via the merge base), so callers of deleted functions stay visible.
- `selector.py`: produces a `View`: changed nodes + `depth` hops of callers/callees, capped at
  `max_nodes` (changed first, then callers, then callees); overflow collapses into module boxes
  plus an overflow table. `select_map` does the repo map.
- `render/mermaid.py`, `render/html.py`: render a `View`. HTML inlines the vendored
  `assets/mermaid.min.js`.
- `textsafe.py`: every renderer, footer and error message passes repository text through it
  (ADR 0009); parsers pass arguments through its `mask_secrets`. `View.notes` holds our own words only. A committed diff reads settings from its
  base commit (`_committed_config` in `cli.py`), not from disk.
- `models.py`: shared dataclasses/enums (`Symbol`, `Graph`, `View`, …). `config.py`: reads
  `[tool.codepicture]` from the **analysed** repo's `pyproject.toml`; CLI flags override it.
- **Hard constraints** enforced by CI (`.github/scripts/redflag_scan.py`, scope `src/` and
  `scripts/`): no `eval`/`exec`, `pickle`/`marshal`, `os.system`, `shell=True`, string
  `subprocess` calls, `ctypes`, base64 blobs, URL hosts outside its `HOST_ALLOWLIST`, credential
  paths. Exceptions need an `ALLOWLIST` entry with a reason. Also no third-party runtime deps
  (policy, see below; not checked by the scan). Network access only in explicit opt-in
  commands: the CLI and its HTML page make none; only the maintainer script
  `scripts/update_mermaid.py` (npm registry) and the user installer `scripts/install.py`
  (this repo's GitHub Releases only; with `--extras`, pip fetches the tree-sitter wheels
  from PyPI with `--require-hashes` against the bundled `requirements-extras.txt`) download.

## Constraints that aren't obvious

- **No runtime dependencies.** `dependencies = []` must stay empty; JS ships as package data.
  Language parsers are optional extras (`[java]`, `[csharp]`, `[rust]`, `[all]`: tree-sitter, pinned exactly), kept
  in step with `.github/security/requirements-extras.in` (hash-locked for the test matrix).
  Never import tree-sitter at module level: the core-only `test-core` CI job checks that
  missing extras skip files with a hint. Java = `languages/java.py`, C# = `languages/csharp.py`,
  both on `languages/treesitter.py` (base) and the shared
  `languages/typed.py` resolver; Rust = `languages/rust.py` (same base, own path resolver;
  `likely-many` outcomes draw one likely edge per trait impl); fixtures in `tests/fixtures/<lang>/`.
- **Mermaid bundle is pinned twice**: `MERMAID_SHA256` in `scripts/update_mermaid.py` and in
  `src/codepicture/render/html.py`. Upgrade only via `scripts/update_mermaid.py` (see its docstring).
- **Workflows**: every action pinned to a full commit SHA, no `pull_request_target`, top-level
  `permissions:`, `persist-credentials: false` on every checkout (enforced by `check_workflows.py`).
- **`docs/` is the GitHub Pages site**: no remote scripts/styles/images, all anchors must resolve
  (`check_site.py`). The `pages` job renders it from the latest release at deploy time
  (`render-site.py`): only `{{VERSION}}`, `{{RELEASE_DATE}}`, `{{SITE_UPDATED}}`,
  `{{WHATS_NEW}}` and `{{KNOWN_ISSUES}}` placeholders are allowed. Never hard-code a version in `docs/index.html` or
  README; add a curated entry to `docs/whats-new.md` for user-visible changes.
- Tests build synthetic git repos via the `repo` fixture in `tests/conftest.py`
  (`GIT_CEILING_DIRECTORIES` isolates them). CI runs on Ubuntu/macOS/Windows, so keep paths
  and line endings portable.
- **Releases**: automatic on every validated merge to `main`, as in Prompt-suite. The version
  comes from commit/PR titles since the last tag (`.github/scripts/next-bump.sh`): use
  Conventional Commits (`feat:`, `fix:`, `feat!:`) or an "Add ..." title for features.
  `release.yml` stamps `__version__` in the build tree only; don't bump it by hand unless
  forcing a version above the last tag. Add user-visible changes under `## Unreleased` in
  `CHANGELOG.md`. No PyPI. Details: `docs/ci.md`.
- **Release assets** are only `codepicture-X.Y.Z.zip`, `.tar.gz` and `SHA256SUMS`. The archives
  (`.github/scripts/make_bundle.py`) hold the wheel, sdist, install scripts, LICENSE, an inner
  `SHA256SUMS` and a README from `.github/release/BUNDLE_README.md`. **Known issues** live once,
  between the `known-issues` markers in README.md; the archive README and the site copy them.
  Keep that list current when you add or fix a limitation.
- **Installer**: `scripts/install.py` (+ `install.sh`/`install.ps1` wrappers) is stdlib-only and
  ships inside the release archives; it is not part of the package. Run from an unpacked
  archive it installs the bundled wheel; `--upgrade`/`--version` download the release zip. Private venv per user, launcher runs
  `python -I -m codepicture`. Behaviour and safety rules: `docs/install.md`.
- README documents some not-yet-built features by milestone, not version (e.g. SVG/PNG/PDF
  is milestone 7). The Action (milestone 3) is `render/comment.py` + `--format comment`, with
  `examples/workflows/codepicture.yml` and its dogfood twin `.github/workflows/codepicture.yml`
  (a test keeps them identical apart from the install step). `codepicture install-action`
  (`action.py`) writes the packaged copy, `src/codepicture/assets/workflow/codepicture.yml`; keep
  it identical to the example (tested). It pins a release tag plus the wheel's SHA-256; when the
  template changes after a release, add the old one's hash to `_EARLIER_TEMPLATES`. `install.py` offers it at the end of an install. `/code-picture` (milestone 2) ships as
  `src/codepicture/assets/skill/code-picture/SKILL.md` + `skill.py`; keep the dogfood copies in
  `.claude/skills/code-picture/` and `.agents/skills/code-picture/` identical (a test checks them).
  ADRs' `v0.x` labels map to milestones in order. Check `cli.py` before assuming
  a flag exists.
