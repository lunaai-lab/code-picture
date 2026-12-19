# Changelog

Release notes for each version. The release workflow copies the section whose heading
matches the released version (`## X.Y.Z` or `## [X.Y.Z]`) into the GitHub Release.

## Unreleased

- CI/CD pipeline: lint, type check, tests with coverage, security guards, build, and
  GitHub Releases on version bumps.
- Spec: ADR 0005 plans Java (v0.4), C# (v0.5) and Rust (v0.6) support through tree-sitter
  extras; rendered SVG, PNG and PDF move to v0.7.
- Project site in `docs/`, published to GitHub Pages from `main` by the CI `pages` job.
