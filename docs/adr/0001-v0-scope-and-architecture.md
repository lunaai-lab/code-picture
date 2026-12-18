# ADR 0001: v0 scope and architecture

- **Status:** Accepted
- **Date:** 2026-12-18
- **Deciders:** Emre

## Context

CodePicture should help reviewers of Luna.AI Lab's internal Python repositories see what
a PR touches. Before writing code, we settled four decisions that are expensive to change
later.

## Decision 1: ship the PR overlay first

The original roadmap shipped a repo map first. The map is the least differentiated part
(existing tools already draw module graphs), while the problem we exist to solve is PR
review.

**Decision:** v0.1 ships `codepicture diff` (PR overlay) plus a thin GitHub Action that
posts a sticky comment. `codepicture map` comes from the same graph at little cost.

**Consequences:** the core bet is tested in real reviews sooner. The CLI alone would not
get feedback, because reviewers will not check out branches to run it.

## Decision 2: honest, best-effort call resolution

Stdlib `ast` cannot infer receiver types, so calls like `self.repo.save()` cannot be
resolved exactly. In object-oriented code this is a large share of edges, and a missing
caller can make a risky change look safe.

**Options:** `ast` only and drop unknowns; `ast` plus unique-name matching; a type-aware
engine (Jedi or Pyright).

**Decision:** `ast` plus matching by method name when that name is unique in the repo.
These edges are drawn dashed and labelled "likely". Names that are also builtin or common
stdlib methods (`append`, `get`, `update`, ...) are never name-matched, to avoid false
edges. All other unresolved calls are counted in a footer. Base and head are both parsed so deletions are visible.

**Consequences:** no dependencies and no silent guessing. If pilot feedback shows missing
edges, the upgrade path is Jedi or Pyright.

## Decision 3: least-privilege Action

**Decision:** trigger on `pull_request` with `paths: ['**.py']`, with `contents: read` and
`pull-requests: write`. Never use `pull_request_target`. Code is parsed, never imported or
executed. Checkout uses `fetch-depth: 0` and the explicit base and head SHAs, and a
per-PR `concurrency` group prevents comment races.

**Consequences:** small attack surface. Fork PRs get no comment, which is acceptable
because v0 is internal only.

## Decision 4: keep rendering out of the core

Users want SVG, PNG, HTML and PDF output plus a hand-drawn ("sketch") style. Rendering
Mermaid to image files needs Node and headless Chromium (mermaid-cli).

**Decision:**

- v0.1: Mermaid and HTML only. The Python is dependency-free; the HTML bundles a pinned
  mermaid.js as package data so it works offline. Styles `clean` and `sketch` (Mermaid
  `look: handDrawn`). `sketch` applies to HTML and rendered files only; the inline PR
  comment always uses `clean`.
- v0.2: SVG, PNG, PDF through the optional extra `codepicture[render]`. pip cannot install
  mermaid-cli (an npm package), so the extra also requires Node and mermaid-cli on PATH.
- PNG replaces JPEG, because JPEG compression blurs line diagrams.
- The Action keeps the diagram inline as Mermaid and links to a workflow artifact for files,
  since the comment API cannot upload images. The interactive HTML is a download, because
  GitHub's artifact preview does not run JS.
- Config lives in `[tool.codepicture]` in `pyproject.toml`; CLI flags override it.

**Consequences:** the core stays dependency-free and fast. Users who want image files
install the extra and accept roughly one extra minute per Action run.
