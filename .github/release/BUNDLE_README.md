# CodePicture {{VERSION}}

CodePicture turns a Python git diff (or a whole repository) into a call-graph diagram:
Mermaid text and a self-contained, zoomable HTML page that works offline. It shows which
functions a change adds, changes or deletes, who calls them, and what they call.

Project site: https://lunacloud-ai-dev.github.io/code-picture/ ·
Source and issues: https://github.com/lunacloud-ai-dev/code-picture

## What is in this folder

| File | What it is |
|---|---|
| `install.py` | Installs, upgrades and uninstalls the `codepicture` command for your user |
| `install.sh`, `install.ps1` | Wrappers that find Python 3.11+ and run `install.py` (macOS/Linux, Windows) |
| `codepicture-{{VERSION}}-py3-none-any.whl` | The package. `install.py` installs this file |
| `codepicture-{{VERSION}}.tar.gz` | The source distribution |
| `requirements-extras.txt` | Pinned SHA-256 hashes of the Java, C# and Rust parsers (`--extras`) |
| `SHA256SUMS` | Checksums of the files above; `install.py` checks the wheel against it |
| `LICENSE` | MIT |

## Install

Needs Python 3.11 or newer, nothing else (no admin rights, no pip on the system Python).
Run this in this folder:

```bash
python3 -I install.py            # macOS, Linux   (or: sh install.sh)
py -3 -I install.py              # Windows        (or: powershell -ExecutionPolicy Bypass -File install.ps1)
```

It installs the wheel from this folder into a private environment, checks it against
`SHA256SUMS`, and adds a `codepicture` command:

- macOS, Linux: `~/.local/bin/codepicture`. If that folder is not on your `PATH`, the
  installer prints the line to add.
- Windows: `%LOCALAPPDATA%\codepicture\bin\codepicture.cmd`, added to your user `PATH`. Open a
  new terminal afterwards.

Check it: `codepicture --version` should print `codepicture {{VERSION}}`.

Java, C# or Rust code too? Add the language parsers (tree-sitter), downloaded from PyPI and
checked against the hashes in `requirements-extras.txt`:

```bash
python3 -I install.py --extras java,csharp,rust  # or --extras all; --extras none removes them
```

Without them those files are skipped, with a hint in the diagram's footer. `--upgrade` keeps
the extras you chose.

At the end the installer asks whether to add the CodePicture GitHub Action to one of your
repositories, so its pull requests get a comment with the picture. The default is no. A yes
writes `.github/workflows/codepicture.yml` in the folder you name; commit and push it to turn
the Action on. To answer in advance, or in a script:

```bash
python3 -I install.py --github-action path/to/repo   # or --no-github-action
codepicture install-action path/to/repo              # any time later
```

Prefer your own environment? `pip install codepicture-{{VERSION}}-py3-none-any.whl` works too
(no dependencies).

## Use

```bash
codepicture diff . --head WORKTREE --open          # your uncommitted work, in the browser
codepicture diff . --base main --head HEAD         # Mermaid on stdout
codepicture diff . --out build/picture             # diff.mmd + diff.html
codepicture map . --format html --out build/map    # module map of the whole repo
codepicture help                                   # every command and its options
```

The analysed code is only parsed, never imported or run, and `codepicture` makes no network
calls. Exit codes: `0` ok, `1` git error, `2` usage or config error. Settings can live in
`[tool.codepicture]` in the analysed repo's `pyproject.toml`; command-line flags override them.

## Upgrade

```bash
python3 -I install.py --upgrade                  # downloads and installs the latest release
python3 -I install.py --version X.Y.Z            # or a specific release
```

A repository with the GitHub Action keeps the version it is pinned to. Run
`codepicture install-action path/to/repo` after upgrading to move it.

Upgrading downloads the release's `.zip` and `SHA256SUMS` from GitHub Releases and checks the
zip before installing. It does nothing when you already have that version, and will not move
to an older version without `--force`. Offline? Unpack a newer archive and run its
`install.py` instead.

## Uninstall

```bash
python3 -I install.py --uninstall
```

Removes the command, the private environment, the install record and (Windows) the `PATH`
entry the installer added. Nothing else is touched: to stop the GitHub Action, delete
`.github/workflows/codepicture.yml` in that repository.

More options (`--home`, `--bin-dir`, `--no-modify-path`, `--quiet`): `python3 install.py --help`.

## Known issues and limitations

{{KNOWN_ISSUES}}

Report bugs at https://github.com/lunacloud-ai-dev/code-picture/issues.
