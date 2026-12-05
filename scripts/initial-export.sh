#!/usr/bin/env bash
# First full export, with the live-database probe running alongside it.
set -euo pipefail
cd /root/lake
PY=.venv/bin/python
$PY -m lake.export init > results/init.out 2>&1 &
EXP=$!
$PY -m lake.probe --label init --while-pid $EXP
wait $EXP
cat results/init.out
$PY -m lake.sizes --label after-init
