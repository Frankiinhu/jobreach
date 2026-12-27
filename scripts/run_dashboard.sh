#!/usr/bin/env bash
set -euo pipefail
export PYTHONUTF8=1

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -x ".venv/bin/python" ]]; then
  echo "[ERRO] Ambiente virtual não encontrado. Execute primeiro: ./scripts/setup.sh" >&2
  exit 1
fi

exec .venv/bin/python -m streamlit run app.py
