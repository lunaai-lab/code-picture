"""Download, verify and vendor the pinned mermaid.js bundle.

The HTML output inlines src/codepicture/assets/mermaid.min.js so it works offline. This
script fetches the npm tarball for MERMAID_VERSION, checks the registry's sha512 integrity
and the pinned SHA-256 of mermaid.min.js, then writes the bundle and its license files.

Usage:
  python3 -I scripts/update_mermaid.py            # download and write the assets
  python3 -I scripts/update_mermaid.py --check    # only verify the committed bundle

To upgrade: change MERMAID_VERSION, run once with --accept-new-hash to print the new
SHA-256, review the release notes, then pin MERMAID_SHA256 here and in
src/codepicture/render/html.py.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

MERMAID_VERSION = "12.4.1"
MERMAID_SHA256 = "9b5293fd4b93ee841010d1089147c585d2a29a7f9605070d2a0d8d3c32f90820"
REGISTRY = "https://registry.npmjs.org/mermaid"
ASSETS = Path(__file__).resolve().parent.parent / "src" / "codepicture" / "assets"
MEMBERS = {
    "package/dist/mermaid.min.js": "mermaid.min.js",
    "package/LICENSE": "MERMAID_LICENSE",
    "package/THIRD_PARTY_NOTICES": "MERMAID_THIRD_PARTY_NOTICES",
}


def _get(url: str) -> bytes:
    if not url.startswith("https://registry.npmjs.org/"):
        raise SystemExit(f"refusing to download from {url}")
    # Bandit B310: the scheme and host are checked above.
    with urllib.request.urlopen(url, timeout=60) as response:  # nosec B310
        data: bytes = response.read()
    return data


def check() -> int:
    digest = hashlib.sha256((ASSETS / "mermaid.min.js").read_bytes()).hexdigest()
    if digest != MERMAID_SHA256:
        print(f"mermaid.min.js SHA-256 {digest} does not match pin {MERMAID_SHA256}")
        return 1
    print(f"mermaid.min.js matches Mermaid {MERMAID_VERSION}")
    return 0


def update(accept_new_hash: bool) -> int:
    meta = json.loads(_get(f"{REGISTRY}/{MERMAID_VERSION}"))
    tarball = _get(meta["dist"]["tarball"])
    algorithm, _, expected = meta["dist"]["integrity"].partition("-")
    actual = base64.b64encode(hashlib.new(algorithm, tarball).digest()).decode()
    if actual != expected:
        print("npm tarball integrity check failed")
        return 1
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as archive:
        for member, name in MEMBERS.items():
            extracted = archive.extractfile(member)
            if extracted is None:
                print(f"{member} missing from the tarball")
                return 1
            files[name] = extracted.read()
    digest = hashlib.sha256(files["mermaid.min.js"]).hexdigest()
    if digest != MERMAID_SHA256 and not accept_new_hash:
        print(f"mermaid.min.js SHA-256 {digest} does not match pin {MERMAID_SHA256}")
        return 1
    if b"</script" in files["mermaid.min.js"].lower():
        print("bundle contains '</script'; the HTML renderer escapes it, but review this")
    for name, data in files.items():
        (ASSETS / name).write_bytes(data)
    print(f"wrote Mermaid {MERMAID_VERSION} (sha256 {digest}) to {ASSETS}")
    return 0


if __name__ == "__main__":
    if "--check" in sys.argv:
        raise SystemExit(check())
    raise SystemExit(update("--accept-new-hash" in sys.argv))
