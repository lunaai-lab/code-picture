#!/usr/bin/env python3
"""Render docs/ into the site: fill {{VERSION}} and the What's new chapter (from Prompt-suite).

usage: render-site.py <version> <site-dir> <whats-new.md> [max-releases] [--repo OWNER/NAME]
       [--release-published-at TIMESTAMP --updated-at TIMESTAMP]
       [--previous-metadata PATH] [--known-issues README.md]
Runs at deploy time so the page needs no JavaScript.

Every published release gets a What's new entry. A curated section in
whats-new.md wins; with --repo, any release without one is generated from the
commit titles between its tag and the previous release (needs the gh CLI).
--known-issues fills {{KNOWN_ISSUES}} from the known-issues block of a README (the one
inside the release archive, so the site shows what that release says).
Titles without a Conventional Commits prefix are typed by wording, like
next-bump.sh: "Add ..." style -> Added, "Fix ..." -> Fixed, the rest stay under the hood.
"""

import hashlib
import html
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


def vkey(v):
    return tuple(int(p) for p in v.split("."))


def parse(text):
    rels, cur, sec = [], None, None
    for line in text.splitlines():
        m = re.match(r"##\s+(\d+\.\d+\.\d+)\s*(?:-\s*(\S+))?\s*$", line)
        if m:
            cur = {"v": m[1], "date": m[2] or "", "sec": {}}
            rels.append(cur)
            sec = None
        elif cur and (m := re.match(r"###\s+(\w+)\s*$", line)):
            sec = cur["sec"].setdefault(m[1], [])
        elif cur and line.startswith("- "):
            if sec is not None:
                sec.append(line[2:].strip())
        elif cur and line.strip() and sec is None:
            cur["text"] = line.strip()
    return rels


def inline(s):
    out = html.escape(s, quote=False)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    return re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)


UNDER_THE_HOOD = "Under-the-hood improvements: no visible changes in this release."
SCOPES = {
    "cli": "CLI",
    "html": "HTML",
    "installer": "Installer",
    "skill": "/code-picture",
    "action": "Action",
}
# Same feature words as next-bump.sh (minor bump), plus the usual fix words.
FEATURE_WORDS = re.compile(
    r"(add|adds|added|implement|implements|introduce|introduces|support|supports|enable|"
    r"enables|create|creates|new|allow|allows|expose|exposes|show|shows|let|lets|provide|"
    r"provides)([\s:]|$)",
    re.IGNORECASE,
)
FIX_WORDS = re.compile(r"(fix|fixes|fixed)([\s:]|$)", re.IGNORECASE)
MERGE_TITLE = re.compile(
    r"Merge (pull request|branch|remote-tracking|main|.* into )", re.IGNORECASE
)


def classify(subjects):
    """Turn commit titles into {Added|Changed|Fixed: [text]} in plain words.

    feat -> Added, fix -> Fixed, perf -> Changed. docs, ci, chore, test,
    refactor, build, style, merges and other unprefixed titles stay under the hood.
    """
    sec, seen = {}, set()
    for subj in subjects:
        subj = re.sub(r"\s*\(#\d+\)$", "", subj.strip())  # squash-merge PR suffix
        m = re.match(r"(\w+)(?:\(([\w-]+)\))?(!)?:\s*(.+)$", subj)
        if not m:
            if MERGE_TITLE.match(subj):
                continue
            if FEATURE_WORDS.match(subj):
                kind, scope, text = "feat", None, subj
            elif FIX_WORDS.match(subj):
                kind, scope, text = "fix", None, subj
            else:
                continue
        else:
            kind, scope, _, text = m.groups()
        name = {"feat": "Added", "fix": "Fixed", "perf": "Changed"}.get(kind)
        if not name:
            continue
        text = text[0].upper() + text[1:]
        if scope in SCOPES:
            text = (
                f"{SCOPES[scope]}: {text[0].lower() + text[1:]}"
                if not text.startswith(SCOPES[scope])
                else text
            )
        if text not in seen:
            seen.add(text)
            sec.setdefault(name, []).append(text.rstrip("."))
    return sec


def gh(*args):
    return json.loads(
        subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout
    )


def fetch_releases(repo, limit):
    """Newest-first [{v, date, subjects}] keyed by real release tags (versions may skip)."""
    rels = [
        r
        for r in gh(f"repos/{repo}/releases?per_page={limit + 1}")
        if re.fullmatch(r"v\d+\.\d+\.\d+", r["tag_name"])
    ]
    out = []
    for i, r in enumerate(rels[:limit]):
        subjects = []
        if i + 1 < len(rels):
            cmp_ = gh(f"repos/{repo}/compare/{rels[i + 1]['tag_name']}...{r['tag_name']}")
            subjects = [c["commit"]["message"].splitlines()[0] for c in cmp_["commits"]]
        out.append({"v": r["tag_name"][1:], "date": r["published_at"][:10], "subjects": subjects})
    return out


def merge(curated, released, version):
    """Curated entries win; every other release is generated from its commits."""
    by_v = {r["v"]: r for r in curated}
    entries = []
    for rel in released:
        if rel["v"] in by_v:
            entries.append(by_v.pop(rel["v"]))
        else:
            entries.append(
                {
                    "v": rel["v"],
                    "date": rel["date"],
                    "sec": classify(rel["subjects"]),
                    "generated": True,
                }
            )
    entries += by_v.values()  # curated-only (e.g. not fetched): still shown
    return [e for e in entries if vkey(e["v"]) <= vkey(version)]


def render_release_body(r):
    body = []
    if r.get("text"):
        body.append(f"<p>{inline(r['text'])}</p>")
    if r.get("generated") and not r["sec"]:
        body.append(f"<p>{UNDER_THE_HOOD}</p>")
    for name in ("Added", "Changed", "Fixed"):
        items = r["sec"].get(name)
        if items:
            body.append(
                f"<p><strong>{name}</strong></p><ul>"
                + "".join(f"<li>{inline(i)}</li>" for i in items)
                + "</ul>"
            )
    return "\n".join(body)


def render(rels, version, limit):
    shown = sorted(
        (r for r in rels if vkey(r["v"]) <= vkey(version)), key=lambda r: vkey(r["v"]), reverse=True
    )[:limit]
    if not shown:
        return "<p>No release notes yet.</p>"
    latest = shown[0]
    date_html = (
        f' <span class="note">({html.escape(latest["date"])})</span>' if latest["date"] else ""
    )
    out = [
        '<div class="release-latest">',
        f"<h3>{latest['v']}{date_html}</h3>",
        render_release_body(latest),
        "</div>",
    ]
    if len(shown) > 1:
        out.extend(
            [
                '<div class="accordion" id="whats-new-accordion">',
                '<div class="accordion-header">',
                "<h3>Earlier releases</h3>",
                '<button type="button" class="toggle-all" commandfor="whats-new-accordion" command="--toggle-all" aria-expanded="false">',
                '<span class="expand">Expand all</span>',
                '<span class="collapse">Collapse all</span>',
                "</button>",
                "</div>",
            ]
        )
        for r in shown[1:]:
            meta = (
                f'<span class="summary-meta">{html.escape(r["date"])}</span>' if r["date"] else ""
            )
            out.extend(
                [
                    "<details>",
                    f'<summary><span class="summary-title">{r["v"]}</span>{meta}</summary>',
                    f'<div class="details-body">{render_release_body(r)}</div>',
                    "</details>",
                ]
            )
        out.append("</div>")
    return "\n".join(line for line in out if line)


def utc_date(timestamp):
    value = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return value.astimezone(UTC).date().isoformat()


def site_metadata(page, release_published_at, updated_at, previous=None):
    """Keep the last update date on redeploys of identical rendered content."""
    release_date = utc_date(release_published_at)
    digest = hashlib.sha256(
        page.replace("{{RELEASE_DATE}}", release_date).encode("utf-8")
    ).hexdigest()
    candidate_date = utc_date(updated_at)
    if previous is not None:
        if not isinstance(previous, dict) or not re.fullmatch(
            r"[a-f0-9]{64}", previous.get("content_sha256", "")
        ):
            raise ValueError("invalid previous site metadata")
        previous_date = previous.get("site_updated")
        if (
            not isinstance(previous_date, str)
            or datetime.strptime(previous_date, "%Y-%m-%d").date().isoformat() != previous_date
        ):
            raise ValueError("invalid previous site update date")
        if previous["content_sha256"] == digest:
            candidate_date = previous_date
    return {"content_sha256": digest, "site_updated": candidate_date}, release_date


KNOWN_START = "<!-- known-issues:start -->"
KNOWN_END = "<!-- known-issues:end -->"


def known_issues_html(readme):
    """The known-issues bullets of a README (between the markers) as an HTML list."""
    start, end = readme.find(KNOWN_START), readme.find(KNOWN_END)
    if start < 0 or end < start:
        raise ValueError("README has no known-issues block")
    items = []
    for line in readme[start + len(KNOWN_START) : end].strip().splitlines():
        if line.startswith("- "):
            items.append(line[2:].strip())
        elif line.strip() and items:
            items[-1] += " " + line.strip()  # wrapped continuation line
    if not items:
        return "<p>No known issues.</p>"
    return "<ul>" + "".join(f"<li>{inline(i)}</li>" for i in items) + "</ul>"


def main():
    args = sys.argv[1:]

    def option(name):
        if name not in args:
            return None
        i = args.index(name)
        value = args[i + 1]
        del args[i : i + 2]
        return value

    repo = option("--repo")
    published_at = option("--release-published-at")
    updated_at = option("--updated-at")
    previous_path = option("--previous-metadata")
    known_path = option("--known-issues")
    version, site, notes = args[0], Path(args[1]), Path(args[2])
    limit = int(args[3]) if len(args) > 3 else 5
    page = site / "index.html"
    s = page.read_text(encoding="utf-8")
    rels = parse(notes.read_text(encoding="utf-8"))
    if repo:
        rels = merge(rels, fetch_releases(repo, limit), version)
    s = s.replace("{{WHATS_NEW}}", render(rels, version, limit))
    if known_path:
        s = s.replace(
            "{{KNOWN_ISSUES}}", known_issues_html(Path(known_path).read_text(encoding="utf-8"))
        )
    s = s.replace("{{VERSION}}", version)
    if bool(published_at) != bool(updated_at):
        raise ValueError("release publication and update timestamps must be supplied together")
    if published_at:
        previous = (
            json.loads(Path(previous_path).read_text(encoding="utf-8")) if previous_path else None
        )
        metadata, release_date = site_metadata(s, published_at, updated_at, previous)
        s = s.replace("{{RELEASE_DATE}}", release_date).replace(
            "{{SITE_UPDATED}}", metadata["site_updated"]
        )
        (site / "site-metadata.json").write_text(json.dumps(metadata) + "\n", encoding="utf-8")
    else:
        s = s.replace("{{RELEASE_DATE}}", "unavailable").replace("{{SITE_UPDATED}}", "unavailable")
    left = re.findall(r"\{\{[A-Z_]+\}\}", s)
    if left:
        sys.exit(f"unfilled placeholders: {sorted(set(left))}")
    page.write_text(s, encoding="utf-8")


if __name__ == "__main__":
    main()
