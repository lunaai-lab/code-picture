# ADR 0006: `/code-picture` in Claude Code and GitHub Copilot

- **Status:** Accepted
- **Date:** 2026-12-20
- **Deciders:** Emre
- **Amends:** [ADR 0003](0003-local-worktree-and-claude-code-command.md) Decision 2
  (`/code-picture` Claude Code skill) and Decision 4 (v0.2 scope)

## Context

ADR 0003 specs `/code-picture` (v0.2, not built yet) as a thin Claude Code skill that passes
its arguments to the `codepicture` CLI. Emre wants the same command in **GitHub Copilot** too.

The v0.2 spec is Claude-only in four places:

| Spec item | Why it is Claude-only |
|-----------|-----------------------|
| `$ARGUMENTS` in the skill body | Claude Code placeholder. Copilot docs don't define it. |
| `allowed-tools: Bash(codepicture *)` | Claude Code permission syntax. Copilot skills document only whole tool kinds such as `shell`. |
| `~/.claude/skills` install path | Copilot reads personal skills from `~/.copilot/skills` or `~/.agents/skills`, not `~/.claude/skills`. |
| Name and docs say "Claude Code command" | Naming only. |

The rest (thin wrapper, pass-through flags, temp output folder, Mermaid + summary + HTML
path, missing-CLI message) does not depend on the platform.

### What each platform supports (checked 2026-12-20)

Copilot and Claude Code now share one skill format, the
[Agent Skills open standard](https://github.com/agentskills/agentskills): a folder with a
`SKILL.md` that has YAML frontmatter (`name`, `description`, ...) and Markdown instructions.

| | Claude Code | Copilot CLI | VS Code Copilot Chat | Copilot cloud agent |
|---|---|---|---|---|
| Project skills | `.claude/skills` | `.github/skills`, `.claude/skills`, `.agents/skills` | `.github/skills` (see note) | same as CLI |
| Personal skills | `~/.claude/skills` | `~/.copilot/skills`, `~/.agents/skills` | `~/.copilot/skills` | n/a |
| `/name` command | yes | yes | yes | no, picks skills by description |
| Arguments | `$ARGUMENTS`; else appends `ARGUMENTS: <input>` | text in the prompt | text after `/name` | n/a |
| `disable-model-invocation`, `argument-hint` | yes | not documented | yes | not documented |
| Pre-approve one command | `Bash(codepicture *)` | only `shell` (all commands) in a skill | not documented | only `shell` |

Sources: [Claude Code skills](https://code.claude.com/docs/en/skills),
[About agent skills (GitHub)](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills),
[Add skills to Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills),
[Create skills for the cloud agent](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/cloud-agent/create-skills),
[VS Code agent skills](https://code.visualstudio.com/docs/agent-customization/agent-skills),
[VS Code agent skills reference](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference),
[Allowing tools in Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/allowing-tools).

Note on VS Code: its reference lists "a supported project and personal location for each
harness, not every directory it recognizes", so `.claude/skills` may also work in Copilot
sessions there. Its deprecated **Local** harness reads `.claude/skills` and `~/.claude/skills`
too, but is removed in February 2027.

**VS Code prompt files** (`.github/prompts/*.prompt.md`) are the older way to add a Copilot
slash command. They run only in the Local harness, which is removed in February 2027, and VS
Code says to convert them to skills
([prompt files](https://code.visualstudio.com/docs/agent-customization/prompt-files)).
They are not used here.

All of the above is version-dependent and moving fast. Re-check the sources when v0.2 is built.

## Decision 1: one shared `SKILL.md` for both platforms

- **One source file:** `src/codepicture/assets/skill/code-picture/SKILL.md` (was
  `assets/claude/SKILL.md`). No per-platform copies, prompt files or shims in the repo.
- **Portable body:** no `$ARGUMENTS`. The body says "the user's arguments are the text after
  `/code-picture`". Claude Code appends that text as `ARGUMENTS: <input>` when the body has no
  placeholder; Copilot passes it in the prompt. Everything else in the body is plain
  instructions: check `codepicture` is on `PATH`, run it with the user's flags (or `map`),
  reply with the Mermaid block, a short summary and the HTML path.
- **Frontmatter:**

  ```yaml
  ---
  name: code-picture
  description: Draw a call-graph picture of the current Python changes with the codepicture CLI. Use only when the user types /code-picture.
  argument-hint: "[map] [--base REF] [--style clean|sketch] [--open] ..."
  disable-model-invocation: true
  allowed-tools: Bash(codepicture *)
  ---
  ```

  - `name`, `description`: Agent Skills standard; required by Copilot.
  - `argument-hint`, `disable-model-invocation`: honoured by Claude Code and VS Code.
    `disable-model-invocation` keeps the agent from drawing diagrams unasked.
  - `allowed-tools: Bash(codepicture *)`: Claude Code pre-approves only the `codepicture`
    command. Copilot names its shell tool `shell`, so this value pre-approves nothing there
    and Copilot asks before each run (Decision 3).
- **Platform check (v0.2 PR, manual):** install with `install-skill --agent all` and confirm
  in Claude Code, Copilot CLI and VS Code Copilot Chat that `/code-picture` appears once,
  arguments arrive, the Claude-only keys cause no error, and the skill runs. Record the
  client versions in the PR. If a Copilot client rejects a Claude-only key, fall back to a
  generated Copilot copy without that key (same body, written by `install-skill`).

## Decision 2: supported surfaces

| Surface | v0.2 support |
|---------|--------------|
| Claude Code (CLI, IDE, desktop) | Supported, as in ADR 0003 |
| GitHub Copilot CLI | Supported |
| VS Code Copilot Chat (agent mode) | Supported |
| JetBrains Copilot agent mode | Best effort: same skill, not tested |
| Copilot cloud agent | Not supported. It has no `/` command and picks skills by itself; PR pictures are the v0.3 Action's job |
| VS Code prompt files | Not used (Local harness removed February 2027) |

## Decision 3: permissions

- **Claude Code:** unchanged. `Bash(codepicture *)` runs the CLI without a prompt, and
  nothing else.
- **Copilot:** no pre-approval. Copilot skills can only pre-approve a whole tool kind such as
  `shell`, which would let any command run unasked. GitHub's docs warn against that, so the
  user confirms each run.
- **Opt-in for Copilot CLI users:** the README documents
  `copilot --allow-tool='shell(codepicture:*)'`, which allows only `codepicture`
  ([allowing tools](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/allowing-tools)).

## Decision 4: installation

> **Amended by [ADR 0008](0008-code-picture-for-gemini-and-antigravity.md):** `install-skill`
> also supports `gemini` and `antigravity` (`--agent claude|copilot|gemini|antigravity|all`),
> `--scope project --agent all` writes `.claude/skills/` and `.agents/skills/`, and this repo
> dogfoods both directories.

`codepicture install-skill [--agent claude|copilot|all] [--scope user|project] [--force]`

| `--agent` | `--scope user` (default) | `--scope project` |
|-----------|--------------------------|-------------------|
| `claude` | `~/.claude/skills/code-picture/SKILL.md` | `<repo>/.claude/skills/code-picture/SKILL.md` |
| `copilot` | `~/.copilot/skills/code-picture/SKILL.md` | `<repo>/.github/skills/code-picture/SKILL.md` |
| `all` (default) | both of the above | `<repo>/.claude/skills/code-picture/SKILL.md` only |

- `--scope project --agent all` writes **one** copy in `.claude/skills`, which Claude Code,
  Copilot CLI and the cloud agent all read. Two copies could list `/code-picture` twice in
  Copilot CLI. If the platform check shows VS Code Copilot sessions don't read
  `.claude/skills`, `all` also writes `.github/skills`.
- Overwrite protection and `--force` are unchanged from ADR 0003, per file.
- The output names every path written, and for Copilot reminds the user to run
  `/skills reload` (Copilot CLI) or reload the VS Code window.
- This repo dogfoods the skill in `.claude/skills/code-picture/` only.

## Consequences

- One skill file, one test file. `test_skill.py` gains cases for each `--agent` and scope
  path, and checks that the packaged `SKILL.md` has no `$ARGUMENTS` and has valid
  Agent Skills frontmatter (`name` matches the folder, lowercase and hyphens, ≤ 64 chars;
  `description` ≤ 1024 chars).
- Docs say "`/code-picture` command" instead of "Claude Code command".
- Copilot users get a confirmation prompt per run unless they opt in.
- Risk: Copilot's handling of Claude-only frontmatter keys and of text after `/name` is not
  documented. The v0.2 platform check covers it, with the fallback in Decision 1.

## Implementation notes (milestone 2 PR)

- **No temp-folder argument in the skill.** Agents cannot portably create a temp folder with
  only `codepicture` allowed, so the CLI does it: several `--format`s without `--out` write to
  a fresh `codepicture-*` temp folder (as `--open` already did) and also print the Mermaid on
  stdout. The skill runs
  `codepicture diff . --head WORKTREE --format mermaid --format html <arguments>`.
- **Impact summary from the CLI.** Whenever files are written, stderr lists changed, added and
  deleted functions, affected callers, callees, and unchanged callers of deleted code. The
  skill's summary is built from these lines, so it does not depend on the agent reading the
  Mermaid correctly.
- **Upgrades:** `install-skill` cannot tell an older packaged copy from a local edit, so both
  need `--force`.
- **Platform check** (Decision 1): not run from the build container, which has no signed-in
  Claude Code or Copilot. Pending a manual run before release; the fallback stays as written.
