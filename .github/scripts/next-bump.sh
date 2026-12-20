#!/usr/bin/env bash
# Reads the release-relevant lines of commits (one per line) on stdin and prints
# the semver bump they call for: major, minor, patch, or none (no lines).
#
# Each line is classified on its own and the highest level wins:
#   - Conventional Commits first: `feat!:` / `type(scope)!:` -> major, `feat:` -> minor,
#     any other `type:` -> patch.
#   - A line with no Conventional Commits prefix is classified by its wording:
#     starts with add/implement/introduce/support/enable/create/new/allow/
#     expose/show/let/provide -> minor (a feature); anything else -> patch
#     (fix, bug, docs, test, chore, refactor, ...).
# Breaking changes are never guessed from wording: only `!` or a
# `BREAKING CHANGE:` footer produce major.
set -euo pipefail
rank=0
while IFS= read -r line; do
  [ -n "${line//[[:space:]]/}" ] || continue
  lower=$(printf '%s' "$line" | tr '[:upper:]' '[:lower:]')
  if [[ $line =~ ^[a-zA-Z]+(\([^\)]*\))?!:\  ]] || [[ $line =~ ^BREAKING[\ -]CHANGE: ]]; then r=3
  elif [[ $lower =~ ^feat(\([^\)]*\))?:\  ]]; then r=2
  elif [[ $line =~ ^[a-zA-Z]+(\([^\)]*\))?:\  ]]; then r=1
  elif [[ $lower =~ ^(add|adds|added|implement|implements|introduce|introduces|support|supports|enable|enables|create|creates|new|allow|allows|expose|exposes|show|shows|let|lets|provide|provides)([[:space:]:]|$) ]]; then r=2
  else r=1
  fi
  [ "$r" -le "$rank" ] || rank=$r
done
case $rank in 3) echo major ;; 2) echo minor ;; 1) echo patch ;; *) echo none ;; esac
