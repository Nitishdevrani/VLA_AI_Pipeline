#!/bin/bash
# All unit tests, one process per file, in parallel. Needs python/3.11.7 and the YOLO venv (cv2) for src/mapping.
cd "$(dirname "$0")/../src" || exit 1
PYV=${PYV:-$HEAVY/envs/yolo/bin/python}; [ -x "$PYV" ] || PYV=python3
D=$(mktemp -d); trap 'rm -rf "$D"' EXIT
for f in vinepilot/tests/test_*.py mapping/tests/test_*.py; do
  m=${f%.py}; m=${m//\//.}; ( "$PYV" -m unittest "$m" >"$D/$m" 2>&1 || touch "$D/$m.bad" ) &
done; wait
grep -h '^Ran' "$D"/*.test_* | awk '{n+=$2} END {print n " tests"}'
if ls "$D"/*.bad >/dev/null 2>&1; then for b in "$D"/*.bad; do echo "== ${b%.bad}"; tail -n 40 "${b%.bad}"; done; echo FAILED; exit 1; fi
echo OK
