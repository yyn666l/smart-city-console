#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$ROOT"
if [[ ! -x .venv/bin/python ]]; then
  printf '%s\n' '请先运行 bash scripts/setup.sh' >&2
  exit 1
fi
exec .venv/bin/python -m uvicorn backend.main:app \
  --host "${URBAN_HOST:-127.0.0.1}" --port "${URBAN_PORT:-4173}" \
  --proxy-headers --forwarded-allow-ips 127.0.0.1 --log-level warning
