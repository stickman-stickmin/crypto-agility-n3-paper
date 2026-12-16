#!/usr/bin/env bash
# Launch N parallel E7 long-run instances on the lab VM (inside the guest).
# usage: sudo bash e7_long_launch.sh [N] [tag] [mode]
set -uo pipefail
N="${1:-4}"
TAG="${2:-long}"
MODE="${3:-burst}"
LOSS="${E7_LOSS:-0.30}"
BETA="${E7_BETA:-80}"
RUN="${E7_RUN_SECONDS:-4800}"
DELAY="${E7_DELAY:-0.5}"
PY="${E7_RELAY_PY:-/tmp/e7_loss_relay.py}"
for i in $(seq 0 $((N-1))); do
  out="/tmp/e7-${TAG}-${i}"
  rm -rf "$out" "/tmp/e7-${TAG}-${i}.out"
  seed=$((20261215 + i))
  nohup python3 -u "$PY" --mode "$MODE" --loss "$LOSS" --beta "$BETA" \
      --delay "$DELAY" --run-seconds "$RUN" --instance "$i" --seed "$seed" \
      --out "$out" > "/tmp/e7-${TAG}-${i}.out" 2>&1 &
done
sleep 2
pgrep -af "e7_loss_relay.py --mode ${MODE}" | wc -l
