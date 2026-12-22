#!/bin/sh
# Double-click (right-click > Open the first time) to install Cura Caddy into UltiMaker Cura.
cd "$(dirname "$0")" || exit 1
PY=$(command -v python3 || command -v python)
if [ -z "$PY" ]; then
  MSG="Python 3 was not found. Install it and run this again."
  command -v zenity >/dev/null 2>&1 && zenity --error --text="$MSG" || echo "$MSG"
  printf 'Press Enter to close...'; read -r _; exit 1
fi
"$PY" install.py "$@"
rc=$?
if [ $rc -ne 0 ]; then printf 'Something went wrong (code %s). Press Enter to close...' "$rc"; read -r _; fi
exit $rc
