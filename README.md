# CodePicture

Give reviewers a picture of a change before they read the diff.

CodePicture turns a pull request into a diagram that shows which functions it adds,
changes, or deletes, who calls them, and what they call. The goal is to answer
"what does this change touch?" in seconds instead of minutes of scrolling.

> **Status:** spec agreed, nothing implemented yet. Key decisions are recorded in
> [docs/adr/0001-v0-scope-and-architecture.md](docs/adr/0001-v0-scope-and-architecture.md).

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

## Success criteria

Qualitative, but captured on purpose:

- Every diagram comment ends with a prompt: react 👍 / 👎 and reply "what was missing?".
- After **10 to 20 reviewed PRs** on the pilot repo, review the reactions and replies and
  decide: continue, change course, or stop.
- Pilot repo: **Prompt-suite**, plus small synthetic fixture repos for snapshot tests.

## Scope

### v0.1 (first release)

1. **PR overlay** (`codepicture diff`): changed, added, and deleted functions plus one hop
   of callers and callees.
2. **Repo map** (`codepicture map`): module-level graph, built from the same analysis.
3. **Outputs:** Mermaid and HTML.
4. **Styles:** `clean` and `sketch`.
5. **GitHub Action:** posts one sticky comment per PR.

### v0.2

- Rendered files: **SVG, PNG, PDF** through an optional extra (`pip install codepicture[render]`).

### Later

- Type-aware call resolution (Jedi or Pyright) if feedback shows missing edges.
- More languages via [tree-sitter](https://tree-sitter.github.io/tree-sitter/).
- Per-commit views inside a PR.

### Non-goals (v0)

- Languages other than Python.
- Fork PRs and public open-source repos.
- Runtime tracing or dynamic dispatch resolution.
- A hosted service or web UI.
- JPEG output (compression blurs thin lines and text, so PNG is used instead).

## How it works

1. **Collect files:** walk the repo, respect `.gitignore`, skip tests and vendored code by flag.
2. **Parse both sides:** parse **base and head** with Python's stdlib
   [`ast`](https://docs.python.org/3/library/ast.html). Added and changed code comes from
   head, deleted code from base, so callers of deleted functions stay visible.
   Code is only parsed, never imported or executed.
3. **Resolve calls:**
   - Direct names and imports resolve to definitions in the repo (solid edges).
   - Method calls whose receiver type is unknown (`self.repo.save()`) are matched by method
     name **only if that name is unique in the repo**. These are drawn as **dashed
     "likely" edges**.
   - Everything else is unresolved and counted in a footer, for example
     "14 calls unresolved". Never guess silently.
4. **Diff mapping:** `git diff base...head`, map changed line ranges to the enclosing
   function or class using AST line numbers.
5. **Select:** changed nodes plus one hop of callers and callees at function level.
   Everything else is collapsed to module boxes. Cap: **40 nodes** (configurable).
6. **Overflow:** nodes past the cap collapse into module boxes and are listed in a
   folded `<details>` table under the diagram. If the comment would exceed GitHub's
   65,536-character limit, post a summary table only.
7. **Render:** Mermaid text, HTML, and (v0.2) SVG, PNG, PDF.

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
| Mermaid (`.mmd` / Markdown) | v0.1 | Pure Python. Renders natively on GitHub ([docs](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams)). |
| HTML | v0.1 | Single page that renders the Mermaid with mermaid.js. |
| SVG, PNG, PDF | v0.2 | `codepicture[render]`, which uses mermaid-cli (Node plus headless Chromium). |

| Style | Effect |
|-------|--------|
| `clean` (default) | Standard Mermaid look |
| `sketch` | Hand-drawn look via Mermaid's `look: handDrawn` option ([config](https://mermaid.js.org/config/setup/interfaces/mermaid.MermaidConfig.html), Mermaid v11+) |

> **To verify:** GitHub's inline Mermaid renderer may not apply `sketch`. HTML and
> rendered files will.

## Interfaces

### CLI

```bash
codepicture diff PATH --base main --head HEAD   # PR overlay
codepicture map  PATH                           # repo map

  --format mermaid|html            # v0.2 adds svg|png|pdf; repeatable
  --style  clean|sketch
  --max-nodes 40
  --depth 1
  --out DIR
```

### Configuration

`pyproject.toml` in the analysed repo. CLI flags override it.

```toml
[tool.codepicture]
formats   = ["mermaid", "html"]
style     = "clean"        # or "sketch"
max_nodes = 40
depth     = 1
exclude   = ["tests/**", "vendor/**"]
```

### GitHub Action

- **Trigger:** `pull_request` on every PR that touches `*.py` files (path filter).
- **Permissions:** `contents: read`, `pull-requests: write`. Never `pull_request_target`
  ([why](https://securitylab.github.com/resources/github-actions-preventing-pwn-requests/)).
- **Comment:** one sticky comment, updated on each push. It contains the inline Mermaid
  diagram, the unresolved-call footer, the feedback prompt, and a link to a **workflow
  artifact** with the configured files (HTML now, SVG, PNG, PDF in v0.2).

## Tech choices

| Choice | Pick | Why | Trade-off |
|--------|------|-----|-----------|
| Language | Python 3.11+ | `ast` is in the stdlib | Slower than compiled tools on huge repos |
| Parser | stdlib `ast` | No dependencies, exact syntax | Can't infer receiver types; see dashed edges |
| Core deps | None | Easy install in any CI | Rendering lives in an optional extra |
| Rendering | mermaid-cli (v0.2, optional) | Same engine as GitHub | Needs Node plus Chromium, roughly +1 min per run |
| Packaging | `pyproject.toml`, CLI entry point | Standard, pip-installable | None notable |
| Tests | pytest with fixture repos | Deterministic graph snapshots | Fixtures need upkeep |

## Known risks

- **Missing edges:** a missing caller is worse than no diagram, because "2 callers" reads as
  "safe". Mitigation: dashed likely edges plus an explicit unresolved count.
- **Dynamic Python:** `getattr`, decorators, monkey-patching. Counted as unresolved.
- **Big PRs:** node cap, module collapsing, `<details>` table, summary-only fallback.
- **Renames and moves:** git rename detection may miss heavy edits; treated as delete plus add.
- **Render dependency weight:** kept out of the core and v0.1 on purpose.

## Roadmap

1. **v0.1:** `diff` and `map` CLI, Mermaid and HTML, `clean` and `sketch`, sticky-comment
   Action, pilot on Prompt-suite.
2. **Pilot review:** after 10 to 20 PRs, decide based on feedback.
3. **v0.2:** SVG, PNG, PDF through `codepicture[render]`.
4. **Later:** type-aware resolution, more languages, per-commit views.

## License

MIT, see [LICENSE](LICENSE).
