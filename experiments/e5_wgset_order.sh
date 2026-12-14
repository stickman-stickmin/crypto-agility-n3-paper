#!/usr/bin/env bash
# =============================================================================
# E5: is there a write-serialisation guarantee for `wg set ... preshared-key`?
#
# WHY THIS EXPERIMENT EXISTS
#   The paper says (Section III-C) that three paths can leave the interface
#   holding a value other than the one the daemon most recently derived:
#   (i) a non-zero exit from `wg`, which is logged and never retried;
#   (ii) two writes that overlap, which are two unsynchronised netlink updates
#        because app_server.rs spawns `wg` and waits in a detached thread;
#   (iii) a success record that is emitted after the child exits, so the log
#        order need not match the write order.
#   (i) and (iii) are readable from the source. (ii) is not: whether the later
#   request wins is a property of the kernel and the scheduler, and this script
#   measures it.
#
# WHAT IS MEASURED
#   N trials. In each trial two `wg set ... preshared-key` calls are issued
#   back to back into ONE namespace, the first with value A and the second with
#   value B, exactly the way Rosenpass issues them (the key is piped to
#   /dev/stdin). The installed value is then read back. If the final value is A
#   the older write won, which is the residual-state path (ii).
#
#   Two variants:
#     plain      -- the two calls are issued as fast as the shell can fork
#     delayed    -- the first call is preceded by `sleep 0.05` inside its own
#                   shell, which is the cheapest way to simulate a scheduling
#                   delay without patching the kernel
#
# STATUS: NOT RUN. It needs Linux with kernel WireGuard and root; the revision
#   that added it was written on a Windows host. Do not quote a verdict from
#   this file until a log is committed next to it.
#
# REQUIREMENTS: Linux, root, wg, ip, base64. No Rosenpass, no second host.
#
# USAGE:  sudo ./e5_wgset_order.sh [trials] [outdir]
# =============================================================================
set -euo pipefail

N="${1:-200}"
OUTDIR="${2:-./e5-out}"
NS="wg-e5"
VETH="veth-e5"
WORK="$(mktemp -d)"
LOG="$OUTDIR/e5_$(date +%Y%m%dT%H%M%S).log"

mkdir -p "$OUTDIR"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }

cleanup() {
  set +e
  ip netns del "$NS" 2>/dev/null
  rm -rf "$WORK"
}
trap cleanup EXIT

say "== E5: wg set ordering =="
say "host: $(uname -srm)"
say "wg: $(wg --version 2>/dev/null || echo 'not found')"
command -v wg >/dev/null || { say "FAIL: wg not installed"; exit 2; }
[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }

# --- one peer is enough: we only need an interface with a peer entry ---------
umask 077
wg genkey > "$WORK/priv"
wg pubkey < "$WORK/priv" > "$WORK/pub"
PEER="$(cat "$WORK/pub")"
KEY_A="$(head -c 32 /dev/urandom | base64)"
KEY_B="$(head -c 32 /dev/urandom | base64)"

ip netns add "$NS"
ip -n "$NS" link set lo up
ip -n "$NS" link add wg0 type wireguard
ip -n "$NS" wg set wg0 private-key "$WORK/priv"
ip -n "$NS" wg set wg0 peer "$PEER" preshared-key <(printf '%s' "$KEY_A")
ip -n "$NS" link set wg0 up

read_back() {
  ip netns exec "$NS" wg show wg0 preshared-keys | awk '{print $2}'
}

# --- helper: one write, issued the way Rosenpass issues it ------------------
# Rosenpass pipes the base64 key to the child's stdin (`preshared-key
# /dev/stdin`), so the child has to read before it can apply anything.
write_key() {  # $1 = key, $2 = optional delay in seconds
  local key="$1" delay="${2:-0}"
  ( [ "$delay" != "0" ] && sleep "$delay"
    printf '%s' "$key" | ip netns exec "$NS" wg set wg0 peer "$PEER" \
        preshared-key /dev/stdin ) &
}

say "-- baseline: a single write lands --"
write_key "$KEY_A"; wait
[ "$(read_back)" = "$KEY_A" ] && say "   ok: A installed" \
  || { say "FAIL: baseline write did not land"; exit 3; }

# --- variant 1: plain, back to back ----------------------------------------
say ""
say "-- variant 1: %d trials, two writes back to back --" "$N"
over_plain=0
for i in $(seq 1 "$N"); do
  write_key "$KEY_A"
  write_key "$KEY_B"
  wait
  got="$(read_back)"
  if [ "$got" != "$KEY_B" ]; then
    over_plain=$((over_plain + 1))
    say "   trial $i: final value is $( [ "$got" = "$KEY_A" ] && echo A || echo other )"
  fi
done
say "   overruns (older write won): %d/%d" "$over_plain" "$N"

# --- variant 2: first write delayed by 50 ms -------------------------------
# This is not a scheduler perturbation of the kernel; it is a delay of the
# *child* that carries the first value, which is the shape a slow fork/exec
# would have. It is the cheapest reproducible way to widen the overlap.
say ""
say "-- variant 2: %d trials, first write delayed 50 ms --" "$N"
over_delayed=0
for i in $(seq 1 "$N"); do
  write_key "$KEY_A" 0.05
  write_key "$KEY_B"
  wait
  got="$(read_back)"
  if [ "$got" != "$KEY_B" ]; then
    over_delayed=$((over_delayed + 1))
    say "   trial $i: final value is $( [ "$got" = "$KEY_A" ] && echo A || echo other )"
  fi
done
say "   overruns (older write won): %d/%d" "$over_delayed" "$N"

# --- verdict ---------------------------------------------------------------
say ""
if [ "$over_plain" -eq 0 ] && [ "$over_delayed" -eq 0 ]; then
  say "VERDICT: no reordering observed in $((2 * N)) trials. This does not"
  say "  prove serialisation -- it bounds the frequency of an overrun below"
  say "  roughly 1/$((2 * N)) on this kernel. The paper's sentence stays as it"
  say "  is: no serialisation exists in the code to be relied on."
else
  say "VERDICT: reordering observed ($over_plain plain, $over_delayed delayed)."
  say "  Path (ii) of Section III-C is real on this kernel: an older write can"
  say "  win, and the paper must say so with these numbers attached."
fi
say "log: $LOG"
