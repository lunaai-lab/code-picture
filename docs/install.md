# Installing codepicture

`scripts/install.py` installs, upgrades and uninstalls the `codepicture` CLI for the current
user on macOS, Linux and Windows. It needs Python 3.11 or newer and nothing else: no pip on
the system Python, no pipx, no uv, no admin rights. `install.sh` (macOS, Linux) and
`install.ps1` (Windows) are thin wrappers that find a suitable Python and run it.

## Release archives

Each GitHub Release has exactly three assets: `codepicture-X.Y.Z.zip`,
`codepicture-X.Y.Z.tar.gz` and `SHA256SUMS` (checksums of the two archives). Both archives hold
the same `codepicture-X.Y.Z/` folder:

| File | What it is |
|---|---|
| `install.py`, `install.sh`, `install.ps1` | This installer and its wrappers |
| `codepicture-X.Y.Z-py3-none-any.whl` | The package |
| `codepicture-X.Y.Z.tar.gz` | The source distribution |
| `requirements-extras.txt` | Hash lock of the Java, C# and Rust parsers, read by `--extras` |
| `README.md` | Install, use, upgrade, uninstall, and the known issues of that release |
| `LICENSE`, `SHA256SUMS` | MIT license; checksums of the files above |

The folder's `README.md` is built from `.github/release/BUNDLE_README.md`; its known issues
are the block between the `known-issues` markers in the repository README.

## Use

Download an archive, check it, unpack it, and run the installer in the folder.

macOS and Linux:

```bash
sha256sum --check --ignore-missing SHA256SUMS   # shasum -a 256 -c on macOS
tar -xzf codepicture-X.Y.Z.tar.gz && cd codepicture-X.Y.Z
python3 -I install.py                 # install the wheel in this folder
python3 -I install.py --upgrade       # later: download and install the latest release
python3 -I install.py --uninstall     # remove it
```

Windows (PowerShell):

```powershell
Get-FileHash .\codepicture-X.Y.Z.zip -Algorithm SHA256   # compare with SHA256SUMS
Expand-Archive .\codepicture-X.Y.Z.zip . ; cd codepicture-X.Y.Z
py -3 -I install.py
py -3 -I install.py --upgrade
py -3 -I install.py --uninstall
```

From a checkout (no wheel next to the script, so it downloads the latest release):
`sh scripts/install.sh [options]`, or
`powershell -ExecutionPolicy Bypass -File scripts\install.ps1 [options]`.
`-I` keeps Python from importing stray files from the download folder.

| Option | Effect |
|---|---|
| (none) | Install the wheel next to `install.py` (an unpacked archive), checked against the `SHA256SUMS` beside it. With no wheel there, download the latest release |
| `--version X.Y.Z` | Download and install that release |
| `--wheel FILE` | Install a wheel you already have (offline). Checked against `SHA256SUMS` next to it, or `--checksums FILE`; without one it warns that it could not verify |
| `--extras LIST` | Also install language parsers: any of `java`, `csharp`, `rust`, or `all` (comma-separated). `none` removes them. Without the flag, the extras already installed are kept. Same version with other extras reinstalls without `--force` |
| `--github-action DIR` | Also add the pull request GitHub Action to the git repository in `DIR`, without asking. See [GitHub Action](#github-action) |
| `--no-github-action` | Do not ask about the GitHub Action |
| `--upgrade` | Needs an existing install. No-op when already on that version (and extras); refuses to go back a version without `--force` |
| `--uninstall` | Removes the launcher, the private venv, the install record and (Windows) the PATH entry it added |
| `--force` | Reinstall the same version, or downgrade |
| `--home DIR`, `--bin-dir DIR` | Install somewhere else (also `CODEPICTURE_HOME`, `CODEPICTURE_BIN_DIR`) |
| `--no-modify-path` | Windows: do not add the launcher folder to the user PATH |
| `--quiet` | Print errors only |

Exit codes: `0` ok, `1` install failed (download, checksum, venv or pip), `2` usage error
(including an extra the release does not offer). If the CLI was installed but the GitHub Action
could not be added, the exit code is `1` and the message says so; the install stays.

## What it does

1. Finds the wheel. Run from an unpacked archive with no `--version` or `--upgrade`, it takes
   the wheel next to it and checks it against the `SHA256SUMS` beside it. Otherwise it
   downloads `SHA256SUMS` from
   `github.com/lunacloud-ai-dev/code-picture/releases/{latest/download | download/vX.Y.Z}`, downloads
   the `codepicture-X.Y.Z.zip` it lists from the same tag, checks its SHA-256, and reads the
   wheel out of it (one named member; nothing else is extracted). Releases up to v0.2.1,
   which shipped the wheel as its own asset, are read that way. The repository is public, so
   no token is needed.
2. Creates a fresh venv `<home>/venv-<version>-<id>` with the Python that runs the script and
   installs the wheel with `pip --no-index --no-deps`. The package has no dependencies, so
   nothing comes from PyPI. It then runs `python -I -m codepicture --version` and checks the
   output before switching over.
   With `--extras` (or extras recorded by an earlier install), see [Language extras](#language-extras).
3. Writes the launcher, then `<home>/install.json` (version, venv, launcher, PATH entry,
   components, extras), then deletes older venvs. A failure before the launcher is written leaves the
   previous install untouched.

| | macOS / Linux | Windows |
|---|---|---|
| Home | `$XDG_DATA_HOME/codepicture` or `~/.local/share/codepicture` | `%LOCALAPPDATA%\codepicture` |
| Launcher | `~/.local/bin/codepicture` (`/bin/sh` script) | `<home>\bin\codepicture.cmd` |
| PATH | Not changed: prints a hint when `~/.local/bin` is not on PATH. Shell rc files are never edited | Adds the launcher folder to the user PATH (`HKCU\Environment`), keeping its registry type; uninstall removes only that entry |

The launcher runs `<venv python> -I -m codepicture`. Isolated mode means a repository you
analyse can never shadow the package or the standard library with its own files (for example a
`codepicture/` or `ast.py` in the folder you run it from), and `PYTHON*` variables are ignored.

## Language extras

Java, C# and Rust are parsed with tree-sitter, which ships as platform wheels on PyPI
(`tree-sitter` plus one grammar per language). `--extras java,rust` installs them into the
same private venv, after the codepicture wheel:

1. **Pins** come from the codepicture wheel's own metadata (`Requires-Dist: tree-sitter-java==0.23.5;
   extra == 'java'`), so they always match the version being installed. A requirement that is
   not an exact `==` pin is refused.
2. **Hashes** come from `requirements-extras.txt`, the `uv pip compile --generate-hashes
   --universal` lock that CI tests with (`.github/security/requirements-extras.txt`). Each
   release archive ships it next to the wheel, covered by the archive's `SHA256SUMS`; on
   `--upgrade`/`--version` it is read out of the checked zip. A pin missing from the lock, or
   locked at another version, stops the install. Releases without the file cannot install
   extras.
3. The installer writes the selected pins with their hashes to `<venv>/codepicture-extras.txt`
   and runs `pip install --require-hashes --only-binary :all: --no-deps -r` on it: every
   download must match a locked hash, nothing is built from source, and nothing unpinned is
   pulled in. pip uses your normal index settings (`PIP_INDEX_URL`, `pip.conf`), so a mirror
   works; the hashes still have to match.
4. It imports each module (`python -I -c "import tree_sitter, tree_sitter_java"`) before
   switching over. Any failure leaves the previous install untouched.

`install.json` records `extras`; `--upgrade` and a plain re-run reuse them. `--extras none`
rebuilds the venv without them. Needs network access to PyPI (or your index) and a platform
with prebuilt tree-sitter wheels.

## GitHub Action

A plain install in a terminal ends with a question:

```text
Add the CodePicture GitHub Action to a repository, so its pull requests get a picture? [y/N] y
Repository folder [/home/me/work/shop]:
```

The suggested folder is the git repository you run the installer from, if any. A yes runs
`codepicture install-action DIR --ref vX.Y.Z` with the version just installed, which writes
`.github/workflows/codepicture.yml` at the root of that repository. It is a local file: review,
commit and push it yourself to turn the Action on.

The workflow holds the release tag and the SHA-256 of its wheel, which pip recorded when the
installer installed it. If that record is missing (some other tools do not write it), or for
another release, pass `--ref vX.Y.Z --sha256 HASH`: HASH is the wheel's line in the
`SHA256SUMS` file inside that release's archive. Releases before v0.13.0 cannot be pinned.

- **Never asked** when input or output is not a terminal, when `CI` is set, or with `--quiet`,
  `--upgrade`, `--github-action` or `--no-github-action`, so scripted installs do not wait.
- **Existing workflow:** the same file is left as is. An unedited one for
  another release, v0.12 included, is updated. Anything else (edits, a commit SHA, another hash
  for the same release) is kept and reported;
  `codepicture install-action DIR --force` replaces it.
- **Upgrade** leaves workflows in your repositories alone. Run `codepicture install-action DIR`
  to move one to the version you have.
- **Uninstall** leaves them too: the Action installs its own copy of codepicture on GitHub.
  Delete the workflow file to stop it. `install.json` does not record repositories.
- **Older releases** (`--version`) without `install-action` skip the question;
  `--github-action` with one of them is an error.

## Safety rules

- `install.py` itself downloads only from `https://github.com/lunacloud-ai-dev/code-picture/releases/`
  (enforced in code). With `--extras`, pip downloads the locked tree-sitter wheels from PyPI
  or your configured index, hash-checked. This is an explicit opt-in command; the CLI itself
  still makes no network calls.
- The installer runs Python in isolated mode (`-I`) at every step, so files in the folder you
  start it from are never loaded. On Windows it calls PowerShell by its full path.
- `SHA256SUMS` comes from the same release, so the check catches corrupted or truncated
  downloads, not a compromised release. To check provenance as well, verify the archive with
  `gh attestation verify codepicture-X.Y.Z.zip --repo lunacloud-ai-dev/code-picture` before you
  unpack it and install from its folder.
- A launcher is overwritten or removed only if it carries the installer's marker line; any
  other `codepicture` file in the bin folder is left alone and reported.
- Upgrade and uninstall delete only what the installer created. In the home folder that is the
  venv named in `install.json` and leftover `venv-X.Y.Z-<id>` folders that hold codepicture.
  Uninstall also removes `install.json`, then the Windows `bin` folder and the home folder if
  they are empty.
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
Windows PATH entry, builds a release archive and installs from its unpacked folder with no wheel
named, adds the GitHub Action to a throwaway repository, and installs and removes the latest
GitHub Release. It also installs the unpacked archive with `--extras all` from PyPI, checks that `--upgrade --force` keeps the extras, and
draws the Java, C# and Rust test fixtures with that install. The release job also installs
from each unpacked archive before publishing.
