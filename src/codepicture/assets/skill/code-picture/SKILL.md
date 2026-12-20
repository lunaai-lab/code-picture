---
name: code-picture
description: Draw a call-graph picture of the current code changes (Python, Java, C#, Rust) with the codepicture CLI. Use only when the user types /code-picture.
argument-hint: "[map] [--base REF] [--style clean|sketch] [--open] ..."
disable-model-invocation: true
allowed-tools: Bash(codepicture *)
---

# /code-picture

Show the user a picture of their current code changes: what changed, what calls it, and
what it calls. It covers committed branch work plus staged, unstaged and new untracked files,
compared with the default branch. Only run the `codepicture` CLI; never edit files.

The user's arguments are the text after `/code-picture`. It may be empty.

## 1. Check the CLI

Run `codepicture --version`. If the command is not found, tell the user:

> `codepicture` is not installed. Install it from
> https://github.com/lunacloud-ai-dev/code-picture#quick-start, then run `/code-picture` again.

Then stop. Do not install anything yourself.

## 2. Run it

Run exactly one command from the repository root, with the user's arguments appended unchanged:

- Arguments start with `map`: `codepicture map . --format mermaid --format html <rest of the arguments>`
- Otherwise: `codepicture diff . --head WORKTREE --format mermaid --format html <arguments>`

Without `--out`, the CLI writes the files to a new temp folder (never into the repo), prints
the Mermaid diagram on stdout, and prints the file paths and an impact summary on stderr. If
the user passed `--out DIR`, the Mermaid is in `DIR/diff.mmd` (or `DIR/map.mmd`) instead.

If the command fails, show its error message and stop. Exit code 2 means a bad flag or
config, 1 a git problem (for example no default branch: suggest `--base <branch>`).

## 3. Reply

Keep the reply short, in this order:

1. The Mermaid diagram from stdout, unchanged, in a fenced `mermaid` code block.
2. A summary of two to five sentences, from the `codepicture:` lines on stderr: what changed
   (changed, added, deleted), which callers are affected, and what the changes call. If
   there is an "Unchanged callers of deleted code" line, lead with it: that code still calls
   something that is gone and will likely break. Mention the unresolved-call and skipped-file
   counts when they are not zero; unresolved calls mean the picture can miss edges. Dashed
   edges are "likely" calls matched by method name only.
3. The path of the HTML file, which is the zoomable view. Say it opens in any browser, offline.

If the summary says no functions changed, say so in one line and skip the diagram.
