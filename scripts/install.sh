#!/bin/sh
# Install, upgrade or uninstall codepicture on macOS and Linux.
#   sh install.sh               install the latest release
#   sh install.sh --upgrade     move to the latest release
#   sh install.sh --uninstall   remove it
# Thin wrapper: finds Python 3.11+ and runs install.py (next to this file) with the same
# arguments. Run `sh install.sh --help` for every option.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ ! -f "$here/install.py" ]; then
  echo "install.sh: install.py not found next to this script ($here)" >&2
  exit 2
fi
for py in python3 python3.14 python3.13 python3.12 python3.11 python; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    exec "$py" -I "$here/install.py" "$@"
  fi
done
echo "install.sh: Python 3.11 or newer not found. Install it from https://www.python.org/downloads/" >&2
exit 2
