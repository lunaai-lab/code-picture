"""Build the release archives: codepicture-X.Y.Z.zip and codepicture-X.Y.Z.tar.gz.

    python3 -I .github/scripts/make_bundle.py VERSION PKG_DIR OUT_DIR [--no-sdist]

Both archives hold one folder, codepicture-X.Y.Z/, with:
  codepicture-X.Y.Z-py3-none-any.whl   the package (what install.py installs)
  codepicture-X.Y.Z.tar.gz             the sdist (skipped with --no-sdist, for tests)
  install.py, install.sh, install.ps1  the installer and its wrappers (scripts/)
  requirements-extras.txt              hash lock of the language extras (install.py --extras)
  README.md                            install, use, upgrade, uninstall, known issues
  LICENSE
  SHA256SUMS                           checksums of every file above (install.py uses it)

README.md comes from .github/release/BUNDLE_README.md: {{VERSION}} is filled in, and
{{KNOWN_ISSUES}} gets the block between the known-issues markers in the repo README, so the
README and every release say the same thing. Entries are sorted and timestamps fixed, so
the same inputs give the same archives. Stdlib only.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import re
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "codepicture"
START = "<!-- known-issues:start -->"
END = "<!-- known-issues:end -->"
SCRIPTS = ("install.py", "install.sh", "install.ps1")
# The hash lock install.py --extras reads (same pins as the wheel's optional dependencies).
EXTRAS_LOCK = ROOT / ".github" / "security" / "requirements-extras.txt"
EXECUTABLE = {"install.sh", "install.py"}
# 1980-01-01, the earliest time a zip can hold; tar gets the same.
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
FIXED_EPOCH = 315532800


def known_issues(readme: str) -> str:
    """The Markdown between the known-issues markers, stripped."""
    start, end = readme.find(START), readme.find(END)
    if start < 0 or end < start:
        raise SystemExit(f"README has no {START} ... {END} block")
    return readme[start + len(START) : end].strip()


def render_readme(template: str, version: str, issues: str) -> str:
    text = template.replace("{{VERSION}}", version).replace(
        "{{KNOWN_ISSUES}}", f"{START}\n{issues}\n{END}"
    )
    left = re.findall(r"\{\{[A-Z_]+\}\}", text)
    if left:
        raise SystemExit(f"unfilled placeholders in the bundle README: {sorted(set(left))}")
    return text


def bundle_files(version: str, pkg_dir: Path, sdist: bool = True) -> dict[str, bytes]:
    """{name: bytes} for every file in codepicture-X.Y.Z/, SHA256SUMS included."""
    wanted = [f"{PACKAGE}-{version}-py3-none-any.whl"]
    if sdist:
        wanted.append(f"{PACKAGE}-{version}.tar.gz")
    files: dict[str, bytes] = {}
    for name in wanted:
        path = pkg_dir / name
        if not path.is_file():
            raise SystemExit(f"missing {path}")
        files[name] = path.read_bytes()
    for name in SCRIPTS:
        files[name] = (ROOT / "scripts" / name).read_bytes()
    files[EXTRAS_LOCK.name] = EXTRAS_LOCK.read_bytes()
    files["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    template = (ROOT / ".github" / "release" / "BUNDLE_README.md").read_text(encoding="utf-8")
    issues = known_issues((ROOT / "README.md").read_text(encoding="utf-8"))
    files["README.md"] = render_readme(template, version, issues).encode("utf-8")
    sums = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    )
    files["SHA256SUMS"] = sums.encode("utf-8")
    return files


def _mode(name: str) -> int:
    return 0o755 if name in EXECUTABLE else 0o644


def write_zip(path: Path, folder: str, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(files):
            info = zipfile.ZipInfo(f"{folder}/{name}", date_time=FIXED_TIME)
            info.external_attr = (0o100000 | _mode(name)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, files[name])


def write_tar(path: Path, folder: str, files: dict[str, bytes]) -> None:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tf:
        top = tarfile.TarInfo(folder)
        top.type, top.mode, top.mtime = tarfile.DIRTYPE, 0o755, FIXED_EPOCH
        tf.addfile(top)
        for name in sorted(files):
            info = tarfile.TarInfo(f"{folder}/{name}")
            info.size, info.mode, info.mtime = len(files[name]), _mode(name), FIXED_EPOCH
            tf.addfile(info, io.BytesIO(files[name]))
    with path.open("wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=FIXED_EPOCH) as gz:
        gz.write(raw.getvalue())


def make(version: str, pkg_dir: Path, out_dir: Path, sdist: bool = True) -> list[Path]:
    folder = f"{PACKAGE}-{version}"
    files = bundle_files(version, pkg_dir, sdist)
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path, tar_path = out_dir / f"{folder}.zip", out_dir / f"{folder}.tar.gz"
    write_zip(zip_path, folder, files)
    write_tar(tar_path, folder, files)
    return [zip_path, tar_path]


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if a != "--no-sdist"]
    if len(args) != 3:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    version, pkg_dir, out_dir = args
    if not re.fullmatch(r"\d+\.\d+\.\d+(\.dev\d+)?", version):
        print(f"bad version {version!r}", file=sys.stderr)
        return 2
    for path in make(version, Path(pkg_dir), Path(out_dir), sdist="--no-sdist" not in argv):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
