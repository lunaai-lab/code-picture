#!/usr/bin/env python3
"""Install, upgrade or uninstall the codepicture CLI for the current user.

    python3 install.py                         install the wheel in this release folder, or the
                                               latest GitHub Release when run on its own
    python3 install.py --version 0.1.0         install that release (downloaded)
    python3 install.py --wheel FILE            install a downloaded wheel (offline; checked
                                               against SHA256SUMS next to it when present)
    python3 install.py --upgrade               move to the latest release (no-op when current)
    python3 install.py --extras java,rust      also install the Java/C#/Rust parsers (any of
                                               java, csharp, rust, all; `none` removes them)
    python3 install.py --github-action DIR     also add the pull request GitHub Action to the
                                               git repository in DIR
    python3 install.py --uninstall             remove the CLI, its launcher and its PATH entry

In a terminal, a plain install ends by asking whether to add the GitHub Action to a
repository. It never asks when input or output is not a terminal, when CI is set, or with
--quiet, --upgrade, --github-action or --no-github-action.

Options: --home DIR, --bin-dir DIR, --no-modify-path (Windows), --force, --quiet.
Environment: CODEPICTURE_HOME and CODEPICTURE_BIN_DIR set the defaults for --home and
--bin-dir. Exit codes: 0 ok, 1 install failed (network, checksum, pip), 2 usage error.

Layout (see docs/install.md):
  home      ~/.local/share/codepicture (XDG_DATA_HOME), %LOCALAPPDATA%\\codepicture on Windows
            venv-<version>-<id>/   private virtual environment holding the wheel
            install.json           what was installed, used by --upgrade and --uninstall
  launcher  ~/.local/bin/codepicture, or <home>\\bin\\codepicture.cmd on Windows. It runs
            `<venv python> -I -m codepicture`, so files in the analysed repo can never
            shadow the package or the standard library.

Release layout: each GitHub Release has codepicture-X.Y.Z.zip, codepicture-X.Y.Z.tar.gz and
SHA256SUMS. Both archives hold a codepicture-X.Y.Z/ folder with the wheel, the sdist, these
install scripts, a README and an inner SHA256SUMS. Run from that folder, this script installs
the wheel next to it (checked against the inner SHA256SUMS). Otherwise, and for --version and
--upgrade, it downloads the release's SHA256SUMS and .zip, checks the zip and takes the wheel
out of it. Releases before the archives (v0.2.1 and older) are read the old way: the wheel as
its own asset.

Stdlib only, Python 3.11+. The wheel has no dependencies, so pip installs it with
--no-index: nothing is fetched from PyPI. The only downloads are a release's SHA256SUMS and
archive (or wheel) from github.com, and only when there is no local wheel to install.

Language extras (--extras): the Java, C# and Rust parsers are tree-sitter wheels from PyPI.
Their exact pins come from the codepicture wheel's own metadata (Requires-Dist ...; extra ==
"java"), and their SHA-256 hashes from requirements-extras.txt, which each release archive
ships next to the wheel (covered by its SHA256SUMS). pip installs them into the private venv
with --require-hashes --only-binary :all: --no-deps, so a download that does not match the
lock is refused and nothing is built from source. --upgrade keeps the recorded extras.

GitHub Action: the installed CLI does the work (`codepicture install-action DIR --ref vX.Y.Z`).
It writes DIR/.github/workflows/codepicture.yml and nothing else, never replaces an edited
file, and does not commit or push. The file belongs to that repository, so install.json does
not record it and --upgrade and --uninstall leave it alone.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePath

MIN_PYTHON = (3, 11)
PACKAGE = "codepicture"
REPO = "lunacloud-ai-dev/code-picture"
RELEASES = f"https://github.com/{REPO}/releases"
MANIFEST = "install.json"
MANIFEST_SCHEMA = 1
# Written into every launcher; --uninstall removes a launcher only when it carries this.
MARKER = "codepicture launcher, managed by install.py"
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
VENV_RE = re.compile(r"^venv-\d+\.\d+\.\d+-[a-z0-9_]{8}$")  # build_venv's mkdtemp
WHEEL_RE = re.compile(r"^codepicture-(\d+\.\d+\.\d+)-py3-none-any\.whl$")
ZIP_RE = re.compile(r"^codepicture-(\d+\.\d+\.\d+)\.zip$")
# Hash lock for the language extras, shipped in each release archive next to the wheel.
EXTRAS_LOCK = "requirements-extras.txt"
EXTRA_RE = re.compile(r"^[a-z][a-z0-9-]*$")
EXTRA_REQ_RE = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*([^\s;]+)\s*;\s*extra\s*==\s*[\"']([^\"']+)[\"']\s*$"
)
# A wheel is far smaller; this only stops a broken archive from filling memory.
MAX_WHEEL_BYTES = 64 * 1024 * 1024
USER_AGENT = "codepicture-installer"
# Components this script manages. Milestone 2 adds the /code-picture command ("skill").
COMPONENTS = ("cli",)

Fetch = Callable[[str], bytes]
Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]
Ask = Callable[[str], str]


class InstallError(Exception):
    """A failure the user can act on; printed without a traceback, exit code 1."""


class UsageError(Exception):
    """Bad arguments or state for the requested mode; exit code 2."""


# ---- locations ----------------------------------------------------------------------------------


def is_windows() -> bool:
    return os.name == "nt"


def default_home(environ: Mapping[str, str], windows: bool, user_home: Path) -> Path:
    if environ.get("CODEPICTURE_HOME"):
        return Path(environ["CODEPICTURE_HOME"])
    if windows:
        base = environ.get("LOCALAPPDATA") or str(user_home / "AppData" / "Local")
        return Path(base) / PACKAGE
    base = environ.get("XDG_DATA_HOME") or str(user_home / ".local" / "share")
    return Path(base) / PACKAGE


def default_bin_dir(environ: Mapping[str, str], windows: bool, user_home: Path, home: Path) -> Path:
    if environ.get("CODEPICTURE_BIN_DIR"):
        return Path(environ["CODEPICTURE_BIN_DIR"])
    return home / "bin" if windows else user_home / ".local" / "bin"


def launcher_path(bin_dir: Path, windows: bool) -> Path:
    return bin_dir / ("codepicture.cmd" if windows else "codepicture")


def venv_python(venv: Path, windows: bool) -> Path:
    return venv / ("Scripts/python.exe" if windows else "bin/python")


# ---- launcher -----------------------------------------------------------------------------------


def launcher_text(python: PurePath, windows: bool) -> str:
    """A tiny script that runs the package from the private venv in isolated mode (-I)."""
    if windows:
        exe = str(python).replace("%", "%%")
        return (
            f'@echo off\r\nrem {MARKER}\r\n"{exe}" -I -m {PACKAGE} %*\r\nexit /b %ERRORLEVEL%\r\n'
        )
    return f'#!/bin/sh\n# {MARKER}\nexec {shlex.quote(str(python))} -I -m {PACKAGE} "$@"\n'


def is_our_launcher(path: Path) -> bool:
    try:
        return MARKER in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def write_launcher(path: Path, python: Path, windows: bool) -> None:
    if path.exists() and not is_our_launcher(path):
        raise InstallError(
            f"{path} exists and was not written by this installer; move it away or pass "
            "--bin-dir DIR"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(launcher_text(python, windows).encode("utf-8"))
    if not windows:
        tmp.chmod(0o755)
    os.replace(tmp, path)


# ---- PATH (user scope) ----------------------------------------------------------------------------


def _norm(entry: str) -> str:
    return os.path.normcase(os.path.normpath(entry.strip().strip('"'))) if entry.strip() else ""


def path_contains(value: str, directory: Path, sep: str = os.pathsep) -> bool:
    want = _norm(str(directory))
    return any(_norm(part) == want for part in value.split(sep))


def path_add(value: str, directory: Path, sep: str = os.pathsep) -> str:
    """Append directory and leave the rest of the value exactly as it was.

    A trailing separator is kept after the new entry, so path_remove restores the original
    value byte for byte.
    """
    if path_contains(value, directory, sep):
        return value
    if value.endswith(sep):
        return f"{value}{directory}{sep}"
    return f"{value}{sep}{directory}" if value else str(directory)


def path_remove(value: str, directory: Path, sep: str = os.pathsep) -> str:
    """Drop the entries equal to directory; every other entry, empty ones too, stays."""
    want = _norm(str(directory))
    return sep.join(p for p in value.split(sep) if not p or _norm(p) != want)


def windows_powershell(environ: Mapping[str, str]) -> str:
    """Full path: Windows would look for a bare name in the current folder first."""
    root = environ.get("SYSTEMROOT") or r"C:\Windows"
    return rf"{root}\System32\WindowsPowerShell\v1.0\powershell.exe"


class UserPath:
    """The user's persistent PATH. Only Windows has one this script edits (HKCU\\Environment)."""

    def get(self) -> tuple[str, int]:
        raise NotImplementedError

    def set(self, value: str, kind: int) -> None:
        raise NotImplementedError


if sys.platform == "win32":  # pragma: no cover - exercised by the Windows end-to-end job
    import winreg

    class WindowsUserPath(UserPath):
        def get(self) -> tuple[str, int]:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                try:
                    value, kind = winreg.QueryValueEx(key, "Path")
                except FileNotFoundError:
                    return "", winreg.REG_EXPAND_SZ
            return str(value), int(kind)

        def set(self, value: str, kind: int) -> None:
            access = winreg.KEY_SET_VALUE
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, access) as key:
                winreg.SetValueEx(key, "Path", 0, kind, value)
            # Tell Explorer and new terminals that the environment changed: setting a user
            # variable through .NET broadcasts WM_SETTINGCHANGE. Best effort.
            script = (
                "[Environment]::SetEnvironmentVariable('CODEPICTURE_PATH_REFRESH','1','User');"
                "[Environment]::SetEnvironmentVariable('CODEPICTURE_PATH_REFRESH',$null,'User')"
            )
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(
                    [
                        windows_powershell(os.environ),
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        script,
                    ],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )


def system_user_path() -> UserPath | None:
    if sys.platform == "win32":  # pragma: no cover - Windows only
        return WindowsUserPath()
    return None


# ---- downloads and checksums ----------------------------------------------------------------------


def http_get(url: str) -> bytes:
    if not url.startswith(f"{RELEASES}/"):
        raise InstallError(f"refusing to download from {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        # Bandit B310: the scheme and host are checked above.
        with urllib.request.urlopen(request, timeout=60) as response:  # nosec B310
            data: bytes = response.read()
    except urllib.error.HTTPError as exc:
        raise InstallError(f"download failed: {url}: HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        hint = ""
        if "CERTIFICATE_VERIFY_FAILED" in str(exc.reason):
            hint = (
                "\n  hint: this Python has no CA certificates. On macOS with the python.org "
                "installer, run 'Install Certificates.command' from its Applications folder."
            )
        raise InstallError(f"download failed: {url}: {exc.reason}{hint}") from None
    return data


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_checksums(text: str) -> dict[str, str]:
    """`sha256sum` output (`<hex>  <name>` or `<hex> *<name>`) as {name: hex}."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if m:
            out[os.path.basename(m.group(2))] = m.group(1).lower()
    return out


def wheel_name(version: str) -> str:
    return f"{PACKAGE}-{version}-py3-none-any.whl"


def wheel_in(checksums: Mapping[str, str]) -> tuple[str, str]:
    """The single codepicture wheel listed in a release's SHA256SUMS: (name, version)."""
    found = sorted((name, m.group(1)) for name in checksums if (m := WHEEL_RE.match(name)))
    if len(found) != 1:
        raise InstallError(f"expected one codepicture wheel in SHA256SUMS, found {len(found)}")
    return found[0]


def archive_in(checksums: Mapping[str, str]) -> tuple[str, str] | None:
    """The codepicture-X.Y.Z.zip listed in a release's SHA256SUMS, or None (older release)."""
    found = sorted((name, m.group(1)) for name in checksums if (m := ZIP_RE.match(name)))
    if len(found) > 1:
        raise InstallError(f"expected one codepicture archive in SHA256SUMS, found {len(found)}")
    return found[0] if found else None


def wheel_from_zip(data: bytes, version: str) -> bytes:
    """Read codepicture-X.Y.Z/<wheel> out of a release zip (one named member, no extraction)."""
    member = f"{PACKAGE}-{version}/{wheel_name(version)}"
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            info = zf.getinfo(member)
            if info.file_size > MAX_WHEEL_BYTES:
                raise InstallError(f"{member} in the release archive is too large")
            return zf.read(info)
    except KeyError:
        raise InstallError(f"the release archive has no {member}") from None
    except zipfile.BadZipFile as exc:
        raise InstallError(f"the release archive is not a valid zip: {exc}") from None


def lock_from_zip(data: bytes, version: str) -> bytes | None:
    """codepicture-X.Y.Z/requirements-extras.txt from a release zip, None when it has none."""
    member = f"{PACKAGE}-{version}/{EXTRAS_LOCK}"
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            info = zf.getinfo(member)
            if info.file_size > MAX_WHEEL_BYTES:
                raise InstallError(f"{member} in the release archive is too large")
            return zf.read(info)
    except KeyError:
        return None
    except zipfile.BadZipFile as exc:
        raise InstallError(f"the release archive is not a valid zip: {exc}") from None


@dataclass
class Package:
    """A verified wheel on disk, ready to install."""

    path: Path
    version: str
    source: str
    verified: bool
    # requirements-extras.txt of the same release, if it has one, and whether its SHA-256
    # was checked (release zip, or listed in the SHA256SUMS next to a local wheel).
    extras_lock: Path | None = None
    lock_verified: bool = False


def fetch_release(version: str | None, dest: Path, fetch: Fetch) -> Package:
    """Download SHA256SUMS and the wheel of a release (latest when version is None)."""
    if version is None:
        sums_url = f"{RELEASES}/latest/download/SHA256SUMS"
    else:
        sums_url = f"{RELEASES}/download/v{version}/SHA256SUMS"
    sums = parse_checksums(fetch(sums_url).decode("utf-8", errors="replace"))
    archive = archive_in(sums)
    name, found = archive if archive else wheel_in(sums)  # wheel asset: releases <= v0.2.1
    if version is not None and found != version:
        raise InstallError(f"release v{version} lists {name}, not version {version}")
    url = f"{RELEASES}/download/v{found}/{name}"
    data = fetch(url)
    if sha256_bytes(data) != sums[name]:
        raise InstallError(f"checksum mismatch for {name}; the download is not the release asset")
    lock: Path | None = None
    if archive:
        lock_data = lock_from_zip(data, found)
        if lock_data is not None:
            lock = dest / EXTRAS_LOCK
            lock.write_bytes(lock_data)
        data = wheel_from_zip(data, found)
    path = dest / wheel_name(found)
    path.write_bytes(data)
    return Package(
        path=path,
        version=found,
        source=url,
        verified=True,
        extras_lock=lock,
        lock_verified=lock is not None,
    )


def bundled_wheel(folder: Path) -> Path | None:
    """The single codepicture wheel next to this script (an unpacked release), if any."""
    wheels = sorted(
        p for p in folder.glob(f"{PACKAGE}-*-py3-none-any.whl") if WHEEL_RE.match(p.name)
    )
    if len(wheels) > 1:
        raise UsageError(f"more than one codepicture wheel in {folder}; pass --wheel FILE")
    return wheels[0] if wheels else None


def local_wheel(wheel: Path, checksums: Path | None) -> Package:
    m = WHEEL_RE.match(wheel.name)
    if not m:
        raise UsageError(
            f"{wheel.name} is not a codepicture wheel (codepicture-X.Y.Z-py3-none-any.whl)"
        )
    if not wheel.is_file():
        raise UsageError(f"{wheel} does not exist")
    sums_path = checksums or wheel.with_name("SHA256SUMS")
    verified = False
    sums: dict[str, str] = {}
    if sums_path.is_file():
        sums = parse_checksums(sums_path.read_text(encoding="utf-8", errors="replace"))
        want = sums.get(wheel.name)
        if want is None:
            raise InstallError(f"{wheel.name} is not listed in {sums_path}")
        if sha256_bytes(wheel.read_bytes()) != want:
            raise InstallError(f"checksum mismatch for {wheel.name} (checked against {sums_path})")
        verified = True
    elif checksums is not None:
        raise UsageError(f"{checksums} does not exist")
    lock: Path | None = wheel.with_name(EXTRAS_LOCK)
    lock_verified = False
    if lock is not None and lock.is_file():
        want = sums.get(EXTRAS_LOCK)
        if want is not None:
            if sha256_bytes(lock.read_bytes()) != want:
                raise InstallError(f"checksum mismatch for {lock} (checked against {sums_path})")
            lock_verified = True
        lock = lock.resolve()
    else:
        lock = None
    return Package(
        path=wheel.resolve(),
        version=m.group(1),
        source=str(wheel.resolve()),
        verified=verified,
        extras_lock=lock,
        lock_verified=lock_verified,
    )


# ---- language extras ------------------------------------------------------------------------------


def normalize_name(name: str) -> str:
    """PEP 503 project name: tree_sitter.Java -> tree-sitter-java."""
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_extras(value: str) -> list[str]:
    """`--extras java, Rust` -> ["java", "rust"]; `none` or empty -> []."""
    names = sorted({part.strip().lower() for part in value.split(",") if part.strip()})
    if names == ["none"]:
        return []
    for name in names:
        if not EXTRA_RE.match(name):
            raise UsageError(f"--extras: {name!r} is not an extra name (e.g. java,csharp,rust)")
    return names


def wheel_extras(wheel: Path) -> dict[str, dict[str, str]]:
    """{extra: {project: version}} from the wheel's METADATA (Provides-Extra, Requires-Dist)."""
    try:
        with zipfile.ZipFile(wheel) as zf:
            names = [n for n in zf.namelist() if re.fullmatch(r"[^/]+\.dist-info/METADATA", n)]
            if len(names) != 1:
                raise InstallError(f"{wheel.name} has no single .dist-info/METADATA")
            text = zf.read(names[0]).decode("utf-8", errors="replace")
    except zipfile.BadZipFile as exc:
        raise InstallError(f"{wheel.name} is not a valid wheel: {exc}") from None
    extras: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key == "Provides-Extra":
            extras.setdefault(value.strip(), {})
        elif key == "Requires-Dist" and "extra" in value:
            m = EXTRA_REQ_RE.match(value.strip())
            if not m:
                raise InstallError(f"{wheel.name}: cannot pin {value.strip()!r} exactly")
            extras.setdefault(m.group(3), {})[normalize_name(m.group(1))] = m.group(2)
    return extras


def parse_lock(text: str) -> dict[str, tuple[str, list[str]]]:
    """A `--generate-hashes` requirements file as {project: (version, [sha256 hex, ...])}."""
    out: dict[str, tuple[str, list[str]]] = {}
    for raw in text.replace("\\\r\n", " ").replace("\\\n", " ").splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        first, *rest = line.split()
        name, sep, version = first.partition("==")
        if not sep:
            raise InstallError(f"{EXTRAS_LOCK}: {first!r} is not pinned with ==")
        hashes = [h.removeprefix("--hash=sha256:") for h in rest if h.startswith("--hash=sha256:")]
        if not hashes or len(hashes) != len(rest):
            raise InstallError(f"{EXTRAS_LOCK}: {first} needs --hash=sha256:... entries only")
        out[normalize_name(name)] = (version, hashes)
    return out


def extras_requirements(extras: Sequence[str], package: Package) -> str:
    """The hash-locked requirements for the chosen extras, as a pip -r file."""
    available = wheel_extras(package.path)
    unknown = [e for e in extras if e not in available]
    if unknown:
        offered = ", ".join(sorted(available)) or "none"
        raise UsageError(
            f"codepicture {package.version} has no extra {', '.join(unknown)} (offers: {offered})"
        )
    if package.extras_lock is None:
        raise InstallError(
            f"codepicture {package.version} has no {EXTRAS_LOCK} next to its wheel, so its "
            "language extras cannot be installed hash-checked; use a newer release, or "
            "install without --extras"
        )
    lock = parse_lock(package.extras_lock.read_text(encoding="utf-8", errors="replace"))
    pins: dict[str, str] = {}
    for extra in extras:
        pins.update(available[extra])
    lines = []
    for name, version in sorted(pins.items()):
        locked = lock.get(name)
        if locked is None or locked[0] != version:
            raise InstallError(f"{EXTRAS_LOCK} does not lock {name}=={version}")
        lines.append(" ".join([f"{name}=={version}", *(f"--hash=sha256:{h}" for h in locked[1])]))
    return "".join(f"{line}\n" for line in lines)


def extras_modules(requirements: str) -> list[str]:
    """Import names of the locked projects (tree-sitter-c-sharp -> tree_sitter_c_sharp)."""
    return [line.split("==")[0].replace("-", "_") for line in requirements.splitlines()]


# ---- manifest -------------------------------------------------------------------------------------


@dataclass
class Manifest:
    version: str
    venv: str
    launcher: str
    path_added: str | None = None
    components: list[str] = field(default_factory=lambda: list(COMPONENTS))
    source: str = ""
    installed_at: str = ""
    extras: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        data = {"schema": MANIFEST_SCHEMA, **self.__dict__}
        return json.dumps(data, indent=2) + "\n"


def read_manifest(home: Path) -> Manifest | None:
    path = home / MANIFEST
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise InstallError(f"cannot read {path}: {exc}") from None
    if not isinstance(data, dict) or data.get("schema") != MANIFEST_SCHEMA:
        raise InstallError(f"{path} has an unknown format; remove {home} by hand")
    try:
        return Manifest(
            version=str(data["version"]),
            venv=str(data["venv"]),
            launcher=str(data["launcher"]),
            path_added=data.get("path_added"),
            components=list(data.get("components", COMPONENTS)),
            source=str(data.get("source", "")),
            installed_at=str(data.get("installed_at", "")),
            extras=[str(e) for e in data.get("extras", [])],
        )
    except KeyError as exc:
        raise InstallError(f"{path} is missing {exc}; remove {home} by hand") from None


def write_manifest(home: Path, manifest: Manifest) -> None:
    tmp = home / (MANIFEST + ".tmp")
    tmp.write_text(manifest.to_json(), encoding="utf-8")
    os.replace(tmp, home / MANIFEST)


# ---- install steps --------------------------------------------------------------------------------


def run(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(cmd), capture_output=True, text=True, check=False)


def _fail(step: str, proc: subprocess.CompletedProcess[str]) -> InstallError:
    detail = (proc.stderr or proc.stdout).strip()
    hint = ""
    if "ensurepip" in detail or "No module named venv" in detail:
        hint = (
            "\n  hint: this Python cannot create virtual environments. On Debian or Ubuntu run "
            "'sudo apt install python3-venv', then try again."
        )
    elif "extras" in step:
        hint = (
            "\n  hint: the language extras are downloaded from PyPI (or your pip index) as "
            "prebuilt wheels. Check the network, or install without --extras."
        )
    return InstallError(f"{step} failed (exit {proc.returncode}):\n{detail}{hint}")


def build_venv(
    home: Path,
    package: Package,
    python: str,
    runner: Runner,
    windows: bool,
    extras: str = "",
) -> Path:
    """Create a fresh venv next to any current one, install the wheel, and prove it runs.

    extras is a hash-locked requirements file (extras_requirements) or empty.
    """
    home.mkdir(parents=True, exist_ok=True)
    venv = Path(tempfile.mkdtemp(prefix=f"venv-{package.version}-", dir=home))
    try:
        proc = runner([python, "-I", "-m", "venv", str(venv)])
        if proc.returncode != 0:
            raise _fail("creating the virtual environment", proc)
        py = str(venv_python(venv, windows))
        pip = [py, "-I", "-m", "pip", "install", "--no-index", "--no-deps", "--no-input"]
        proc = runner([*pip, "--disable-pip-version-check", "--quiet", str(package.path)])
        if proc.returncode != 0:
            raise _fail("pip install", proc)
        if extras:
            reqs = venv / "codepicture-extras.txt"
            reqs.write_text(extras, encoding="utf-8")
            locked = ["--require-hashes", "--only-binary", ":all:", "--no-deps", "--no-input"]
            proc = runner(
                [
                    py,
                    "-I",
                    "-m",
                    "pip",
                    "install",
                    *locked,
                    "--disable-pip-version-check",
                    "--quiet",
                ]
                + ["-r", str(reqs)]
            )
            if proc.returncode != 0:
                raise _fail("pip install of the language extras", proc)
            imports = f"import {', '.join(extras_modules(extras))}"
            proc = runner([py, "-I", "-c", imports])
            if proc.returncode != 0:
                raise _fail("loading the language extras", proc)
        proc = runner([py, "-I", "-m", PACKAGE, "--version"])
        want = f"{PACKAGE} {package.version}"
        if proc.returncode != 0 or proc.stdout.strip() != want:
            raise InstallError(
                f"the installed CLI printed {proc.stdout.strip()!r}, expected {want!r}"
                f"\n{proc.stderr.strip()}"
            )
    except BaseException:
        shutil.rmtree(venv, ignore_errors=True)
        raise
    return venv


def our_venvs(home: Path, recorded: str | None) -> list[Path]:
    """The venvs this script made in home: the recorded one, plus leftovers of earlier runs.

    --home can name a folder with other content, so a leftover must have the exact name shape
    and hold codepicture. Links are never followed.
    """
    found = []
    for entry in home.glob("venv-*"):
        if entry.is_symlink() or not entry.is_dir():
            continue
        packages = [entry / "Lib" / "site-packages", *entry.glob("lib/python*/site-packages")]
        leftover = VENV_RE.match(entry.name) and any((p / PACKAGE).is_dir() for p in packages)
        if leftover or (recorded and entry == Path(recorded)):
            found.append(entry)
    return found


def remove_old_venvs(home: Path, recorded: str | None, keep: Path) -> None:
    for entry in our_venvs(home, recorded):
        if entry.resolve() != keep.resolve():
            shutil.rmtree(entry, ignore_errors=True)


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))


@dataclass
class Context:
    home: Path
    bin_dir: Path
    windows: bool
    modify_path: bool
    python: str
    fetch: Fetch
    runner: Runner
    user_path: UserPath | None
    out: Callable[[str], None]
    environ: Mapping[str, str]
    script_dir: Path
    # Asks the user one question, or None when nobody can answer (see terminal_ask).
    ask: Ask | None = None
    cwd: Path = field(default_factory=Path.cwd)


def resolve_package(args: argparse.Namespace, ctx: Context, scratch: Path) -> Package:
    if args.wheel:
        return local_wheel(Path(args.wheel), Path(args.checksums) if args.checksums else None)
    if not args.upgrade and args.version is None:
        bundled = bundled_wheel(ctx.script_dir)
        if bundled is not None:
            return local_wheel(bundled, None)
    return fetch_release(args.version, scratch, ctx.fetch)


# ---- GitHub Action --------------------------------------------------------------------------------


def terminal_ask(environ: Mapping[str, str]) -> Ask | None:
    """input() when a person is at the terminal; None for CI, pipes and redirects."""
    if environ.get("CI"):
        return None
    for stream in (sys.stdin, sys.stdout):
        if stream is None or not stream.isatty():
            return None
    return input


def enclosing_repo(folder: Path) -> Path | None:
    """The git repository folder is in, if any (`.git` is a file in worktrees)."""
    return next((d for d in (folder, *folder.parents) if (d / ".git").exists()), None)


def ask_action_repo(ctx: Context) -> str | None:
    """Offer the GitHub Action; the chosen repository folder, or None for no."""
    if ctx.ask is None:
        return None
    try:
        answer = ctx.ask(
            "\nAdd the CodePicture GitHub Action to a repository, so its pull requests get a "
            "picture? [y/N] "
        )
        if answer.strip().lower() not in ("y", "yes"):
            return None
        default = enclosing_repo(ctx.cwd)
        shown = f" [{default}]" if default else " (empty to skip)"
        folder = ctx.ask(f"Repository folder{shown}: ").strip().strip("\"'")
    except (EOFError, KeyboardInterrupt):
        ctx.out("")
        return None
    return folder or (str(default) if default else None)


def add_action(args: argparse.Namespace, ctx: Context, venv: Path, version: str) -> None:
    """Add the GitHub Action where --github-action or the user's answer says, if anywhere."""
    if args.no_github_action:
        return
    folder: str | None = args.github_action
    if folder is None and (args.upgrade or ctx.ask is None):
        return
    cli = [str(venv_python(venv, ctx.windows)), "-I", "-m", PACKAGE, "install-action"]
    if ctx.runner([*cli, "--help"]).returncode != 0:  # --version can install an older release
        if folder is not None:
            raise InstallError(
                f"codepicture {version} is installed, but it cannot add the GitHub Action; "
                "use a newer release"
            )
        return
    if folder is None:
        folder = ask_action_repo(ctx)
        if folder is None:
            ctx.out("No GitHub Action added. Later: codepicture install-action DIR")
            return
    target = (ctx.cwd / Path(folder).expanduser()).resolve()
    proc = ctx.runner([*cli, str(target), "--ref", f"v{version}"])
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise InstallError(
            f"codepicture {version} is installed, but the GitHub Action was not added:\n{detail}"
        )
    ctx.out(proc.stdout.strip())


def do_install(args: argparse.Namespace, ctx: Context, *, upgrade: bool) -> int:
    current = read_manifest(ctx.home)
    if upgrade and current is None:
        raise UsageError(f"codepicture is not installed in {ctx.home}; run without --upgrade")
    if args.extras is not None:
        extras = parse_extras(args.extras)
    else:
        extras = current.extras if current else []
    with tempfile.TemporaryDirectory(prefix="codepicture-install-") as td:
        package = resolve_package(args, ctx, Path(td))
        if current is not None and not args.force:
            if package.version == current.version and extras == current.extras:
                ctx.out(f"codepicture {current.version} is already installed (--force reinstalls)")
                add_action(args, ctx, Path(current.venv), current.version)
                return 0
            if upgrade and version_key(package.version) < version_key(current.version):
                raise UsageError(
                    f"{package.version} is older than the installed {current.version}; "
                    "pass --force to downgrade"
                )
        if not package.verified:
            ctx.out(f"warning: no SHA256SUMS next to {package.path.name}; checksum not verified")
        requirements = extras_requirements(extras, package) if extras else ""
        if extras and not package.lock_verified:
            ctx.out(f"warning: {EXTRAS_LOCK} is not listed in SHA256SUMS; checksum not verified")
        with_extras = f" with extras {', '.join(extras)}" if extras else ""
        ctx.out(f"Installing codepicture {package.version}{with_extras} into {ctx.home}")
        venv = build_venv(ctx.home, package, ctx.python, ctx.runner, ctx.windows, requirements)
    launcher = launcher_path(ctx.bin_dir, ctx.windows)
    try:
        write_launcher(launcher, venv_python(venv, ctx.windows), ctx.windows)
    except BaseException:
        shutil.rmtree(venv, ignore_errors=True)
        raise
    path_added = current.path_added if current else None
    if ctx.windows and ctx.modify_path and ctx.user_path is not None:
        value, kind = ctx.user_path.get()
        if not path_contains(value, ctx.bin_dir, ";"):
            ctx.user_path.set(path_add(value, ctx.bin_dir, ";"), kind)
            path_added = str(ctx.bin_dir)
    manifest = Manifest(
        version=package.version,
        venv=str(venv),
        launcher=str(launcher),
        path_added=path_added,
        components=current.components if current else list(COMPONENTS),
        source=package.source,
        installed_at=datetime.now(UTC).replace(microsecond=0).isoformat(),
        extras=extras,
    )
    write_manifest(ctx.home, manifest)
    remove_old_venvs(ctx.home, current.venv if current else None, venv)
    was = f" (was {current.version})" if current and current.version != package.version else ""
    ctx.out(f"Installed codepicture {package.version}{was}{with_extras}: {launcher}")
    on_path = path_contains(ctx.environ.get("PATH", ""), ctx.bin_dir)
    if path_added and not on_path:
        ctx.out(f"Added {ctx.bin_dir} to your user PATH. Open a new terminal to use `codepicture`.")
    elif not on_path:
        ctx.out(f"{ctx.bin_dir} is not on your PATH. Add it, or run {launcher} directly.")
    add_action(args, ctx, venv, package.version)
    return 0


def do_uninstall(ctx: Context) -> int:
    manifest = read_manifest(ctx.home)
    removed: list[str] = []
    launchers = {launcher_path(ctx.bin_dir, ctx.windows)}
    if manifest is not None:
        launchers.add(Path(manifest.launcher))
    for launcher in sorted(launchers):
        if launcher.exists():
            if is_our_launcher(launcher):
                launcher.unlink()
                removed.append(str(launcher))
            else:
                ctx.out(f"left {launcher} alone: it was not written by this installer")
    if manifest is not None and manifest.path_added and ctx.user_path is not None:
        value, kind = ctx.user_path.get()
        if path_contains(value, Path(manifest.path_added), ";"):
            ctx.user_path.set(path_remove(value, Path(manifest.path_added), ";"), kind)
            removed.append(f"{manifest.path_added} from your user PATH")
    if manifest is not None:
        # Only what this script created: its venvs, the manifest, the Windows bin folder.
        for entry in our_venvs(ctx.home, manifest.venv):
            shutil.rmtree(entry, ignore_errors=True)
        (ctx.home / MANIFEST).unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            (ctx.home / "bin").rmdir()
        with contextlib.suppress(OSError):
            ctx.home.rmdir()
        removed.append(str(ctx.home) if not ctx.home.exists() else f"codepicture from {ctx.home}")
    if not removed:
        ctx.out(f"codepicture is not installed in {ctx.home}; nothing to remove")
        return 0
    for item in removed:
        ctx.out(f"Removed {item}")
    return 0


# ---- CLI ------------------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="Install, upgrade or uninstall the codepicture CLI for the current user.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--upgrade", action="store_true", help="move to the latest release")
    mode.add_argument("--uninstall", action="store_true", help="remove codepicture")
    src = parser.add_mutually_exclusive_group()
    src.add_argument(
        "--version",
        metavar="X.Y.Z",
        help="release to download (default: the wheel next to this script, else the latest)",
    )
    src.add_argument("--wheel", metavar="FILE", help="install this wheel instead of downloading")
    parser.add_argument("--checksums", metavar="FILE", help="SHA256SUMS for --wheel")
    parser.add_argument(
        "--extras",
        metavar="LIST",
        help="language parsers to add from PyPI, hash-checked: java,csharp,rust or all; "
        "none removes them (default: keep what is installed)",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--github-action",
        metavar="DIR",
        help="also add the pull request GitHub Action to the git repository in DIR",
    )
    action.add_argument(
        "--no-github-action", action="store_true", help="do not ask about the GitHub Action"
    )
    parser.add_argument("--home", metavar="DIR", help="install folder (env CODEPICTURE_HOME)")
    parser.add_argument(
        "--bin-dir", metavar="DIR", help="launcher folder (env CODEPICTURE_BIN_DIR)"
    )
    parser.add_argument(
        "--no-modify-path",
        action="store_true",
        help="Windows: do not add the launcher folder to PATH",
    )
    parser.add_argument("--force", action="store_true", help="reinstall or downgrade")
    parser.add_argument("--quiet", action="store_true", help="print errors only")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    fetch: Fetch = http_get,
    runner: Runner = run,
    user_path: UserPath | None = None,
    windows: bool | None = None,
    script_dir: Path | None = None,
    ask: Ask | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    win = is_windows() if windows is None else windows
    try:
        if sys.version_info < MIN_PYTHON:  # pragma: no cover - checked by the wrappers too
            raise UsageError("codepicture needs Python 3.11 or newer")
        if args.version is not None and not VERSION_RE.match(args.version):
            raise UsageError(f"--version must look like 1.2.3, got {args.version!r}")
        if args.checksums and not args.wheel:
            raise UsageError("--checksums only goes with --wheel")
        if args.uninstall and (args.version or args.wheel or args.force or args.extras):
            raise UsageError("--uninstall takes no --version, --wheel, --extras or --force")
        if args.github_action is not None and (args.uninstall or not args.github_action.strip()):
            raise UsageError("--github-action needs a repository folder and no --uninstall")
        home = Path(args.home) if args.home else default_home(env, win, Path.home())
        home = home.expanduser().resolve()
        bin_dir = (
            Path(args.bin_dir) if args.bin_dir else default_bin_dir(env, win, Path.home(), home)
        )
        ctx = Context(
            home=home,
            bin_dir=bin_dir.expanduser().resolve(),
            windows=win,
            modify_path=not args.no_modify_path,
            python=sys.executable,
            fetch=fetch,
            runner=runner,
            user_path=user_path if user_path is not None else system_user_path(),
            out=(lambda _msg: None) if args.quiet else print,
            environ=env,
            script_dir=script_dir if script_dir is not None else Path(__file__).resolve().parent,
            ask=None if args.quiet else ask or terminal_ask(env),
        )
        if args.uninstall:
            return do_uninstall(ctx)
        return do_install(args, ctx, upgrade=args.upgrade)
    except UsageError as exc:
        print(f"install.py: {exc}", file=sys.stderr)
        return 2
    except InstallError as exc:
        print(f"install.py: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"install.py: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
