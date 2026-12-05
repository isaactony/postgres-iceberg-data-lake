#!/usr/bin/env bash
# 65 incremental exports with two schema changes on the way.
#   batches 1-30   plain exports
#   then           ADD COLUMN payment_status, filled from payments from now on
#   batches 31-60  exports with the new column
#   then           RENAME total TO order_total
#   batches 61-65  exports after the rename
# EVERY is the pause between batches in seconds. START resumes from a given batch.
set -uo pipefail
cd /root/lake
PY=.venv/bin/python
EVERY=${EVERY:-120}
START=${START:-1}
for i in $(seq "$START" 65); do
  $PY -m lake.export incr
  if [ "$i" -eq 30 ]; then
    $PY -m lake.sizes --label after-30-batches
    $PY -m lake.schema_change add-payment-status
  fi
  if [ "$i" -eq 60 ]; then
    $PY -m lake.schema_change rename-total
  fi
  [ "$i" -lt 65 ] && sleep "$EVERY"
done
$PY -m lake.sizes --label after-65-batches
echo "incremental done"
