#!/usr/bin/env bash
set -euo pipefail
# Instala ou remove agendamento diário (08:30) via cron no Linux/macOS.
# No macOS, se preferir launchd, crie um plist em ~/Library/LaunchAgents apontando para scripts/run_daily.sh.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
JOB_SCRIPT="$ROOT_DIR/scripts/run_daily.sh"
MARKER="# jobreach-daily"
CRON_LINE="30 8 * * * \"$JOB_SCRIPT\" $MARKER"

if ! command -v crontab >/dev/null 2>&1; then
  echo "[ERRO] 'crontab' não encontrado neste sistema." >&2
  exit 1
fi

CURRENT="$(crontab -l 2>/dev/null || true)"

if [[ "${1:-}" == "--remove" ]]; then
  FILTERED="$(printf '%s\n' "$CURRENT" | grep -v "$MARKER" || true)"
  printf '%s\n' "$FILTERED" | crontab -
  echo "Agendamento diário removido do crontab."
  exit 0
fi

FILTERED="$(printf '%s\n' "$CURRENT" | grep -v "$MARKER" || true)"
{
  if [[ -n "$FILTERED" ]]; then
    printf '%s\n' "$FILTERED"
  fi
  printf '%s\n' "$CRON_LINE"
} | crontab -

echo "Agendamento diário configurado (08:30): $JOB_SCRIPT"
echo "Para remover: ./scripts/schedule_daily_unix.sh --remove"
