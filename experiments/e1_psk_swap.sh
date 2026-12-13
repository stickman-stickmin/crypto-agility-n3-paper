#!/usr/bin/env bash
# =============================================================================
# E1 of Table IX: does a PSK write invalidate the installed WireGuard keypair?
#
# WHAT THIS MEASURES
#   The paper's load-bearing assumption. Two WireGuard peers with a shared PSK
#   exchange traffic. At T0 we write a PSK to ONE side only, which the other
#   side does not share. Three outcomes are possible, and only one of them is
#   compatible with the paper:
#
#     a) data stops at T0                -> the PSK write expires the keypair,
#                                           every timing claim moves by <= 180 s
#                                           and Section III is wrong
#     b) data stops at T0 + (0,180] s, at
#        the keypair's rejection deadline -> what the paper predicts: the
#                                           installed keypair survives the write
#                                           and the NEXT handshake fails
#     c) data never stops, or survives
#        longer than 180 s                -> the peer never rekeys, something
#                                           else is holding the tunnel up
#
# WHY TWO NAMESPACES AND NO ROSENPASS
#   E1 is about WireGuard's own reaction to a PSK change; it does not need
#   Rosenpass, a second machine, or a post-quantum key exchange. Two network
#   namespaces on one Linux host are enough, which is why this is the cheapest
#   of the four experiments in the paper.
#
# STATUS: NOT RUN in the revision that added it (Windows host, no WireGuard, no
#   network). Do not quote numbers from this script until someone has run it and
#   committed the log next to it. The script writes a timestamped log so that
#   the run is auditable.
#
# REQUIREMENTS: Linux, root, kernel WireGuard (module wg or built-in), wg, ip,
#   ping, awk. Tested shape: `ip netns`, `wg set ... preshared-key`.
#
# USAGE:  sudo ./e1_psk_swap.sh [outdir]
# =============================================================================
set -euo pipefail

OUTDIR="${1:-./e1-out}"
NS_A="wg-e1-a"
NS_B="wg-e1-b"
VETH_A="veth-e1-a"
VETH_B="veth-e1-b"
IP_A="10.99.0.1"
IP_B="10.99.0.2"
PORT="51820"
WORK="$(mktemp -d)"
LOG="$OUTDIR/e1_$(date +%Y%m%dT%H%M%S).log"

mkdir -p "$OUTDIR"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }

cleanup() {
  set +e
  ip netns del "$NS_A" 2>/dev/null
  ip netns del "$NS_B" 2>/dev/null
  rm -rf "$WORK"
}
trap cleanup EXIT

say "== E1: PSK write vs installed keypair =="
say "host: $(uname -srm)"
say "wg: $(wg --version 2>/dev/null || echo 'not found')"

command -v wg  >/dev/null || { say "FAIL: wg not installed"; exit 2; }
[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }

# --- keys -------------------------------------------------------------------
umask 077
wg genkey > "$WORK/a.key";  wg pubkey < "$WORK/a.key"  > "$WORK/a.pub"
wg genkey > "$WORK/b.key";  wg pubkey < "$WORK/b.key"  > "$WORK/b.pub"
wg genkey > "$WORK/psk.key"          # the PSK both sides start with
head -c 32 /dev/urandom | base64 > "$WORK/psk2.key"    # the PSK only A gets

# --- topology ---------------------------------------------------------------
ip netns add "$NS_A"; ip netns add "$NS_B"
ip link add "$VETH_A" type veth peer name "$VETH_B"
ip link set "$VETH_A" netns "$NS_A"
ip link set "$VETH_B" netns "$NS_B"
ip -n "$NS_A" addr add "$IP_A/24" dev "$VETH_A"
ip -n "$NS_B" addr add "$IP_B/24" dev "$VETH_B"
ip -n "$NS_A" link set "$VETH_A" up
ip -n "$NS_B" link set "$VETH_B" up
ip -n "$NS_A" link set lo up
ip -n "$NS_B" link set lo up
cp "$WORK/a.key" "$WORK/a.priv"; cp "$WORK/b.key" "$WORK/b.priv"

# Interface names are per-namespace; both sides use wg0.
ip -n "$NS_A" link add wg0 type wireguard
ip -n "$NS_B" link add wg0 type wireguard
ip -n "$NS_A" addr add 10.99.1.1/32 dev wg0
ip -n "$NS_B" addr add 10.99.1.2/32 dev wg0

ip netns exec "$NS_A" wg set wg0 private-key "$WORK/a.priv" \
    peer "$(cat "$WORK/b.pub")" \
    preshared-key "$WORK/psk.key" allowed-ips 10.99.1.2/32 \
    endpoint "$IP_B:$PORT" persistent-keepalive 5
# listen-port is an INTERFACE setting: it must come before the peer clause,
# because everything after `peer <key>` is parsed as a peer setting.
ip netns exec "$NS_B" wg set wg0 private-key "$WORK/b.priv" listen-port "$PORT"
ip netns exec "$NS_B" wg set wg0 peer "$(cat "$WORK/a.pub")" \
    preshared-key "$WORK/psk.key" allowed-ips 10.99.1.1/32
# `wg set` configures the interface only; unlike wg-quick it does NOT install
# routes for the allowed-ips prefixes, so the tunnel addresses need them -- and
# the interface has to be up before a route can point at it.
ip -n "$NS_A" link set wg0 up
ip -n "$NS_B" link set wg0 up
ip -n "$NS_A" route add 10.99.1.2/32 dev wg0
ip -n "$NS_B" route add 10.99.1.1/32 dev wg0

say "-- waiting for the first handshake (the first initiation is sometimes lost"
say "   while the peer's listen socket settles; keepalive retries it) --"
hs=0
for _ in $(seq 1 20); do
  hs=$(ip netns exec "$NS_A" wg show wg0 latest-handshakes | awk '{print $2}')
  [ "${hs:-0}" != "0" ] && break
  sleep 1
done
ip netns exec "$NS_A" wg show wg0 latest-handshakes | tee -a "$LOG"
[ "${hs:-0}" = "0" ] && { say "FAIL: no handshake within 20 s"; exit 3; }
ip netns exec "$NS_A" ping -c 3 -W 1 10.99.1.2 >/dev/null 2>&1 \
  && say "baseline: tunnel forwards" || { say "FAIL: no baseline traffic"; exit 3; }

T0=$(date +%s.%N)
say "T0 = $(date -d @"$T0" -u +%H:%M:%S.%3N) : writing a PSK that B does not share"
ip netns exec "$NS_A" wg set wg0 peer "$(cat "$WORK/b.pub")" \
   preshared-key "$WORK/psk2.key"

# --- watch until traffic stops, at most 240 s -------------------------------
STOP=""
for i in $(seq 1 240); do
  if ! ip netns exec "$NS_A" ping -c 1 -W 1 10.99.1.2 >/dev/null 2>&1; then
    STOP=$(date +%s.%N)
    break
  fi
  sleep 1
done

if [ -z "$STOP" ]; then
  say "RESULT: traffic still flowing 240 s after the write (case c)"
  say "        -> the paper's assumption is not confirmed; investigate"
  exit 4
fi

DELTA=$(awk -v a="$T0" -v b="$STOP" 'BEGIN{printf "%.1f", b-a}')
say "traffic stopped after ${DELTA}s"
say "-- state at stop --"
ip netns exec "$NS_A" wg show wg0 | tee -a "$LOG"
ip netns exec "$NS_A" wg show wg0 latest-handshakes | tee -a "$LOG"

# --- verdict ----------------------------------------------------------------
VERDICT=$(awk -v d="$DELTA" 'BEGIN{
  if (d < 1.0)       print "a: PSK write expired the keypair (paper wrong)";
  else if (d <= 185) print "b: outage at the keypair deadline (paper right)";
  else               print "c: later than 185 s (model of timers wrong)"; }')
say "VERDICT: $VERDICT"
say "log: $LOG"

# Recovery: restore the shared PSK and confirm the next handshake succeeds.
ip netns exec "$NS_A" wg set wg0 peer "$(cat "$WORK/b.pub")" \
   preshared-key "$WORK/psk.key"
sleep 8
ip netns exec "$NS_A" ping -c 3 -W 1 10.99.1.2 >/dev/null 2>&1 \
  && say "recovery: tunnel back after restoring the shared PSK" \
  || say "recovery: NOT back within 8 s -- record this, it is a deviation"

case "$VERDICT" in
  b:*) exit 0 ;;
  *)   exit 5 ;;
esac
