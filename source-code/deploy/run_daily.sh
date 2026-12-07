#!/usr/bin/env bash
# Cron-friendly wrapper: picks up inbox/products.xlsx + the newest inbox/farmer.* file,
# runs the sync, and tells someone when a human is needed.
#
#   crontab -e
#   30 18 * * *  /opt/product-sync/deploy/run_daily.sh >> /opt/product-sync/logs/cron.log 2>&1
#
# Optional: export ALERT_WEBHOOK_URL (Slack/n8n/any URL that accepts a JSON POST) in /etc/product-sync.env
set -uo pipefail

HOME_DIR="${PSYNC_HOME:-$(cd "$(dirname "$0")/.." && pwd)}"
[ -f /etc/product-sync.env ] && . /etc/product-sync.env
INBOX="$HOME_DIR/inbox"; DONE="$HOME_DIR/processed"; mkdir -p "$INBOX" "$DONE"

PRODUCT="$INBOX/products.xlsx"
FARMER="$(ls -t "$INBOX"/farmer*.xlsx "$INBOX"/farmer*.csv 2>/dev/null | head -n 1 || true)"

notify() {
  echo "$(date -Is) $1"
  if [ -n "${ALERT_WEBHOOK_URL:-}" ]; then
    curl -fsS -m 10 -X POST -H 'Content-Type: application/json' \
         -d "{\"text\": \"product-sync: $1\"}" "$ALERT_WEBHOOK_URL" >/dev/null || true
  fi
}

if [ ! -f "$PRODUCT" ] || [ -z "$FARMER" ]; then
  echo "$(date -Is) nothing to do (need $PRODUCT and a farmer* file in $INBOX)"; exit 0
fi

python3 -m product_sync --product "$PRODUCT" --farmer "$FARMER" --config "$HOME_DIR/config.json"
code=$?

case $code in
  0) notify "applied $(basename "$FARMER") cleanly"; mv "$FARMER" "$DONE/$(date +%Y%m%d-%H%M%S)_$(basename "$FARMER")" ;;
  2) notify "applied $(basename "$FARMER"), but some lines need review - see output/reconciliation_report_*.xlsx"
     mv "$FARMER" "$DONE/$(date +%Y%m%d-%H%M%S)_$(basename "$FARMER")" ;;
  3) notify "BLOCKED: $(basename "$FARMER") was already applied to this product file" ;;
  *) notify "FAILED (exit $code) on $(basename "$FARMER"); see logs/product_sync.log" ;;
esac
exit $code
