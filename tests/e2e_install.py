"""End-to-end check of the installers on the current OS (CI `installer` job).

    python tests/e2e_install.py DIST_DIR [--network]

DIST_DIR holds the freshly built wheel. The script then, in a throwaway home folder,
  1. installs that wheel through the platform wrapper (install.sh, or install.ps1 on Windows)
     with a SHA256SUMS check, and on Windows lets it add the launcher folder to the user PATH,
  2. runs the launcher from a folder that has its own `codepicture` package (must not shadow),
     and draws a map of this repository with it,
  3. checks that --upgrade is a no-op on the same version and --upgrade --force reinstalls,
  4. builds a release archive (make_bundle.py), unpacks it and installs from its folder with
     no wheel named: the bundled wheel, checked against the bundled SHA256SUMS, no download,
     --github-action writes the workflow into a git repository; uninstall leaves it there,
  5. with --network: installs the latest GitHub Release into a second home, and installs the
     unpacked archive with --extras all (hash-checked tree-sitter wheels from PyPI), draws
     the Java, C# and Rust fixtures with it, and checks that --upgrade --force keeps them;
     on Linux also runs the workflow's own install step against the built archive,
  6. uninstalls them and checks that no files, launcher or PATH entry are left.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
WINDOWS = os.name == "nt"


def check(cond: bool, message: str) -> None:
    if not cond:
        print(f"FAIL: {message}", file=sys.stderr)
        raise SystemExit(1)
    print(f"ok: {message}")


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)
    print(f"$ {' '.join(cmd)}\n{proc.stdout}{proc.stderr}", end="")
    return proc


def wrapper(*args: str, folder: Path = SCRIPTS) -> list[str]:
    if WINDOWS:
        ps = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
        return [*ps, "-File", str(folder / "install.ps1"), *args]
    return ["sh", str(folder / "install.sh"), *args]


def user_path() -> str:
    if sys.platform != "win32":
        return ""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        try:
            return str(winreg.QueryValueEx(key, "Path")[0])
        except FileNotFoundError:
            return ""


def in_user_path(directory: Path) -> bool:
    want = os.path.normcase(os.path.normpath(str(directory)))
    return any(
        os.path.normcase(os.path.normpath(p)) == want for p in user_path().split(";") if p.strip()
    )


def check_action_install(workflow: Path, archives: Path, version: str, tmp: Path) -> None:
    """Run the workflow's install step, with `curl` serving the archive that was just built."""
    text = workflow.read_text(encoding="utf-8")
    step = text[text.index("- name: Install codepicture") :]
    step = step[step.index("run: |\n") + len("run: |\n") : step.index("      - name: Draw")]
    fake = tmp / "fakebin"
    fake.mkdir()
    archive = archives / f"codepicture-{version}.zip"
    (fake / "curl").write_text(f"#!/bin/sh\ncp '{archive}' codepicture.zip\n", encoding="utf-8")
    (fake / "curl").chmod(0o755)
    checkout = tmp / "checkout"  # files of a pull request, which the step must not run
    checkout.mkdir()
    for name in ("pip.py", "json.py"):
        (checkout / name).write_text("raise SystemExit('shadowed')\n")

    def install(name: str, sha256: str) -> tuple[subprocess.CompletedProcess[str], Path]:
        venv, work = tmp / f"{name}-venv", tmp / f"{name}-temp"
        work.mkdir()
        run([sys.executable, "-I", "-m", "venv", str(venv)])
        env = dict(os.environ)
        env["PATH"] = os.pathsep.join([str(fake), str(venv / "bin"), env["PATH"]])
        env |= {
            "RUNNER_TEMP": str(work),
            "CODEPICTURE_REF": f"v{version}",
            "CODEPICTURE_SHA256": sha256,
        }
        cmd = ["bash", "-e", "-c", textwrap.dedent(step)]
        proc = subprocess.run(cmd, cwd=checkout, env=env, capture_output=True, text=True)
        return proc, venv / "bin" / "codepicture"

    found = re.search(r'CODEPICTURE_SHA256: "([0-9a-f]{64})"', text)
    assert found
    proc, cli = install("action", found.group(1))
    check(proc.returncode == 0, f"the Action's install step works {proc.stderr[-500:]}")
    proc = run([str(cli), "map", str(ROOT / "tests/fixtures/java"), "--format", "mermaid"])
    check(
        proc.returncode == 0 and "skipped: install" not in proc.stdout,
        "the Action's codepicture draws Java",
    )
    proc, cli = install("tampered", "0" * 64)
    check(proc.returncode != 0 and not cli.exists(), "a wheel with another hash is not installed")


def main() -> int:
    dist = Path(sys.argv[1]).resolve()
    network = "--network" in sys.argv[2:]
    wheels = sorted(dist.glob("codepicture-*-py3-none-any.whl"))
    check(len(wheels) == 1, f"one wheel in {dist}")
    wheel = wheels[0]
    version = wheel.name.split("-")[1]

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td).resolve()
        staged = tmp / "dist"
        staged.mkdir()
        (staged / wheel.name).write_bytes(wheel.read_bytes())
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        (staged / "SHA256SUMS").write_text(f"{digest}  {wheel.name}\n", encoding="utf-8")
        home, bin_dir = tmp / "home", tmp / "bin"
        where = ["--home", str(home), "--bin-dir", str(bin_dir)]
        launcher = bin_dir / ("codepicture.cmd" if WINDOWS else "codepicture")
        before = user_path()

        start = tmp / "start"  # the installer ignores Python files where it is started
        start.mkdir()
        for name in ("venv.py", "pip.py", "ensurepip.py", "json.py"):
            (start / name).write_text("raise SystemExit('shadowed')\n")
        proc = run(wrapper("--wheel", str(staged / wheel.name), *where), cwd=start)
        check(proc.returncode == 0, "install through the wrapper")
        check("checksum not verified" not in proc.stdout, "wheel checked against SHA256SUMS")
        check(launcher.is_file(), f"launcher at {launcher}")
        if WINDOWS:
            check(in_user_path(bin_dir), "launcher folder added to the user PATH")

        shadow = tmp / "repo"
        (shadow / "codepicture").mkdir(parents=True)
        (shadow / "codepicture" / "__init__.py").write_text("raise SystemExit('shadowed')\n")
        proc = run([str(launcher), "--version"], cwd=shadow)
        check(proc.stdout.strip() == f"codepicture {version}", "launcher runs the installed CLI")
        out = tmp / "map"
        proc = run([str(launcher), "map", str(ROOT), "--format", "html", "--out", str(out)])
        check(proc.returncode == 0 and (out / "map.html").is_file(), "launcher draws a repo map")

        proc = run(wrapper("--upgrade", "--wheel", str(staged / wheel.name), *where))
        check(proc.returncode == 0 and "already installed" in proc.stdout, "upgrade is a no-op")
        venvs = sorted(home.glob("venv-*"))
        proc = run(wrapper("--upgrade", "--force", "--wheel", str(staged / wheel.name), *where))
        after = sorted(home.glob("venv-*"))
        check(proc.returncode == 0 and len(after) == 1 and after != venvs, "forced reinstall")

        proc = run(wrapper("--uninstall", *where))
        check(proc.returncode == 0, "uninstall")
        check(not home.exists() and not launcher.exists(), "no files or launcher left")
        if WINDOWS:
            check(not in_user_path(bin_dir), "launcher folder removed from the user PATH")
            now = user_path()
            check(now == before, f"user PATH restored exactly ({before!r} -> {now!r})")

        archives = tmp / "archives"
        proc = run(
            [
                sys.executable,
                "-I",
                str(ROOT / ".github" / "scripts" / "make_bundle.py"),
                version,
                str(dist),
                str(archives),
                "--no-sdist",
            ]
        )
        check(proc.returncode == 0, "build the release archives")
        with zipfile.ZipFile(archives / f"codepicture-{version}.zip") as zf:
            zf.extractall(tmp / "unpacked")
        bundle = tmp / "unpacked" / f"codepicture-{version}"
        bundled = ["--home", str(tmp / "bhome"), "--bin-dir", str(tmp / "bbin"), "--no-modify-path"]
        target = tmp / "my repo"
        run(["git", "init", "--quiet", str(target)])
        proc = run(wrapper(*bundled, "--github-action", str(target), folder=bundle))
        check(proc.returncode == 0, "install from the unpacked archive, no wheel named")
        check(
            f"Installing codepicture {version}" in proc.stdout
            and "checksum not verified" not in proc.stdout,
            "bundled wheel installed and checked against the bundled SHA256SUMS",
        )
        proc = run([str(tmp / "bbin" / launcher.name), "--version"])
        check(proc.stdout.strip() == f"codepicture {version}", "bundle launcher runs")
        workflow = target / ".github" / "workflows" / "codepicture.yml"
        check(
            workflow.is_file()
            and f'CODEPICTURE_REF: "v{version}"' in workflow.read_text(encoding="utf-8"),
            "--github-action wrote the workflow, pinned to this version",
        )
        check(
            f'CODEPICTURE_SHA256: "{digest}"' in workflow.read_text(encoding="utf-8"),
            "the workflow holds the SHA-256 of the installed wheel",
        )
        if network and sys.platform == "linux":  # the workflow runs on ubuntu-latest
            check_action_install(workflow, archives, version, tmp)
        proc = run(wrapper("--uninstall", *bundled, folder=bundle))
        check(proc.returncode == 0 and not (tmp / "bhome").exists(), "bundle install uninstalled")
        check(workflow.is_file(), "uninstall leaves the repository's workflow alone")

        if network:
            net = ["--home", str(tmp / "net"), "--bin-dir", str(tmp / "netbin"), "--no-modify-path"]
            proc = run(wrapper(*net))
            check(proc.returncode == 0, "install the latest GitHub Release")
            netlauncher = tmp / "netbin" / launcher.name
            proc = run([str(netlauncher), "--version"])
            check(proc.stdout.startswith("codepicture "), "release launcher runs")
            proc = run(wrapper("--upgrade", *net))
            check(proc.returncode == 0, "upgrade from GitHub is a no-op on the latest release")
            proc = run(wrapper("--uninstall", *net))
            check(proc.returncode == 0 and not (tmp / "net").exists(), "release uninstalled")

            ext = ["--home", str(tmp / "ext"), "--bin-dir", str(tmp / "extbin"), "--no-modify-path"]
            extlauncher = tmp / "extbin" / launcher.name
            proc = run(wrapper("--extras", "all", *ext, folder=bundle))
            check(
                proc.returncode == 0 and "with extras all" in proc.stdout,
                "install from the unpacked archive with --extras all",
            )
            check("not verified" not in proc.stdout, "extras lock checked against SHA256SUMS")
            proc = run(wrapper("--upgrade", "--force", "--wheel", str(bundle / wheel.name), *ext))
            check(proc.returncode == 0 and "with extras all" in proc.stdout, "upgrade keeps extras")
            for lang in ("java", "csharp", "rust"):
                fixture = ROOT / "tests" / "fixtures" / lang
                proc = run([str(extlauncher), "map", str(fixture), "--format", "mermaid"])
                check(
                    proc.returncode == 0
                    and "flowchart" in proc.stdout
                    and "skipped: install" not in proc.stdout,
                    f"{lang} fixture drawn with the installed extras",
                )
            proc = run(wrapper("--uninstall", *ext))
            check(proc.returncode == 0 and not (tmp / "ext").exists(), "extras install uninstalled")
    print("installer end-to-end: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
