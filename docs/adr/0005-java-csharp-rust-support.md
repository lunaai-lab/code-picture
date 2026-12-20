# ADR 0005: Java, C# and Rust support

- **Status:** Accepted (2026-12-20, with the LanguageParser refactor PR)
- **Date:** 2026-12-19
- **Deciders:** Emre
- **Amends:** [ADR 0001](0001-v0-scope-and-architecture.md) (non-goal "languages other than
  Python", parser and core-dependency choices) and [ADR 0003](0003-local-worktree-and-claude-code-command.md)
  Decision 4 (release order: rendered files move from v0.4 to v0.7)

## Context

CodePicture is Python-only. The v0.1 code (PR #8) parses with stdlib `ast`, names nodes
by dotted module path, and resolves calls in tiers: imports and names (solid), `self`/`cls`/
`super` along base classes (solid), a unique-method-name fallback (dashed "likely"), and an
unresolved count for the rest.

Emre wants **Java, then C#, then Rust**, in that order. Most of the graph, diff-mapping,
selection and rendering code is language-neutral. The parser, the resolver, the module-name
rule and the denylist are not.

## Decision 1: parse with tree-sitter, shipped as optional extras

- New languages use [py-tree-sitter](https://pypi.org/project/tree-sitter/) with the
  official per-language grammar wheels:
  [tree-sitter-java](https://pypi.org/project/tree-sitter-java/),
  [tree-sitter-c-sharp](https://pypi.org/project/tree-sitter-c-sharp/),
  [tree-sitter-rust](https://pypi.org/project/tree-sitter-rust/). All are MIT and publish
  wheels for Linux, macOS and Windows.
- Extras: `codepicture[java]`, `codepicture[csharp]`, `codepicture[rust]`, and
  `codepicture[all]`. Versions are pinned exactly in the extras, and CI hash-locks them like
  every other tool.
- **Python stays on stdlib `ast`.** The core package keeps zero runtime dependencies, and
  Python output does not change.
- Code is still only parsed, never compiled, imported or run.

Rejected:

- Real compilers (JavaParser, Roslyn, rust-analyzer): more accurate, but each needs its own
  runtime (JVM, .NET, Rust toolchain) and usually a build of the target repo.
- `tree-sitter-language-pack`: one large bundle with versions we can't pick one at a time,
  and Linux wheels that need glibc 2.38 or newer.

## Decision 2: release order

| Release | Content |
|---------|---------|
| v0.1 | CLI (PR #8) |
| v0.2 | `/code-picture` Claude Code command |
| v0.3 | GitHub Action, plus the language-neutral refactor (Decision 7) |
| **v0.4** | **Java** |
| **v0.5** | **C#** |
| **v0.6** | **Rust** |
| v0.7 | SVG, PNG, PDF (was v0.4) |

The Action ships first because the pilot's reviewer feedback is the success metric, and it
runs on Python repos.

## Decision 3: node identity and collapse boxes

- **The collapse box is the file, for every language.** Diffs are per file, so the boxes
  line up with what a reviewer sees in the PR. Python's dotted-module boxes are already one
  per file, so nothing changes for Python.
- Node ids use each language's native qualified name. The renderer already escapes ids.

| Language | Function node id | Notes |
|----------|------------------|-------|
| Java | `com.acme.billing.Invoice.total` | Package from the `package` declaration, not the path. Nested and inner classes use `Outer.Inner`. |
| C# | `Acme.Billing.Invoice.Total` | Namespace from `namespace` blocks or file-scoped `namespace X;`. One file can hold several namespaces. |
| Rust | `crate::billing::invoice::total` | Module path from the file path (`src/billing/invoice.rs`, `mod.rs`) plus inline `mod x { }` blocks. Methods are `Type::method`. |

- **C# `partial` classes** become one class node that spans several files. A change in any
  part marks that part's methods, not the whole class.
- **Rust `#[path = "..."]`** and macro-generated items (`macro_rules!`, derives, proc
  macros) are not followed. Calls into them count as unresolved.
- **Module-level code** maps like Python: Java/C# field initialisers and static blocks map to
  their class, and file-level items such as `use`/`using`/`import` map to one "module-level
  changes" node per file.

## Decision 4: call resolution

Same tiers as Python, plus a **declared-type tier** for receivers:

1. Names, imports (`import`, `using`, `use`) and qualified paths that point at repo
   definitions: solid edge.
2. `this.m()`, `base.m()`, `super.m()`, `Self::m()` along statically known base classes
   and interfaces: solid edge.
3. **Declared type:** `x.m()` resolves solidly when `x` is a field, parameter or local with
   an explicit type that is a repo type, or a local initialised with `new T(...)` / a struct
   literal `T { .. }` (Java/C# `var`, Rust `let`). The type is looked up through the file's
   imports.
4. Constructors: `new T(...)` links to `T`'s constructor, or to `T` when it has none.
5. External types (JDK, BCL, `std`, third-party): external, not counted.
6. Unknown receivers: a "likely" edge when exactly one repo method has that name and the
   name is not denylisted.
7. Everything else is unresolved and counted. Nothing is guessed silently.

Rules for overloading and dispatch:

- **Overloads** (Java, C#) merge into one node per method name and class. Picking an
  overload needs argument types, which is out of scope.
- **Interface and virtual calls** link to the declared type's method (solid). Overrides in
  subclasses are not drawn; that is dynamic dispatch.
- **Rust trait methods:** a call on a known type links to its `impl` (solid). A trait-method
  call with more than one repo `impl` and an unknown receiver gets "likely" edges to each.
  These count toward the 40-node cap like any other edge.
- No generics resolution, no type inference beyond `new`/struct literals, and no lambdas,
  closures or method references.

## Decision 5: configuration and language detection

- **Config file:** `[tool.codepicture]` in `pyproject.toml`, **or** a root
  `.codepicture.toml` with the same keys and no `tool.` prefix. If both define settings,
  the run stops with a config error (exit 2), so the two can't disagree.
- **Detection by extension:** `.py`, `.java`, `.cs`, `.rs`. The new optional key
  `languages = ["python", "java"]` limits which languages run. The default is every language
  whose parser is available.
- **Missing extra:** files for a language whose extra is not installed are skipped. The rest
  of the picture is still drawn, and the footer says, for example,
  "12 Java files skipped: install `codepicture[java]`". Exit code 0, as for unreadable files.
- Cross-language calls (JNI, P/Invoke, FFI, Python calling Rust) are not drawn.

## Decision 6: default excludes and denylists

- Built-in default excludes: `target/`, `build/`, `bin/`, `obj/`, `*.Designer.cs`,
  `*.g.cs`, `*.g.i.cs`, `*.generated.cs`. User `exclude` adds to them, and
  `exclude_defaults = false` turns them off.
- Test code stays in, because reviewers review it.
- Each language gets a curated denylist for the "likely" tier, the same way Python uses
  `dir()` of builtins:
  - Java: `Object`, `String`, collection and stream methods (`get`, `add`, `put`, `size`,
    `stream`, `map`, `filter`, `equals`, `hashCode`, `toString`, and so on).
  - C#: `object`, `string`, collection and LINQ methods (`Add`, `Select`, `Where`, `ToList`,
    `Dispose`, `ToString`, and so on).
  - Rust: common `std` trait and type methods (`clone`, `into`, `from`, `unwrap`, `expect`,
    `iter`, `map`, `collect`, `len`, `push`, `as_ref`, `fmt`, and so on).
- `denylist_extra` applies to all languages.

## Decision 7: PRs and tests

- **Refactor PR first**, in the v0.3 timeframe: Python moves behind a `LanguageParser`
  interface (file extensions, `parse(path, source) -> ModuleInfo`, `resolve`, denylist,
  default excludes). There is no output change, and existing tests pass unchanged.
- Then **one PR per language**: Java (v0.4), C# (v0.5), Rust (v0.6). Each one adds the
  parser, resolver rules, denylist, extra, fixtures, README section and changelog entry.
- **Tests use hand-written fixture repos only:** `tests/fixtures/<lang>/`, with graph
  snapshot tests for every rule above (overloads, partials, nested classes, `mod` trees,
  trait impls, declared types, missing extra). No real-repo smoke test.
- CI installs `codepicture[all]`, so the 95% line and branch coverage gate covers every
  language. One extra CI job installs the core only and checks the "missing extra" path.
- The Action's example workflow widens `paths` to `**.java`, `**.cs` and `**.rs` in the
  matching language PR.

## Decision 8: edge labels in the new languages

[ADR 0004](0004-edge-labels.md) (edge labels, PR #9) applies unchanged: line 1 shows the
call-site arguments as written, line 2 the callee signature.

- Java, C# and Rust signatures state their types, so line 2 uses the declared parameter and
  return types (`(Item[] items, double rate) → BigDecimal`, Rust `-> Result<Total, Error>`).
  ADR 0004's `~` return inference is not needed for these languages.
- A merged overload node (Decision 4) shows the first declared overload plus
  `(+N overloads)`.
- Receivers (`this`, `&self`, `&mut self`) are left out, as `self`/`cls` are in Python.

## Consequences

- Positive: a pure `pip install` still works on all three CI operating systems, with no
  JVM, .NET or Rust toolchain needed.
- Positive: Python users install nothing new, and their output doesn't change.
- Negative: without full type inference, many chained calls (`a.b().c()`) and calls on
  generic or inferred types stay "likely" or unresolved in Java and C#. The unresolved count
  makes that visible. If pilot feedback asks for more, a compiler-backed resolver can be
  added per language later.
- Negative: grammar wheels follow their own release schedules. Dependabot and the
  hash-locked CI files keep them pinned and reviewed.
- Risk: tree-sitter grammars recover from syntax errors instead of failing. Any file whose
  tree has an `ERROR` node is skipped and counted, the same way Python syntax errors are,
  so partial parses never produce a misleading picture.
