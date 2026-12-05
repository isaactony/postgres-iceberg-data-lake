#!/usr/bin/env bash
# Everything after the incremental phase, in order.
set -euo pipefail
cd /root/lake
PY=.venv/bin/python
$PY -m lake.time_travel
$PY -m lake.rollback_demo
$PY -m lake.sizes --label before-compaction
$PY -m lake.compare --dataset live --label small-files
$PY -m lake.compact
$PY -m lake.sizes --label after-compaction
$PY -m lake.compare --dataset live --label compacted
$PY -m lake.expire --keep-hours 1
$PY -m lake.sizes --label after-expiry
echo "after-incremental done"
