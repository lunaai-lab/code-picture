#!/usr/bin/env bash
# Tests for next-bump.sh. Run: .github/scripts/test-next-bump.sh
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
fail=0
check() { # expected, lines...
  want=$1; shift
  got=$(printf '%s\n' "$@" | "$here/next-bump.sh")
  [ "$got" = "$want" ] || { echo "FAIL: want $want got $got for: $*"; fail=1; }
}
check none ""
check patch "Fix crash when the database is locked"
check patch "docs: update the README"
check patch "Update badges"
check minor "Add username column to the dashboard"
check minor "feat: telemetry timeline"
check minor "Fix a bug" "Add export command"
check minor "fix: x" "Support Windows paths"
check major "feat!: drop Python 3.10"
check major "refactor(api)!: rename flag"
check major "BREAKING CHANGE: new schema" "Add thing"
check patch "Remove unused flag" "Rename internals"
check patch "Newline handling fix"
check minor "New dashboard tab"
[ "$fail" = 0 ] && echo "next-bump tests passed"
exit "$fail"
