# ADR 0004: edge labels with arguments, signatures and returns

- **Status:** Accepted
- **Date:** 2026-12-19
- **Deciders:** Emre
- **Amends:** [ADR 0002](0002-v0.1-implementation-decisions.md) Decision 7 (HTML viewer)
  and the edge rendering in the README

## Context

Edges only said "A calls B". Reviewers also want to see what flows along a call: the
inputs and what comes back. Stdlib `ast` sees source text, not runtime types, so a label
can only use what the code states.

## Decision 1: content is call-site arguments plus the callee signature

Options: callee signature only; call-site arguments plus the callee's annotated return;
both. **Decision: both** (Emre).

- Line 1: the arguments as written at the first call site, in source order
  (`cart.items, rate=0.2`, `no args`), plus `(+N more calls)` when the caller calls the
  callee more than once.
- Line 2: the callee's signature without `self`/`cls`, with parameter annotations and
  without defaults: `(items: list[Item], *, rate: float) → Decimal`.
- Constructors (`Foo()` → `Foo.__init__`, or `Foo` with no `__init__`) return `Foo`.
- "Likely" edges carry the same label after the word `likely`.

## Decision 2: labels in Mermaid and HTML, on by default

Options: labels in Mermaid and HTML with a toggle; HTML tooltips only. **Decision: labels
in both** (Emre).

- Mermaid: `A -->|"args<br>signature"| B` (`-.->|"likely<br>..."|` for likely edges).
- HTML: a **Labels** button toggles them without reloading.
- `edge_labels = true` in `[tool.codepicture]`; `--no-edge-labels` turns them off.
- Clutter control: each line is cut to 40 characters; edges into collapsed module boxes
  and module-level map edges have no labels; the 40-node cap is unchanged.

## Decision 3: infer missing return types, marked `~`

Options: show only annotated returns; infer from simple `return` statements. **Decision:
infer** (Emre), marked so it is never mistaken for a declared type.

- A return annotation wins and is shown as written.
- Otherwise the `return` statements of the function itself (not nested functions or
  lambdas) are read in source order, and the distinct results are joined with `|` (at
  most three, then `...`), prefixed with `~`:
  - literals: `~int`, `~str`, `~list`, `~dict`, `~set`, `~tuple`, `~bool` (comparisons,
    `not`), `~None`;
  - a call: `~Box` for a capitalised name (likely a class), `~helper()` otherwise;
  - a name or attribute: `~total`, `~self.size`;
  - arithmetic with a float literal: `~float`; other arithmetic takes the left side;
  - anything else: `~?`.
- A function with `yield` is `~generator`. A function without any `return` value is
  `→ None` (not inferred: that is what Python returns).

## Consequences

- Reviewers see data flow without opening the code, at the cost of wider diagrams. The
  toggle and the flag cover cases where labels get in the way.
- Inferred returns are hints, clearly marked. Real type inference (Jedi or Pyright) stays
  on the "Later" list.
- The v0.3 PR comment will inherit labels from the Mermaid renderer.
