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
| `security` | bandit, pip-audit, Semgrep (local rules only) | Advisory |
| `release-dry-run` | Builds wheel + sdist, checks metadata, smoke-installs the wheel, uploads them as an artifact (PRs only) | Yes |
| `validate` | The single required check. Fails if any job above failed; on `main` also if one was skipped. | Yes |
| `release` | Publishes a GitHub Release (main only, after `validate`) | n/a |
| `pages` | Publishes the project site (`docs/index.html`, `docs/logo.svg`) to GitHub Pages (main only, after `validate` and `release`) | n/a |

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

`__version__` in `src/codepicture/__init__.py` is the only version source (hatchling reads it).

| `__version__` on main | Result |
|---|---|
| `X.Y.Z.devN` | No release (development) |
| `X.Y.Z`, no `vX.Y.Z` tag yet | Tag `vX.Y.Z` on the merge commit, GitHub Release with the wheel, sdist, `install.py`/`install.sh`/`install.ps1` and `SHA256SUMS`, build-provenance attestation |
| `X.Y.Z`, already tagged | Nothing to release |

A release PR bumps `__version__` and adds a `## X.Y.Z` section to `CHANGELOG.md` (the plan
job fails without it). Add `[skip release]` to a merge commit message to hold a release.
There is no PyPI publishing: v0 is for Luna.AI Lab internal repos.

## Security guards

- `.github/scripts/check_workflows.py`: every external action pinned to a full commit SHA,
  no `pull_request_target`, a top-level `permissions:` block, `persist-credentials: false`
  on every checkout.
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
   `gh api -X POST repos/lunaai-lab/code-picture/rulesets --input .github/rulesets/main.json`
   (or Settings > Rules > Rulesets > Import).
2. Settings > Actions > General > Workflow permissions: read-only default is fine; the
   `release` job asks for `contents: write` itself.
3. Settings > Pages > Build and deployment > Source: **GitHub Actions**. The `pages` job
   then publishes the site on the next push to `main` (or a manual run of CI on `main`).

## Project site

`docs/index.html` is a single self-contained page (inline CSS and JS, no CDN), styled after
Prompt-suite's site. Open it straight from disk to preview. The `pages` job publishes only
`index.html` and `logo.svg`; ADRs and other docs stay in the repo and the page links to them
on GitHub. Keep it honest: features are labelled with the release that brings them until
that release ships.
