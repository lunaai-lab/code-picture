# CI/CD

Modelled on Prompt-suite's pipeline and trimmed to one package. Everything runs in
`.github/workflows/ci.yml`; `release.yml` is called from it.

```
pull request:  test (matrix) | installer (matrix) | lint | security | release-dry-run  ->  validate
push to main:  test (matrix) | installer (matrix) | lint | security                    ->  validate  ->  release  ->  pages
```

## Jobs

| Job | What it checks | Blocking |
|---|---|---|
| `test` | `pytest` with line + branch coverage (`fail_under` in `pyproject.toml`). Ubuntu, macOS, Windows on Python 3.11 and 3.14; Ubuntu also on 3.12 and 3.13. | Yes |
| `installer` | `tests/e2e_install.py` on Ubuntu, macOS, Windows (Python 3.11, 3.14): builds the wheel, installs it through `install.sh` / `install.ps1`, runs the launcher, upgrades, uninstalls (incl. the Windows PATH entry), then installs and removes the latest GitHub Release | Yes |
| `lint` | `ruff check`, `ruff format --check`, `mypy` (strict, `src` and `tests`) | Yes |
| `security` | Workflow guard, red-flag scan, guard tests (see below) | Yes |
| `security` | bandit, pip-audit (every lock file), Semgrep (local rules only) | Advisory |
| `release-dry-run` | Works out the next version, builds wheel + sdist, checks metadata, smoke-installs the wheel and the installer, uploads them as an artifact (PRs only) | Yes |
| `validate` | The single required check. Fails if any job above failed; on `main` also if one was skipped. | Yes |
| `release` | Builds with a read-only token, then tags and publishes a GitHub Release on every validated merge (main only, after `validate`) | n/a |
| `pages` | Renders and publishes the project site with the latest release (main only, after `validate` and `release`; see below) | n/a |

Run the same checks locally:

```bash
pip install --require-hashes -r .github/security/requirements-ci.txt -r .github/security/requirements-test.txt
ruff check . && ruff format --check . && mypy && pytest --cov
python3 -I .github/scripts/check_workflows.py .github/workflows
python3 -I .github/scripts/redflag_scan.py .
python3 -I .github/scripts/check_site.py docs
python3 -I -m unittest discover -s .github/scripts -p 'test_*.py'
```

## Releases

Mirrors Prompt-suite: **every merge to `main` that passes `validate` is released.** Nobody
bumps a version by hand.

1. The `plan` job finds the last `vX.Y.Z` tag and reads one line per commit since then (a
   merge commit contributes its PR title, plus any `BREAKING CHANGE:` footer).
2. `.github/scripts/next-bump.sh` types each line; the highest wins:

   | Commit or PR title | Bump |
   |---|---|
   | `feat!:`, `type(scope)!:`, or a `BREAKING CHANGE:` footer | major |
   | `feat:`, or no prefix and starts with Add, Implement, Introduce, Support, Enable, Create, New, Allow, Expose, Show, Let, Provide | minor |
   | any other `type:` (`fix:`, `docs:`, `ci:`, ...) or other wording | patch |

   Breaking changes are never guessed from wording. While the version is `0.x`, a major
   bump still goes to `1.0.0`, so use `!` only when you mean it.
3. On `main` the job creates the tag `vX.Y.Z` on the validated commit right away. If GitHub
   has reserved that name (a deleted immutable release), it takes the next patch.
4. The `build` job (read-only token) stamps the version into `src/codepicture/__init__.py` **in the build
   tree only**, builds the wheel and sdist, and packs them with the install scripts, a
   README (install, use, upgrade, uninstall, known issues) and an inner `SHA256SUMS` into
   `codepicture-X.Y.Z.zip` and `.tar.gz` (`.github/scripts/make_bundle.py`, reproducible).
   It installs from each unpacked archive as a smoke test. The `publish` job, which alone has
   the write permissions and runs no build tools, checks the files again and publishes the GitHub Release
   with exactly three assets: the `.zip`, the `.tar.gz` and `SHA256SUMS`, plus a
   build-provenance attestation. If publishing fails, the unused tag is deleted so a re-run
   can retry. A tag rule that forbids deletion stops that: an admin then deletes the tag.

On pull requests, `release-dry-run` runs the same plan and build without tagging and keeps
the assets as a workflow artifact, so the PR shows which version its merge would release.

| You want | Do this |
|---|---|
| A specific version (say `1.0.0`) | Set `__version__` above the last tag in the PR; it is released as is |
| No release for a merge | Put `[skip release]` in the merge commit message; the next release includes it |
| Curated release notes | Add a `## X.Y.Z` section to `CHANGELOG.md` for the version the dry run shows |

`__version__` on `main` can lag the latest tag; the tag is the source of truth. Release
notes are the matching `CHANGELOG.md` section (if any), install instructions, and the
commit list since the previous tag. There is no PyPI publishing: v0 is for Luna.AI Lab
internal repos.

## Security guards

- `.github/scripts/check_workflows.py`: every external action pinned to a full commit SHA,
  no `pull_request_target` in any form, a top-level `permissions:` block, never `write-all`,
  and `persist-credentials: false` on every checkout.
- Semgrep's lock file replaces two of Semgrep's own pins with patched versions
  (`.github/security/semgrep-overrides.txt`), so it is installed with `--no-deps`.
- `.github/scripts/redflag_scan.py`: `eval`/`exec`, `pickle`/`marshal`, `os.system`,
  `shell=True`, string `subprocess` calls, `ctypes`, base64 blobs, URLs to hosts not on
  `HOST_ALLOWLIST`, literal credential paths. Scope: `src/` and `scripts/`, tests excluded.
  Each exception is an `ALLOWLIST` entry with a reason.
- `.github/scripts/check_site.py`: the project site's in-page links all resolve, it loads
  no remote scripts, styles or images, and has no unfilled `{{...}}` placeholders.
- CI tools are hash-locked in `.github/security/requirements-*.txt` and installed with
  `pip install --require-hashes`. Recompile with the command at the top of each `.in` file.
  Release builds use `--no-isolation` so the build backend is hash-locked too.
- Dependabot opens weekly PRs for action pins and the CI requirements.

## One-time repository setup (admin)

1. Apply the branch ruleset so `validate` is required on `main`:
   `gh api -X POST repos/lunacloud-ai-dev/code-picture/rulesets --input .github/rulesets/main.json`
   (or Settings > Rules > Rulesets > Import).
2. Settings > Actions > General > Workflow permissions: read-only default is fine; the
   `release` job asks for `contents: write` itself.
3. Settings > Pages > Build and deployment > Source: **GitHub Actions**. The `pages` job
   then publishes the site on the next push to `main` (or a manual run of CI on `main`).

## Project site

`docs/index.html` is a single self-contained page (inline CSS and JS, no CDN), styled after
Prompt-suite's site. Open it straight from disk to preview (placeholders show as `{{...}}`).

### Kept current after every release, without commits

Mirrors Prompt-suite: nothing commits back to `main` after a release, so there is no
release loop and the `validate` ruleset needs no bypass. Instead:

- **Site:** the `pages` job runs after `release` on every push to `main`. It downloads the
  latest release's `.zip`, `.tar.gz` and `SHA256SUMS` into `downloads/` (checked against
  `SHA256SUMS`), writes `downloads/latest.json` and `badges/release.json`, and runs
  `.github/scripts/render-site.py`, which fills `{{VERSION}}`, `{{RELEASE_DATE}}`,
  `{{SITE_UPDATED}}`, `{{WHATS_NEW}}` and `{{KNOWN_ISSUES}}`. `check_site.py --rendered` then
  fails the deploy if anything is left unfilled. The release must have the archives, so a
  `[skip release]` merge right after a pre-archive release (v0.2.1 or older) cannot deploy.
- **Known issues:** one list, in the repository README between the `known-issues` markers.
  The release copies it into the archive's `README.md`; the site shows the list from that
  archive as a collapsed "Known issues and limitations" subchapter under What's new.
- **What's new:** the newest five releases. A curated section in `docs/whats-new.md` wins;
  otherwise the entry is written from the release's commit titles (`feat:`/`fix:`, or
  titles starting with "Add ..." / "Fix ..."), or "Under-the-hood improvements".
- **README:** no version numbers in it. The release badge reads `badges/release.json` from
  the site, and links point to `releases/latest`.
- **Roadmap and feature tags:** only features not yet in a published release get a
  "Planned" tag; released features carry no tag. Remove the tag by hand in the PR that
  ships the feature, like the rest of the page.

`check_site.py` (security job) allows only those five placeholders in `docs/`. The `pages`
job publishes `index.html`, `logo.svg`, `downloads/`, `badges/` and `site-metadata.json`;
ADRs and other docs stay in the repo and the page links to them on GitHub.
