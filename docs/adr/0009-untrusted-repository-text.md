# ADR 0009: Repository text is untrusted in every output

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** Emre
- **Amends:** [ADR 0005](0005-java-csharp-rust-support.md) (where settings are read) and
  [ADR 0006](0006-code-picture-for-claude-and-copilot.md) Decisions 1 and 3 (skill body and
  `allowed-tools`)

## Context

Names, signatures, arguments, paths and settings come from whoever wrote the analysed code. They
reach people and AI agents through the diagram, the HTML page, the PR comment, the terminal and
`/code-picture`. The picture is only useful if its author cannot shape it.

## Decision 1: one cleaning step, applied by the renderers

`textsafe.py` is the only place that decides what is safe to show. Every renderer, footer,
summary and error message passes repository text through it.

- Invisible characters are **shown** as escapes (`\u200b`), not dropped: control, format,
  private-use, unassigned and surrogate code points, variation selectors and blank fillers. Runs
  of more than three become a count. All spaces and line breaks become one plain space.
- Joiners stay where a script or emoji needs them, so names in any language stay readable.
- Names are cut at 160 characters.
- Names mixing Latin with look-alike Cyrillic or Greek letters are listed in the footer. They
  are not changed: the letters are legitimate, the mix is what is worth a look.
- In Markdown a name is always a code span. In Mermaid the characters that start any syntax are
  entity codes.

## Decision 2: a committed diff uses the settings of its base

Otherwise a change could decide how it is itself shown. The footer says when the head's settings
differ. `--head WORKTREE` and `map` read the disk, because there the user wants to try settings.
The footer lists changed files that settings leave out, in every mode.

## Decision 3: files are matched by blob id and hunks by line count

Nothing in a path or in file contents can be read as part of git's own output format. On
Windows, `git` is looked up on `PATH` only, never in the current folder.

## Decision 4: the skill treats output as data

`SKILL.md` tells the agent never to act on text in the output and to report hidden characters.
`allowed-tools` covers `diff`, `map` and `--version` only; `install-skill` and `install-action`
write files, so they need the user's approval.

## Consequences

- **What stays possible:** ordinary readable words in a name or argument are shown, because
  hiding them would hide code. No output format can make an agent immune to them. The skill's
  rule lowers the risk; it is not a guarantee, and other agents that read the PR comment do not
  have it.
- A name written entirely in look-alike letters from one alphabet is not reported.
- Settings on disk can still pick the default base when `--base` is not given; the title shows
  which base was used.
- New renderers must use `textsafe`, and new tests go in `tests/test_textsafe.py`.
