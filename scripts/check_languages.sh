#!/usr/bin/env bash
# Check every submission language inside the judger and write a text report.
#
# Usage, from the repository root on the server:
#   bash scripts/check_languages.sh
#   bash scripts/check_languages.sh /tmp/language-check.txt
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUTPUT="${1:-$ROOT_DIR/language-check.txt}"
SCRIPT="$ROOT_DIR/scripts/check_languages.py"

if [ -f /judger/runners.py ]; then
  export JUDGER_PATH="${JUDGER_PATH:-/judger}"
  python3 "$SCRIPT" --output "$OUTPUT"
  exit $?
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "docker is not available and /judger/runners.py was not found." >&2
  echo "Run this on the contest server from the repository root." >&2
  exit 2
fi

cd "$ROOT_DIR"
echo "Running language check inside the judger image." >&2
set +e
docker compose exec -T \
  -e JUDGER_PATH=/judger \
  judger python - --output - < "$SCRIPT" > "$OUTPUT"
status=$?
set -e

if [ "$status" -eq 0 ] || [ -s "$OUTPUT" ]; then
  echo "Wrote $OUTPUT" >&2
  exit "$status"
fi

echo "No running judger accepted the check. Starting a one-off judger container." >&2
docker compose run --rm --no-deps --entrypoint python \
  -e JUDGER_PATH=/judger \
  -v "$ROOT_DIR/scripts:/check:ro" \
  judger /check/check_languages.py --output - > "$OUTPUT"
echo "Wrote $OUTPUT" >&2
