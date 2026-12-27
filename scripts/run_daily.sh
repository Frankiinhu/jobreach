#!/usr/bin/env bash
set -euo pipefail
export PYTHONUTF8=1

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -x ".venv/bin/python" ]]; then
  echo "[ERRO] Ambiente virtual não encontrado. Execute ./scripts/setup.sh primeiro." >&2
  exit 1
fi

mkdir -p data
.venv/bin/python cli.py daily >> data/daily.log 2>&1
