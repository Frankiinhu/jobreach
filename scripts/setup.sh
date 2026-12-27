#!/usr/bin/env bash
set -euo pipefail
export PYTHONUTF8=1

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if command -v python3 >/dev/null 2>&1; then
  PY="python3"
elif command -v python >/dev/null 2>&1; then
  PY="python"
else
  echo "[ERRO] Python 3.11+ não encontrado." >&2
  echo "  Debian/Ubuntu: sudo apt install python3 python3-venv python3-pip" >&2
  echo "  macOS:         brew install python@3.13" >&2
  exit 1
fi

exec "$PY" scripts/setup.py "$@"
