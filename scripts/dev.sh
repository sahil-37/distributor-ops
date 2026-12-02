#!/usr/bin/env bash
# Run the whole platform locally: the excise API and the web app, together.
# Ctrl-C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ ! -x .venv/bin/excise || ! -d web/node_modules ]]; then
  echo "First run 'make install'." >&2
  exit 1
fi

./.venv/bin/excise serve --port "${EXCISE_PORT:-8000}" &
api=$!
trap 'kill $api 2>/dev/null || true' EXIT INT TERM

echo
echo "  Distributor Ops  →  http://localhost:${PORT:-3000}"
echo "  Excise demo      →  http://localhost:${PORT:-3000}/excise?sample=1"
echo
cd web && EXCISE_API_URL="http://127.0.0.1:${EXCISE_PORT:-8000}" npx next dev -p "${PORT:-3000}"
