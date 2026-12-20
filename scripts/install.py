#!/usr/bin/env python3
"""Install, upgrade or uninstall the codepicture CLI for the current user.

    python3 install.py                         install the wheel in this release folder, or the
                                               latest GitHub Release when run on its own
    python3 install.py --version 0.1.0         install that release (downloaded)
    python3 install.py --wheel FILE            install a downloaded wheel (offline; checked
                                               against SHA256SUMS next to it when present)
    python3 install.py --upgrade               move to the latest release (no-op when current)
    python3 install.py --uninstall             remove the CLI, its launcher and its PATH entry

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
REPO = "lunaai-lab/code-picture"
RELEASES = f"https://github.com/{REPO}/releases"
MANIFEST = "install.json"
MANIFEST_SCHEMA = 1
# Written into every launcher; --uninstall removes a launcher only when it carries this.
MARKER = "codepicture launcher, managed by install.py"
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
WHEEL_RE = re.compile(r"^codepicture-(\d+\.\d+\.\d+)-py3-none-any\.whl$")
ZIP_RE = re.compile(r"^codepicture-(\d+\.\d+\.\d+)\.zip$")
# A wheel is far smaller; this only stops a broken archive from filling memory.
MAX_WHEEL_BYTES = 64 * 1024 * 1024
USER_AGENT = "codepicture-installer"
# Components this script manages. Milestone 2 adds the /code-picture command ("skill").
COMPONENTS = ("cli",)

Fetch = Callable[[str], bytes]
Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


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
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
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


@dataclass
class Package:
    """A verified wheel on disk, ready to install."""

    path: Path
    version: str
    source: str
    verified: bool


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
    if archive:
        data = wheel_from_zip(data, found)
    path = dest / wheel_name(found)
    path.write_bytes(data)
    return Package(path=path, version=found, source=url, verified=True)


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
    if sums_path.is_file():
        want = parse_checksums(sums_path.read_text(encoding="utf-8", errors="replace")).get(
            wheel.name
        )
        if want is None:
            raise InstallError(f"{wheel.name} is not listed in {sums_path}")
        if sha256_bytes(wheel.read_bytes()) != want:
            raise InstallError(f"checksum mismatch for {wheel.name} (checked against {sums_path})")
        verified = True
    elif checksums is not None:
        raise UsageError(f"{checksums} does not exist")
    return Package(
        path=wheel.resolve(), version=m.group(1), source=str(wheel.resolve()), verified=verified
    )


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
    return InstallError(f"{step} failed (exit {proc.returncode}):\n{detail}{hint}")


def build_venv(home: Path, package: Package, python: str, runner: Runner, windows: bool) -> Path:
    """Create a fresh venv next to any current one, install the wheel, and prove it runs."""
    home.mkdir(parents=True, exist_ok=True)
    venv = Path(tempfile.mkdtemp(prefix=f"venv-{package.version}-", dir=home))
    try:
        proc = runner([python, "-m", "venv", str(venv)])
        if proc.returncode != 0:
            raise _fail("creating the virtual environment", proc)
        py = str(venv_python(venv, windows))
        pip = [py, "-m", "pip", "install", "--no-index", "--no-deps", "--no-input"]
        proc = runner([*pip, "--disable-pip-version-check", "--quiet", str(package.path)])
        if proc.returncode != 0:
            raise _fail("pip install", proc)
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


def remove_old_venvs(home: Path, keep: Path) -> None:
    for entry in home.glob("venv-*"):
        if entry.is_dir() and entry.resolve() != keep.resolve():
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


def resolve_package(args: argparse.Namespace, ctx: Context, scratch: Path) -> Package:
    if args.wheel:
        return local_wheel(Path(args.wheel), Path(args.checksums) if args.checksums else None)
    if not args.upgrade and args.version is None:
        bundled = bundled_wheel(ctx.script_dir)
        if bundled is not None:
            return local_wheel(bundled, None)
    return fetch_release(args.version, scratch, ctx.fetch)


def do_install(args: argparse.Namespace, ctx: Context, *, upgrade: bool) -> int:
    current = read_manifest(ctx.home)
    if upgrade and current is None:
        raise UsageError(f"codepicture is not installed in {ctx.home}; run without --upgrade")
    with tempfile.TemporaryDirectory(prefix="codepicture-install-") as td:
        package = resolve_package(args, ctx, Path(td))
        if current is not None and not args.force:
            if package.version == current.version:
                ctx.out(f"codepicture {current.version} is already installed (--force reinstalls)")
                return 0
            if upgrade and version_key(package.version) < version_key(current.version):
                raise UsageError(
                    f"{package.version} is older than the installed {current.version}; "
                    "pass --force to downgrade"
                )
        if not package.verified:
            ctx.out(f"warning: no SHA256SUMS next to {package.path.name}; checksum not verified")
        ctx.out(f"Installing codepicture {package.version} into {ctx.home}")
        venv = build_venv(ctx.home, package, ctx.python, ctx.runner, ctx.windows)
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
    )
    write_manifest(ctx.home, manifest)
    remove_old_venvs(ctx.home, venv)
    was = f" (was {current.version})" if current and current.version != package.version else ""
    ctx.out(f"Installed codepicture {package.version}{was}: {launcher}")
    on_path = path_contains(ctx.environ.get("PATH", ""), ctx.bin_dir)
    if path_added and not on_path:
        ctx.out(f"Added {ctx.bin_dir} to your user PATH. Open a new terminal to use `codepicture`.")
    elif not on_path:
        ctx.out(f"{ctx.bin_dir} is not on your PATH. Add it, or run {launcher} directly.")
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
        # Only what this script creates: venvs, the manifest, the Windows bin folder.
        for entry in ctx.home.glob("venv-*"):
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
        if args.uninstall and (args.version or args.wheel or args.force):
            raise UsageError("--uninstall takes no --version, --wheel or --force")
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
