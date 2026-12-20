# ADR 0008: `/code-picture` in Gemini CLI and Google Antigravity

- **Status:** Accepted
- **Date:** 2026-12-20
- **Deciders:** Emre
- **Amends:** [ADR 0006](0006-code-picture-for-claude-and-copilot.md) Decisions 2, 3 and 4
  (supported surfaces, permissions, and `install-skill` agent targets)

## Context

[ADR 0006](0006-code-picture-for-claude-and-copilot.md) shipped `/code-picture` as a single
portable [Agent Skills](https://github.com/agentskills/agentskills) `SKILL.md` for Claude Code
and GitHub Copilot. Both **Gemini CLI** and **Google Antigravity** (App, CLI, IDE, IDE
extensions, and Remote Agents) support the same Agent Skills `SKILL.md` standard, so extending
`codepicture install-skill` to cover them needs no separate prompt files or shims.

### What each platform supports (checked 2026-12-20)

| | Gemini CLI | Google Antigravity (App, CLI, IDE, extensions, Remote Agents) |
|---|---|---|
| Project skills | `.gemini/skills` or `.agents/skills` (alias; takes precedence) | `.agents/skills` (legacy `.agent/skills` also recognized) |
| Personal skills | `~/.gemini/skills` or `~/.agents/skills` (alias; takes precedence) | `~/.gemini/config/skills` (App, CLI, IDE); App and CLI also read `~/.agents/skills` (lower priority); CLI also reads `~/.gemini/antigravity-cli/skills` and `~/.gemini/skills` |
| `/name` command | Slash-command / `/skills` invocation; `disable-slash-command` not documented | Yes; automatic unless `disable-slash-command: true` |
| Arguments | Prompt text after command | Text after `/<skill-name>` |
| Pre-approve one command | Policy engine (`commandPrefix`) or "Allow always" prompt; `allowed-tools: Bash(...)` ignored | `/permissions` allowlist (`command(codepicture)`); `allowed-tools: Bash(...)` ignored |
| Reload command | `/skills reload` (or new session) | CLI: `/skills reload`; App: rereads before each turn |

Sources:
[Agent skills (Antigravity)](https://antigravity.google/docs/skills/),
[Customization discovery (Antigravity)](https://antigravity.google/docs/customization-discovery/),
[Agent Skills (Gemini CLI)](https://geminicli.com/docs/cli/skills/),
[Creating Agent Skills (Gemini CLI)](https://geminicli.com/docs/cli/creating-skills/).

Gemini CLI also supports legacy TOML custom commands (`~/.gemini/commands/*.toml`), which are
specific to Gemini CLI. They are not used here because the shared `SKILL.md` follows the open
Agent Skills standard and works in both Gemini CLI and Antigravity.

## Decision 1: reuse the shared `SKILL.md` unchanged

- Keep one source file: `src/codepicture/assets/skill/code-picture/SKILL.md`.
- No edits are needed: it uses valid `name` and `description` frontmatter, omits `$ARGUMENTS`,
  keeps `disable-model-invocation: true`, omits `disable-slash-command` (so Antigravity exposes
  `/code-picture` as a slash command), and passes arguments as prose ("the user's arguments are
  the text after `/code-picture`").
- `allowed-tools: Bash(codepicture *)` stays for Claude Code and pre-approves nothing in Gemini
  CLI or Antigravity.

## Decision 2: supported surfaces

| Surface | Support |
|---------|---------|
| Claude Code (CLI, IDE, desktop) | Supported (ADR 0003, ADR 0006) |
| GitHub Copilot CLI | Supported (ADR 0006) |
| VS Code Copilot Chat (agent mode) | Supported (ADR 0006) |
| JetBrains Copilot agent mode | Best effort (ADR 0006) |
| Gemini CLI | Supported |
| Google Antigravity App | Supported |
| Google Antigravity CLI | Supported |
| Google Antigravity IDE and IDE extensions | Supported |
| Google Antigravity Remote Agents | Supported when committed under `.agents/skills/` |
| Gemini CLI TOML custom commands | Not used (shared `SKILL.md` covers both tools) |

## Decision 3: permissions

- **Claude Code:** unchanged (`Bash(codepicture *)`).
- **Copilot:** unchanged (confirm each run, or `copilot --allow-tool='shell(codepicture:*)'`).
- **Gemini CLI:** confirm each run by default, or choose "Allow always" / configure a policy
  engine rule for `codepicture`.
- **Google Antigravity:** confirm each run by default (under review presets), or add
  `command(codepicture)` to the `/permissions` allowlist.

## Decision 4: installation

`codepicture install-skill [--agent claude|copilot|gemini|antigravity|all] [--scope user|project] [--force]`

| `--agent` | `--scope user` (default) | `--scope project` |
|-----------|--------------------------|-------------------|
| `claude` | `~/.claude/skills/code-picture/SKILL.md` | `<repo>/.claude/skills/code-picture/SKILL.md` |
| `copilot` | `~/.copilot/skills/code-picture/SKILL.md` | `<repo>/.github/skills/code-picture/SKILL.md` |
| `gemini` | `~/.gemini/skills/code-picture/SKILL.md` | `<repo>/.gemini/skills/code-picture/SKILL.md` |
| `antigravity` | `~/.gemini/config/skills/code-picture/SKILL.md` | `<repo>/.agents/skills/code-picture/SKILL.md` |
| `all` (default) | all four user paths above | `<repo>/.claude/skills/code-picture/SKILL.md` and `<repo>/.agents/skills/code-picture/SKILL.md` |

- **`--scope project --agent all` writes two copies, not four:** `.claude/skills/` covers
  Claude Code and Copilot (which also reads `.claude/skills/` and `.agents/skills/`), while
  `.agents/skills/` covers Google Antigravity (all surfaces, including Remote Agents) and
  Gemini CLI (which reads `.agents/skills/` as its cross-tool alias with higher precedence than
  `.gemini/skills/`). Explicit `--agent copilot --scope project` and
  `--agent gemini --scope project` still write `.github/skills/` and `.gemini/skills/`.
- **`--scope user --agent all` writes all four paths:** standalone Antigravity IDE reads
  `~/.gemini/config/skills/` (not `~/.agents/skills/`), while Antigravity App and CLI also read
  `~/.gemini/config/skills/`; Gemini CLI reads `~/.gemini/skills/`; Copilot reads
  `~/.copilot/skills/`; Claude Code reads `~/.claude/skills/`. Antigravity CLI deduplicates
  matching skill names between `~/.gemini/skills/` and `~/.gemini/config/skills/`.
- **Reload hints:** `install-skill` prints agent-specific hints after installing:
  `/skills reload` in Copilot CLI (and reloading the VS Code window), `/skills reload` (or a
  new session) in Gemini CLI, and `/skills reload` in Antigravity CLI (the App rereads skills
  before each turn).
- **Dogfooding:** this repo keeps identical copies in `.claude/skills/code-picture/SKILL.md`
  and `.agents/skills/code-picture/SKILL.md` so Antigravity (including Remote Agents) and
  Gemini CLI discover `/code-picture` directly in this repository.

## Consequences

- One packaged `SKILL.md` serves all four agents without duplication or per-agent generation.
- `tests/test_skill.py` verifies all ten `--agent`/`--scope` combinations, reload hints,
  absence of `disable-slash-command`, and byte equality of both dogfood copies.
- Gemini CLI and Antigravity users confirm shell runs unless they opt in via their tool's
  permission settings.
