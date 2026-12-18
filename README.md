# CodePicture

Give reviewers a picture of a change before they read the diff.

CodePicture turns a repository, and a pull request against it, into a diagram that
shows which components exist, how they call each other, and which of them the PR
touches. The goal is to answer "what does this code do and what else does it affect?"
in seconds instead of minutes of scrolling.

> **Status:** design stage. Nothing is implemented yet. This README is the spec;
> open an issue or comment on the PR to change it.

## Problem

- Diffs are linear lists of files. Reviewers have to rebuild the structure in their head.
- It is hard to see the blast radius of a change: who calls the function that changed?
- Large PRs get rubber-stamped because the cost of understanding them is too high.

## Goals (v0)

1. **Repo map:** a module-level dependency graph of a Python repository.
2. **Call graph:** a function/class-level view inside the modules that matter.
3. **PR overlay:** highlight the functions a PR adds, changes, or deletes, plus their
   direct callers and callees (one hop).
4. **Zero-setup viewing:** output renders natively on GitHub, so reviewers need no extra tool.

## Non-goals (v0)

- Languages other than Python (planned later, see Roadmap).
- Runtime tracing or dynamic dispatch resolution. v0 is static analysis only.
- A hosted service or web UI.
- Perfect call resolution. Best effort is acceptable if it is clearly labelled.

## Users and use cases

| User | Wants to | CodePicture gives |
|------|----------|-------------------|
| Reviewer | Understand a PR quickly | PR overlay diagram in a PR comment |
| Approver / lead | Judge risk before merging | Count and list of impacted callers |
| New contributor | Learn the codebase layout | Repo map |

## Inputs

- **Repository:** a local path (checked-out working tree).
- **PR / diff (optional):** either a base and head git ref (`--base main --head HEAD`),
  or a unified diff file. GitHub PR numbers come later via the Action.

## Outputs

- **Mermaid** (`.md` / `.mmd`): default. GitHub renders Mermaid code blocks in
  Markdown, issues, and PR comments ([GitHub docs](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams)).
- **JSON graph:** nodes and edges, for other tools and for tests.
- **Graphviz DOT / SVG (later):** for graphs too large for Mermaid to stay readable.

Example of the intended PR overlay:

```mermaid
flowchart LR
  subgraph billing
    calc_total:::changed --> apply_discount
    calc_total --> tax_rate:::added
  end
  submit_order["checkout.submit_order"] --> calc_total
  invoice_view["api.invoice_view"] --> calc_total
  classDef changed fill:#ffe08a,stroke:#b58900
  classDef added fill:#b7eb8f,stroke:#389e0d
```

## How it works

1. **Collect files:** walk the repo, respect `.gitignore`, skip tests and vendored code by flag.
2. **Parse:** use Python's built-in [`ast`](https://docs.python.org/3/library/ast.html)
   module to collect modules, classes, functions, imports, and call sites.
3. **Resolve:** map imports and call names to definitions inside the repo.
   Unresolved calls (external libraries, dynamic attributes) are dropped or grouped.
4. **Diff mapping:** run `git diff base...head`, take changed line ranges, and map
   them to the enclosing function or class using AST line numbers.
5. **Select:** keep changed nodes plus one hop of callers and callees, with a node cap
   so the diagram stays readable. Collapse the rest to module level.
6. **Render:** emit Mermaid (and JSON).

## Interfaces

CLI (planned):

```bash
codepicture map  PATH                       # repo/module map
codepicture diff PATH --base main --head HEAD   # PR overlay
  --format mermaid|json   --max-nodes 40   --depth 1
```

GitHub Action (planned, after the CLI): run on `pull_request`, post or update a single
comment with the PR overlay diagram.

## Tech choices

| Choice | Pick | Why | Trade-off |
|--------|------|-----|-----------|
| Language | Python 3.11+ | Matches the repo setup; `ast` is in the stdlib | Slower than a compiled tool on huge repos |
| Parser | stdlib `ast` | No dependencies, exact for Python | Python only; later languages need [tree-sitter](https://tree-sitter.github.io/tree-sitter/) |
| Output | Mermaid first | Renders on GitHub with no setup | Gets cluttered past a few dozen nodes, so we cap and collapse |
| Packaging | `pyproject.toml`, CLI entry point | Standard, pip-installable | None notable |
| Tests | pytest with small fixture repos | Deterministic graph snapshots | Fixtures need upkeep |

## Known risks and edge cases

- **Dynamic Python:** `getattr`, decorators, monkey-patching, and duck typing make calls
  unresolvable statically. Mark these edges as "unresolved" rather than guessing.
- **Big PRs / big repos:** diagrams become unreadable. Mitigate with node caps,
  module-level collapsing, and a summary table of the overflow.
- **Renames and moves:** git rename detection may miss heavy edits; treat as delete + add.
- **Security in the Action:** PRs from forks must not get write tokens. Use the
  `pull_request` event (read-only for forks) and only comment where allowed.

## Roadmap

1. **v0.1:** CLI `map` for Python, Mermaid + JSON output, tests.
2. **v0.2:** CLI `diff` with PR overlay and one-hop impact.
3. **v0.3:** GitHub Action that comments the diagram on PRs.
4. **Later:** more languages via tree-sitter, SVG output, per-commit views within a PR.

## Open questions

- Which repos should we test on first (an internal Luna.AI Lab repo, or a known open-source one)?
- Should the Action comment on every PR, or only when asked (label or command)?
- Is module-level or function-level the better default view for reviewers?

## License

MIT, see [LICENSE](LICENSE).
