"""Tests for scripts/install.py: install, upgrade and uninstall of the CLI."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from scripts import install

# ---- helpers ------------------------------------------------------------------------------------


def make_wheel(dest: Path, version: str) -> Path:
    """A minimal pure-Python codepicture wheel whose `--version` prints the version."""
    files = {
        "codepicture/__init__.py": f'__version__ = "{version}"\n',
        "codepicture/__main__.py": (
            "import sys\n"
            "from codepicture import __version__\n"
            "if sys.argv[1:] == ['--version']:\n"
            "    print(f'codepicture {__version__}')\n"
            "else:\n"
            "    print('args', sys.argv[1:])\n"
        ),
        f"codepicture-{version}.dist-info/METADATA": (
            f"Metadata-Version: 2.1\nName: codepicture\nVersion: {version}\n"
        ),
        f"codepicture-{version}.dist-info/WHEEL": (
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        ),
    }
    record_name = f"codepicture-{version}.dist-info/RECORD"
    lines = []
    for name, text in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b"=")
        lines.append(f"{name},sha256={digest.decode()},{len(text.encode())}")
    lines.append(f"{record_name},,")
    files[record_name] = "\n".join(lines) + "\n"
    path = dest / install.wheel_name(version)
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return path


def sums_for(*paths: Path) -> str:
    return "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in paths)


class FakeUserPath(install.UserPath):
    def __init__(self, value: str = r"C:\Tools;%USERPROFILE%\bin") -> None:
        self.value = value
        self.kind = 2
        self.writes = 0

    def get(self) -> tuple[str, int]:
        return self.value, self.kind

    def set(self, value: str, kind: int) -> None:
        self.value, self.kind = value, kind
        self.writes += 1


class FakeRunner:
    """Stands in for venv + pip: creates the venv python file and answers --version."""

    def __init__(self, windows: bool, fail_step: str | None = None, prints: str | None = None):
        self.windows = windows
        self.fail_step = fail_step
        self.prints = prints
        self.version = ""
        self.calls: list[list[str]] = []

    def __call__(self, cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
        cmd = list(cmd)
        self.calls.append(cmd)
        if cmd[1:3] == ["-m", "venv"]:
            if self.fail_step == "venv":
                return subprocess.CompletedProcess(cmd, 1, "", "ensurepip is not available")
            py = install.venv_python(Path(cmd[3]), self.windows)
            py.parent.mkdir(parents=True)
            py.write_text("python")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "pip" in cmd:
            if self.fail_step == "pip":
                return subprocess.CompletedProcess(cmd, 1, "", "pip broke")
            self.version = install.WHEEL_RE.match(Path(cmd[-1]).name).group(1)  # type: ignore[union-attr]
            return subprocess.CompletedProcess(cmd, 0, "", "")
        out = self.prints if self.prints is not None else f"codepicture {self.version}\n"
        return subprocess.CompletedProcess(cmd, 0, out, "")


def fake_main(
    tmp_path: Path,
    argv: list[str],
    *,
    windows: bool = False,
    runner: FakeRunner | None = None,
    user_path: install.UserPath | None = None,
    fetch: install.Fetch | None = None,
    path_env: str = "",
    script_dir: Path | None = None,
) -> int:
    def no_fetch(url: str) -> bytes:
        raise AssertionError(f"unexpected download {url}")

    return install.main(
        ["--home", str(tmp_path / "home"), "--bin-dir", str(tmp_path / "bin"), *argv],
        environ={"PATH": path_env},
        fetch=fetch or no_fetch,
        runner=runner or FakeRunner(windows),
        user_path=user_path or FakeUserPath(),
        windows=windows,
        script_dir=script_dir or tmp_path / "no-bundle",
    )


# ---- locations and launcher ---------------------------------------------------------------------


def test_default_home_and_bin_dir() -> None:
    home = Path("/u")
    assert install.default_home({}, False, home) == home / ".local/share/codepicture"
    assert install.default_home({"XDG_DATA_HOME": "/x"}, False, home) == Path("/x/codepicture")
    assert install.default_home({"LOCALAPPDATA": "/l"}, True, home) == Path("/l/codepicture")
    assert install.default_home({}, True, home) == home / "AppData/Local/codepicture"
    assert install.default_home({"CODEPICTURE_HOME": "/c"}, True, home) == Path("/c")
    assert install.default_bin_dir({}, False, home, Path("/h")) == home / ".local/bin"
    assert install.default_bin_dir({}, True, home, Path("/h")) == Path("/h/bin")
    assert install.default_bin_dir({"CODEPICTURE_BIN_DIR": "/b"}, True, home, home) == Path("/b")


def test_launcher_text_runs_isolated() -> None:
    posix = install.launcher_text(PurePosixPath("/a b/bin/python"), False)
    assert posix.startswith("#!/bin/sh\n") and install.MARKER in posix
    assert "exec '/a b/bin/python' -I -m codepicture \"$@\"" in posix
    win = install.launcher_text(PureWindowsPath(r"C:\100%\Scripts\python.exe"), True)
    assert '"C:\\100%%\\Scripts\\python.exe" -I -m codepicture %*' in win
    assert win.endswith("exit /b %ERRORLEVEL%\r\n") and install.MARKER in win


def test_is_our_launcher_missing_file(tmp_path: Path) -> None:
    assert not install.is_our_launcher(tmp_path / "nope")


def test_path_helpers() -> None:
    d = Path("C:/Users/me/codepicture/bin")
    value = "C:/Tools;;C:/Users/me/codepicture/bin/"
    assert install.path_contains(value, d, ";")
    assert install.path_add(value, d, ";") == value
    assert install.path_remove(value, d, ";") == "C:/Tools;"
    assert not install.path_contains("", d, ";")
    for original in ["", "C:/Tools", "C:/Tools;", "C:/A;;%USERPROFILE%/b;", ";C:/A"]:
        added = install.path_add(original, d, ";")
        assert install.path_contains(added, d, ";")
        assert added.startswith(original)
        assert install.path_remove(added, d, ";") == original


def test_base_user_path_is_abstract() -> None:
    with pytest.raises(NotImplementedError):
        install.UserPath().get()
    with pytest.raises(NotImplementedError):
        install.UserPath().set("", 1)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX has no persistent user PATH")
def test_system_user_path_posix() -> None:
    assert install.system_user_path() is None


# ---- checksums and downloads --------------------------------------------------------------------

HEX = "a" * 64


def test_parse_checksums_formats() -> None:
    text = f"{HEX}  dist/x.whl\n{'B' * 64} *y.tar.gz\nnot a line\n"
    assert install.parse_checksums(text) == {"x.whl": HEX, "y.tar.gz": "b" * 64}


def test_wheel_in() -> None:
    assert install.wheel_in({install.wheel_name("1.2.3"): HEX, "SHA256SUMS": HEX}) == (
        "codepicture-1.2.3-py3-none-any.whl",
        "1.2.3",
    )
    with pytest.raises(install.InstallError, match="found 0"):
        install.wheel_in({"other.whl": HEX})
    two = {install.wheel_name("1.0.0"): HEX, install.wheel_name("2.0.0"): HEX}
    with pytest.raises(install.InstallError, match="found 2"):
        install.wheel_in(two)


def release_fetch(
    tmp_path: Path, version: str, *, tamper: bool = False
) -> tuple[list[str], install.Fetch]:
    wheel = make_wheel(tmp_path, version)
    sums = sums_for(wheel).encode()
    seen: list[str] = []

    def fetch(url: str) -> bytes:
        seen.append(url)
        if url.endswith("/SHA256SUMS"):
            return sums
        assert url == f"{install.RELEASES}/download/v{version}/{wheel.name}"
        return wheel.read_bytes() + (b"x" if tamper else b"")

    return seen, fetch


def test_fetch_release_latest_and_pinned(tmp_path: Path) -> None:
    seen, fetch = release_fetch(tmp_path, "1.2.3")
    dest = tmp_path / "dl"
    dest.mkdir()
    pkg = install.fetch_release(None, dest, fetch)
    assert (pkg.version, pkg.verified) == ("1.2.3", True)
    assert seen[0] == f"{install.RELEASES}/latest/download/SHA256SUMS"
    assert pkg.path.read_bytes() == (tmp_path / install.wheel_name("1.2.3")).read_bytes()
    seen.clear()
    install.fetch_release("1.2.3", dest, fetch)
    assert seen[0] == f"{install.RELEASES}/download/v1.2.3/SHA256SUMS"
    with pytest.raises(install.InstallError, match="not version 9.9.9"):
        install.fetch_release("9.9.9", dest, fetch)


def make_release_zip(dest: Path, version: str, *, wheel: bool = True) -> Path:
    """codepicture-X.Y.Z.zip as the release job builds it (only the parts install.py reads)."""
    folder = f"codepicture-{version}"
    path = dest / f"{folder}.zip"
    with zipfile.ZipFile(path, "w") as zf:
        if wheel:
            built = make_wheel(dest, version)
            zf.write(built, f"{folder}/{built.name}")
        zf.writestr(f"{folder}/README.md", "readme\n")
    return path


def archive_fetch(
    tmp_path: Path, version: str, *, tamper: bool = False, wheel: bool = True
) -> tuple[list[str], install.Fetch]:
    src = tmp_path / "release"
    src.mkdir(exist_ok=True)
    archive = make_release_zip(src, version, wheel=wheel)
    tar = src / f"codepicture-{version}.tar.gz"
    tar.write_bytes(b"tar")
    sums = sums_for(archive, tar).encode()
    seen: list[str] = []

    def fetch(url: str) -> bytes:
        seen.append(url)
        if url.endswith("/SHA256SUMS"):
            return sums
        assert url == f"{install.RELEASES}/download/v{version}/{archive.name}"
        return archive.read_bytes() + (b"x" if tamper else b"")

    return seen, fetch


def test_archive_in() -> None:
    assert install.archive_in({"codepicture-1.2.3.zip": HEX, "SHA256SUMS": HEX}) == (
        "codepicture-1.2.3.zip",
        "1.2.3",
    )
    assert install.archive_in({install.wheel_name("1.2.3"): HEX}) is None
    two = {"codepicture-1.0.0.zip": HEX, "codepicture-2.0.0.zip": HEX}
    with pytest.raises(install.InstallError, match="found 2"):
        install.archive_in(two)


def test_fetch_release_takes_the_wheel_out_of_the_zip(tmp_path: Path) -> None:
    seen, fetch = archive_fetch(tmp_path, "1.3.0")
    dest = tmp_path / "dl"
    dest.mkdir()
    pkg = install.fetch_release(None, dest, fetch)
    assert (pkg.version, pkg.verified, pkg.path.name) == (
        "1.3.0",
        True,
        install.wheel_name("1.3.0"),
    )
    assert seen == [
        f"{install.RELEASES}/latest/download/SHA256SUMS",
        f"{install.RELEASES}/download/v1.3.0/codepicture-1.3.0.zip",
    ]
    want = (tmp_path / "release" / install.wheel_name("1.3.0")).read_bytes()
    assert pkg.path.read_bytes() == want


def test_fetch_release_zip_errors(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    _, fetch = archive_fetch(tmp_path / "a", "1.3.0", tamper=True)
    with pytest.raises(install.InstallError, match="checksum mismatch"):
        install.fetch_release(None, tmp_path, fetch)
    (tmp_path / "b").mkdir()
    _, fetch = archive_fetch(tmp_path / "b", "1.3.0", wheel=False)
    with pytest.raises(install.InstallError, match="has no codepicture-1.3.0/"):
        install.fetch_release(None, tmp_path, fetch)
    with pytest.raises(install.InstallError, match="not a valid zip"):
        install.wheel_from_zip(b"not a zip", "1.3.0")


def test_wheel_from_zip_refuses_huge_member(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = make_release_zip(tmp_path, "1.3.0").read_bytes()
    monkeypatch.setattr(install, "MAX_WHEEL_BYTES", 10)
    with pytest.raises(install.InstallError, match="too large"):
        install.wheel_from_zip(data, "1.3.0")


def test_install_from_an_unpacked_release_uses_the_bundled_wheel(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle = tmp_path / "codepicture-1.4.0"
    bundle.mkdir()
    wheel = make_wheel(bundle, "1.4.0")
    (bundle / "SHA256SUMS").write_text(sums_for(wheel))
    assert fake_main(tmp_path, [], script_dir=bundle) == 0  # no download
    out = capsys.readouterr().out
    assert "Installed codepicture 1.4.0" in out and "checksum not verified" not in out
    # --upgrade and --version always go to GitHub, even from a bundle.
    seen, fetch = archive_fetch(tmp_path, "1.5.0")
    assert fake_main(tmp_path, ["--upgrade"], script_dir=bundle, fetch=fetch) == 0
    assert seen[0].endswith("/latest/download/SHA256SUMS")
    make_wheel(bundle, "1.4.1")
    assert fake_main(tmp_path, ["--force"], script_dir=bundle) == 2  # two wheels: ambiguous


def test_fetch_release_rejects_tampered_wheel(tmp_path: Path) -> None:
    _, fetch = release_fetch(tmp_path, "1.2.3", tamper=True)
    with pytest.raises(install.InstallError, match="checksum mismatch"):
        install.fetch_release(None, tmp_path, fetch)


def test_http_get_only_downloads_releases() -> None:
    with pytest.raises(install.InstallError, match="refusing"):
        install.http_get("https://example.com/x")


class _Resp:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self.data


def test_http_get_success_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    url = f"{install.RELEASES}/latest/download/SHA256SUMS"
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: _Resp(b"ok"))
    assert install.http_get(url) == b"ok"

    def http_error(req: object, timeout: float) -> _Resp:
        raise urllib.error.HTTPError(url, 404, "nf", None, None)  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request, "urlopen", http_error)
    with pytest.raises(install.InstallError, match="HTTP 404"):
        install.http_get(url)

    def ssl_error(req: object, timeout: float) -> _Resp:
        raise urllib.error.URLError("[SSL: CERTIFICATE_VERIFY_FAILED] nope")

    monkeypatch.setattr(urllib.request, "urlopen", ssl_error)
    with pytest.raises(install.InstallError, match="Install Certificates"):
        install.http_get(url)


# ---- local wheels -------------------------------------------------------------------------------


def test_local_wheel_checks(tmp_path: Path) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    assert not install.local_wheel(wheel, None).verified
    (tmp_path / "SHA256SUMS").write_text(sums_for(wheel))
    pkg = install.local_wheel(wheel, None)
    assert (pkg.version, pkg.verified) == ("1.0.0", True)
    (tmp_path / "SHA256SUMS").write_text(f"{HEX}  {wheel.name}\n")
    with pytest.raises(install.InstallError, match="checksum mismatch"):
        install.local_wheel(wheel, None)
    other = tmp_path / "other.txt"
    other.write_text(f"{HEX}  something-else.whl\n")
    with pytest.raises(install.InstallError, match="not listed"):
        install.local_wheel(wheel, other)
    with pytest.raises(install.UsageError, match="does not exist"):
        install.local_wheel(wheel, tmp_path / "missing")
    with pytest.raises(install.UsageError, match="not a codepicture wheel"):
        install.local_wheel(tmp_path / "evil.whl", None)
    with pytest.raises(install.UsageError, match="does not exist"):
        install.local_wheel(tmp_path / install.wheel_name("3.0.0"), None)


# ---- manifest -----------------------------------------------------------------------------------


def test_manifest_round_trip_and_errors(tmp_path: Path) -> None:
    assert install.read_manifest(tmp_path) is None
    m = install.Manifest(version="1.0.0", venv="v", launcher="l", path_added="p", source="s")
    install.write_manifest(tmp_path, m)
    assert install.read_manifest(tmp_path) == m
    (tmp_path / "install.json").write_text("{bad")
    with pytest.raises(install.InstallError, match="cannot read"):
        install.read_manifest(tmp_path)
    (tmp_path / "install.json").write_text(json.dumps({"schema": 99}))
    with pytest.raises(install.InstallError, match="unknown format"):
        install.read_manifest(tmp_path)
    (tmp_path / "install.json").write_text(json.dumps({"schema": 1, "version": "1"}))
    with pytest.raises(install.InstallError, match="missing"):
        install.read_manifest(tmp_path)


# ---- CLI flows with a fake venv (both platforms, any OS) ----------------------------------------


@pytest.mark.parametrize("windows", [False, True])
def test_install_upgrade_uninstall_flow(tmp_path: Path, windows: bool) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    w1, w2 = make_wheel(dist, "1.0.0"), make_wheel(dist, "1.1.0")
    up = FakeUserPath()
    runner = FakeRunner(windows)
    home, bin_dir = tmp_path / "home", tmp_path / "bin"

    def go(*argv: str) -> int:
        return fake_main(tmp_path, list(argv), windows=windows, runner=runner, user_path=up)

    assert go("--upgrade", "--wheel", str(w1)) == 2  # nothing to upgrade yet
    assert go("--wheel", str(w1)) == 0
    manifest = install.read_manifest(home)
    assert manifest is not None and manifest.version == "1.0.0"
    launcher = install.launcher_path(bin_dir, windows)
    assert install.is_our_launcher(launcher)
    assert Path(manifest.venv).parent == home
    if windows:
        assert install.path_contains(up.value, bin_dir, ";") and manifest.path_added
    else:
        assert up.writes == 0 and manifest.path_added is None

    assert go("--wheel", str(w1)) == 0  # same version: no-op
    assert install.read_manifest(home) == manifest
    assert go("--upgrade", "--wheel", str(w2)) == 0
    upgraded = install.read_manifest(home)
    assert upgraded is not None and upgraded.version == "1.1.0"
    assert sorted(p.name for p in home.glob("venv-*")) == [Path(upgraded.venv).name]
    assert upgraded.path_added == manifest.path_added
    assert go("--upgrade", "--wheel", str(w1)) == 2  # downgrade needs --force
    assert go("--upgrade", "--wheel", str(w1), "--force") == 0

    assert go("--uninstall") == 0
    assert not home.exists() and not launcher.exists()
    assert up.value == r"C:\Tools;%USERPROFILE%\bin"
    assert go("--uninstall") == 0  # nothing left: still fine


def test_install_downloads_latest_release(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen, fetch = release_fetch(tmp_path, "2.0.0")
    assert fake_main(tmp_path, [], fetch=fetch, path_env=str(tmp_path / "bin")) == 0
    assert seen[0].endswith("/latest/download/SHA256SUMS")
    out = capsys.readouterr().out
    assert "Installed codepicture 2.0.0" in out and "not on your PATH" not in out


def test_install_hints(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    assert fake_main(tmp_path, ["--wheel", str(wheel)]) == 0
    out = capsys.readouterr().out
    assert "checksum not verified" in out and "is not on your PATH" in out
    assert fake_main(tmp_path, ["--wheel", str(wheel), "--force"], windows=True) == 0
    assert "Open a new terminal" in capsys.readouterr().out


def test_windows_no_modify_path(tmp_path: Path) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    up = FakeUserPath()
    argv = ["--wheel", str(wheel), "--no-modify-path"]
    assert fake_main(tmp_path, argv, windows=True, user_path=up) == 0
    assert up.writes == 0
    assert fake_main(tmp_path, ["--uninstall"], windows=True, user_path=up) == 0
    assert up.writes == 0


def test_windows_path_already_present(tmp_path: Path) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    up = FakeUserPath(str(tmp_path / "bin"))
    assert fake_main(tmp_path, ["--wheel", str(wheel)], windows=True, user_path=up) == 0
    manifest = install.read_manifest(tmp_path / "home")
    assert up.writes == 0 and manifest is not None and manifest.path_added is None


def test_uninstall_skips_path_already_removed(tmp_path: Path) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    up = FakeUserPath("")
    assert fake_main(tmp_path, ["--wheel", str(wheel)], windows=True, user_path=up) == 0
    up.value = ""  # the user cleaned PATH by hand
    assert fake_main(tmp_path, ["--uninstall"], windows=True, user_path=up) == 0
    assert up.writes == 1


@pytest.mark.parametrize(
    ("step", "message"),
    [("venv", "python3-venv"), ("pip", "pip broke")],
)
def test_failed_steps_leave_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], step: str, message: str
) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    runner = FakeRunner(False, fail_step=step)
    assert fake_main(tmp_path, ["--wheel", str(wheel)], runner=runner) == 1
    assert message in capsys.readouterr().err
    assert list((tmp_path / "home").glob("venv-*")) == []
    assert not (tmp_path / "bin").exists()


def test_wrong_version_output_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    runner = FakeRunner(False, prints="something else")
    assert fake_main(tmp_path, ["--wheel", str(wheel)], runner=runner) == 1
    assert "expected 'codepicture 1.0.0'" in capsys.readouterr().err
    assert list((tmp_path / "home").glob("venv-*")) == []


def test_foreign_launcher_is_never_overwritten_or_removed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    foreign = tmp_path / "bin" / "codepicture"
    foreign.parent.mkdir()
    foreign.write_text("#!/bin/sh\necho mine\n")
    assert fake_main(tmp_path, ["--wheel", str(wheel)]) == 1
    assert "not written by this installer" in capsys.readouterr().err
    assert foreign.read_text() == "#!/bin/sh\necho mine\n"
    assert list((tmp_path / "home").glob("venv-*")) == []
    assert fake_main(tmp_path, ["--uninstall"]) == 0
    assert "left" in capsys.readouterr().out and foreign.exists()


def test_uninstall_keeps_unrelated_files_in_home(tmp_path: Path) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    assert fake_main(tmp_path, ["--wheel", str(wheel)]) == 0
    keep = tmp_path / "home" / "notes.txt"
    keep.write_text("mine")
    assert fake_main(tmp_path, ["--uninstall"]) == 0
    assert keep.read_text() == "mine"
    assert list((tmp_path / "home").iterdir()) == [keep]


@pytest.mark.parametrize(
    "argv",
    [
        ["--version", "1.0"],
        ["--version", "1.0.0/../x"],
        ["--checksums", "x"],
        ["--uninstall", "--force"],
        ["--wheel", "nope.whl"],
    ],
)
def test_usage_errors(tmp_path: Path, argv: list[str]) -> None:
    assert fake_main(tmp_path, argv) == 2


def test_os_error_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "home").write_text("a file, not a folder")
    wheel = make_wheel(tmp_path, "1.0.0")
    assert fake_main(tmp_path, ["--wheel", str(wheel)]) == 1
    assert "install.py:" in capsys.readouterr().err


def test_quiet(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    wheel = make_wheel(tmp_path, "1.0.0")
    assert fake_main(tmp_path, ["--wheel", str(wheel), "--quiet"]) == 0
    assert capsys.readouterr().out == ""


# ---- real venv: install, run the launcher, upgrade, uninstall -----------------------------------


def run_launcher(launcher: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(launcher), *args], cwd=cwd, capture_output=True, text=True)


def test_real_install_upgrade_uninstall(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    w1, w2 = make_wheel(dist, "0.0.1"), make_wheel(dist, "0.0.2")
    (dist / "SHA256SUMS").write_text(sums_for(w1, w2))
    home, bin_dir = tmp_path / "home", tmp_path / "bin"
    windows = os.name == "nt"
    common = ["--home", str(home), "--bin-dir", str(bin_dir), "--no-modify-path", "--quiet"]

    def go(*argv: str) -> int:
        return install.main([*common, *argv], environ={}, user_path=FakeUserPath())

    assert go("--wheel", str(w1)) == 0
    launcher = install.launcher_path(bin_dir, windows)
    # A repo that has its own `codepicture` package must not shadow the installed one.
    repo = tmp_path / "repo"
    (repo / "codepicture").mkdir(parents=True)
    (repo / "codepicture" / "__init__.py").write_text("raise SystemExit('shadowed')\n")
    proc = run_launcher(launcher, repo, "--version")
    assert (proc.returncode, proc.stdout.strip()) == (0, "codepicture 0.0.1"), proc.stderr
    # cmd.exe expands %VAR% in a .cmd launcher's arguments, so only POSIX checks that.
    odd = "--x=a b" if windows else "--x=%PATH% $HOME"
    proc = run_launcher(launcher, repo, "map", "a b", odd)
    assert proc.stdout.strip() == f"args ['map', 'a b', {odd!r}]"

    assert go("--upgrade", "--wheel", str(w2)) == 0
    assert run_launcher(launcher, repo, "--version").stdout.strip() == "codepicture 0.0.2"
    assert len(list(home.glob("venv-*"))) == 1

    assert go("--uninstall") == 0
    assert not home.exists() and not launcher.exists()
