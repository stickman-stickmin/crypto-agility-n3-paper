#!/usr/bin/env bash
# Launch N E7 long-run instances SERIALLY on the lab VM (one at a time).
# The VM is shared and timing experiments must be exclusive (TESTING.md 1);
# the four instances are run back-to-back, never concurrently.  Each run
# records /proc/loadavg and steal ticks in its own load.csv.
# usage: sudo bash e7_long_launch.sh [N] [tag] [mode] [START]
#   starts at instance index START (default 0); each seed is 20261215+index
set -uo pipefail
N="${1:-4}"
TAG="${2:-long}"
MODE="${3:-burst}"
START="${4:-0}"
LOSS="${E7_LOSS:-0.30}"
BETA="${E7_BETA:-80}"
RUN="${E7_RUN_SECONDS:-4800}"
DELAY="${E7_DELAY:-0.5}"
PY="${E7_RELAY_PY:-/tmp/e7_loss_relay.py}"
# Each finished instance is copied to a persistent directory (/root, not /tmp,
# which Ubuntu clears on boot) so a host restart cannot lose a completed run.
PERSIST="${E7_PERSIST:-/root/e7-out}"
mkdir -p "$PERSIST"
chmod 755 "$PERSIST" 2>/dev/null || true
for i in $(seq "$START" $((N-1))); do
  out="/tmp/e7-${TAG}-${i}"
  rm -rf "$out" "/tmp/e7-${TAG}-${i}.out" "$PERSIST/e7-${TAG}-${i}"
  seed=$((20261215 + i))
  python3 -u "$PY" --mode "$MODE" --loss "$LOSS" --beta "$BETA" \
      --delay "$DELAY" --run-seconds "$RUN" --instance "$i" --seed "$seed" \
      --out "$out" > "/tmp/e7-${TAG}-${i}.out" 2>&1
  rc=$?
  if [ -d "$out" ]; then
    cp -r "$out" "$PERSIST/e7-${TAG}-${i}" 2>/dev/null || true
    cp "/tmp/e7-${TAG}-${i}.out" "$PERSIST/e7-${TAG}-${i}.out" 2>/dev/null || true
    chmod -R a+rX "$PERSIST/e7-${TAG}-${i}" 2>/dev/null || true
  fi
  echo "instance $i done rc=$rc $(date -u +%Y-%m-%dT%H:%M:%SZ)"
done
