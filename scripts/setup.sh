#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$ROOT"
PYTHON="${PYTHON:-python3}"
"$PYTHON" -c 'import sys; assert sys.version_info[:2] == (3,13), "Use Python 3.13 (Debian 13 default)"'
if [[ ! -x .venv/bin/python ]]; then
  "$PYTHON" -m venv .venv
fi
if [[ -d vendor/wheels ]]; then
  .venv/bin/python -m pip install --disable-pip-version-check --no-index --find-links vendor/wheels -r requirements-lock.txt
else
  .venv/bin/python -m pip install --disable-pip-version-check -r requirements-lock.txt
fi
.venv/bin/python -m pip check
printf '%s\n' '环境安装完成。运行 bash scripts/start.sh，访问 http://127.0.0.1:4173'
