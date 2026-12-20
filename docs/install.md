# Installing codepicture

`scripts/install.py` installs, upgrades and uninstalls the `codepicture` CLI for the current
user on macOS, Linux and Windows. It needs Python 3.11 or newer and nothing else: no pip on
the system Python, no pipx, no uv, no admin rights. `install.sh` (macOS, Linux) and
`install.ps1` (Windows) are thin wrappers that find a suitable Python and run it.

Every GitHub Release from the next one on ships `install.py`, `install.sh` and `install.ps1`
as assets, listed in its `SHA256SUMS`. Until then, use them from a checkout of this repo.

## Use

macOS and Linux:

```bash
curl -fsSLO https://github.com/lunaai-lab/code-picture/releases/latest/download/install.py
python3 -I install.py                 # install the latest release
python3 -I install.py --upgrade       # move to the latest release (no-op when current)
python3 -I install.py --uninstall     # remove it
```

Windows (PowerShell):

```powershell
Invoke-WebRequest https://github.com/lunaai-lab/code-picture/releases/latest/download/install.py -OutFile install.py
py -3 -I install.py
py -3 -I install.py --upgrade
py -3 -I install.py --uninstall
```

From a checkout: `sh scripts/install.sh [options]`, or
`powershell -ExecutionPolicy Bypass -File scripts\install.ps1 [options]`.
`-I` keeps Python from importing stray files from the download folder.

| Option | Effect |
|---|---|
| `--version X.Y.Z` | Install that release instead of the latest |
| `--wheel FILE` | Install a wheel you already have (offline). Checked against `SHA256SUMS` next to it, or `--checksums FILE`; without one it warns that it could not verify |
| `--upgrade` | Needs an existing install. No-op when already on that version; refuses to go back a version without `--force` |
| `--uninstall` | Removes the launcher, the private venv, the install record and (Windows) the PATH entry it added |
| `--force` | Reinstall the same version, or downgrade |
| `--home DIR`, `--bin-dir DIR` | Install somewhere else (also `CODEPICTURE_HOME`, `CODEPICTURE_BIN_DIR`) |
| `--no-modify-path` | Windows: do not add the launcher folder to the user PATH |
| `--quiet` | Print errors only |

Exit codes: `0` ok, `1` install failed (download, checksum, venv or pip), `2` usage error.

## What it does

1. Finds the release: downloads `SHA256SUMS` from
   `github.com/lunaai-lab/code-picture/releases/{latest/download | download/vX.Y.Z}`, takes the
   one `codepicture-X.Y.Z-py3-none-any.whl` it lists, downloads that wheel from the same tag and
   checks its SHA-256. The repository is public, so no token is needed.
2. Creates a fresh venv `<home>/venv-<version>-<id>` with the Python that runs the script and
   installs the wheel with `pip --no-index --no-deps`. The package has no dependencies, so
   nothing comes from PyPI. It then runs `python -I -m codepicture --version` and checks the
   output before switching over.
3. Writes the launcher, then `<home>/install.json` (version, venv, launcher, PATH entry,
   components), then deletes older venvs. A failure before the launcher is written leaves the
   previous install untouched.

| | macOS / Linux | Windows |
|---|---|---|
| Home | `$XDG_DATA_HOME/codepicture` or `~/.local/share/codepicture` | `%LOCALAPPDATA%\codepicture` |
| Launcher | `~/.local/bin/codepicture` (`/bin/sh` script) | `<home>\bin\codepicture.cmd` |
| PATH | Not changed: prints a hint when `~/.local/bin` is not on PATH. Shell rc files are never edited | Adds the launcher folder to the user PATH (`HKCU\Environment`), keeping its registry type; uninstall removes only that entry |

The launcher runs `<venv python> -I -m codepicture`. Isolated mode means a repository you
analyse can never shadow the package or the standard library with its own files (for example a
`codepicture/` or `ast.py` in the folder you run it from), and `PYTHON*` variables are ignored.

## Safety rules

- Downloads only from `https://github.com/lunaai-lab/code-picture/releases/` (enforced in
  code). This is an explicit opt-in command; the CLI itself still makes no network calls.
- `SHA256SUMS` comes from the same release, so the check catches corrupted or truncated
  downloads, not a compromised release. To check provenance as well, verify the wheel with
  `gh attestation verify <wheel> --repo lunaai-lab/code-picture` and install it with `--wheel`.
- A launcher is overwritten or removed only if it carries the installer's marker line; any
  other `codepicture` file in the bin folder is left alone and reported.
- Uninstall deletes only what the installer created (`venv-*`, `install.json`, the Windows
  `bin` folder when empty, then the home folder when empty).
- The `.cmd` launcher passes arguments through `cmd.exe`, which expands `%VAR%` in them.
  Normal `codepicture` arguments are unaffected.

## Later: the `/code-picture` command (milestone 2)

`install.json` records `components` (`["cli"]` today). The `/code-picture` milestone can add
a component for the Claude Code / Copilot command, installed and removed by the same script, which calls the
recorded venv's Python the way the launcher does.

## Tests

`tests/test_install.py` (every OS in the `test` matrix) covers the logic and one real venv
install. The `installer` CI job runs `tests/e2e_install.py` on Ubuntu, macOS and Windows with
Python 3.11 and 3.14. It goes through the wrappers with a freshly built wheel, checks the
Windows PATH entry, and installs and removes the latest GitHub Release.
