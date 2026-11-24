#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$ROOT"
if [[ ! -x .venv/bin/python ]]; then
  if [[ -z "${PYTHON:-}" ]]; then
    PYTHON="$(command -v python3.13 || command -v python3)"
  fi
  "$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else "需要 Python 3.13")'
  "$PYTHON" -m venv .venv
fi
.venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else "项目虚拟环境需要 Python 3.13")'
if [[ -d vendor/wheels ]]; then
  .venv/bin/python -m pip install --disable-pip-version-check --no-index --find-links vendor/wheels -r requirements-lock.txt
else
  .venv/bin/python -m pip install --disable-pip-version-check -r requirements-lock.txt
fi
.venv/bin/python -m pip check
printf '%s\n' '环境安装完成。运行 bash scripts/start.sh，访问 http://127.0.0.1:4173'
