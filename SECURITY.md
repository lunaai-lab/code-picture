# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use
[private vulnerability reporting](https://github.com/lunacloud-ai-dev/code-picture/security/advisories/new)
instead: only the maintainers see it.

Helpful details: the version (`codepicture --version`), your operating system, the steps or a
small repository that shows the problem, and what an attacker gains.

## Supported versions

Only the [latest release](https://github.com/lunacloud-ai-dev/code-picture/releases/latest) gets
security fixes. `install.py --upgrade` moves to it.

## What counts

CodePicture reads code that its user may not trust, so these are security problems:

- analysed code, file names or settings that run code, read files outside the repository, or
  reach the network;
- a pull request that can hide or falsify its own changes in the picture or the comment;
- a way around the checks of the installer or the GitHub Action.

Known limits are in the README under
[Known issues and limitations](README.md#known-issues-and-limitations) and in
[ADR 0009](docs/adr/0009-untrusted-repository-text.md).
