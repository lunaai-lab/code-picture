# Changelog

Release notes for each version. The release workflow copies the section whose heading
matches the released version (`## X.Y.Z` or `## [X.Y.Z]`) into the GitHub Release.

## Unreleased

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
