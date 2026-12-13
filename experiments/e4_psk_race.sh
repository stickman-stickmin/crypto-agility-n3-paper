#!/usr/bin/env bash
# =============================================================================
# E4 of Table IX: write the PSK while a WireGuard handshake is in flight.
#
# WHAT THIS MEASURES
#   The model in Section VII assumes a PSK write is ATOMIC with respect to a
#   handshake.  If it is not, a write that lands between an initiation and its
#   response could install a keypair that the two ends derive from different
#   values, leaving the tunnel "up" while nothing gets through.
#
#   The paper predicts at most a transient blackhole of one retry interval.  Two
#   things have to be separated to test that, and an earlier probe of ours
#   conflated them:
#
#     * a MISMATCH (only one end writes) makes every later handshake fail, so
#       the tunnel stays down for reasons that have nothing to do with racing;
#     * the RACE (both ends write, one handshake is in flight) should cost at
#       most that one handshake.
#
#   So every write here is applied to BOTH ends with the SAME new value, and the
#   comparison is between writing inside the window and writing outside it.  If
#   the two cost the same, the race is benign; if the inside write costs an
#   extra retry, the model's atomicity assumption is wrong.
#
# TIMING
#   On a veth the in-flight window is sub-millisecond, so it is widened with
#   tc netem (700 ms each way, ~1.4 s round trip).  Offsets are relative to the
#   forced initiation:
#     +0.6 s  the initiation has NOT yet reached the peer
#     +1.0 s  the peer has it and has answered; the response is in flight
#     +2.5 s  after the handshake completed (control: a write outside the window)
#
# REQUIREMENTS: root, ip, wg, tc, ping.
#
# USAGE:  sudo ./e4_psk_race.sh [outdir]
# =============================================================================
set -uo pipefail

OUTDIR="${1:-./e4-out}"
NS_A="e4-a"; NS_B="e4-b"
VETH_A="veth-e4-a"; VETH_B="veth-e4-b"
IP_A="10.99.0.1"; IP_B="10.99.0.2"
TUN_A="10.99.1.1"; TUN_B="10.99.1.2"
PORT_A="51831"; PORT_B="51832"
DELAY="700ms"
HS_TIMEOUT=40

W="$OUTDIR/work"; rm -rf "$W"; mkdir -p "$W"; umask 077
mkdir -p "$OUTDIR"
LOG="$OUTDIR/e4_$(date +%Y%m%dT%H%M%S).log"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }

cleanup() {
  set +e
  pkill -9 -f "exchange-config $W" 2>/dev/null
  ip netns del "$NS_A" 2>/dev/null
  ip netns del "$NS_B" 2>/dev/null
  : # keep $W
}
trap cleanup EXIT INT TERM
ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
ip link del "$VETH_A" 2>/dev/null

say "== E4: PSK write racing an in-flight handshake =="
say "host: $(uname -srm)"
say "wg: $(wg --version 2>&1)"
[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }
command -v tc >/dev/null || { say "FAIL: tc not installed"; exit 2; }

# --- keys and four pre-shared values ---------------------------------------
wg genkey > "$W/a.sec"; wg pubkey < "$W/a.sec" > "$W/a.pub"
wg genkey > "$W/b.sec"; wg pubkey < "$W/b.sec" > "$W/b.pub"
PUB_A=$(cat "$W/a.pub"); PUB_B=$(cat "$W/b.pub")
for n in 1 2 3 4; do wg genkey > "$W/psk$n"; done

# --- topology ---------------------------------------------------------------
ip netns add "$NS_A"; ip netns add "$NS_B"
ip link add "$VETH_A" type veth peer name "$VETH_B"
ip link set "$VETH_A" netns "$NS_A"; ip link set "$VETH_B" netns "$NS_B"
ip -n "$NS_A" addr add "$IP_A/24" dev "$VETH_A"
ip -n "$NS_B" addr add "$IP_B/24" dev "$VETH_B"
ip -n "$NS_A" link set "$VETH_A" up; ip -n "$NS_B" link set "$VETH_B" up
ip -n "$NS_A" link set lo up;        ip -n "$NS_B" link set lo up
ip -n "$NS_A" link add wg0 type wireguard
ip -n "$NS_B" link add wg0 type wireguard
ip -n "$NS_A" addr add "$TUN_A/32" dev wg0
ip -n "$NS_B" addr add "$TUN_B/32" dev wg0
ip netns exec "$NS_A" wg set wg0 private-key "$W/a.sec" listen-port "$PORT_A"
ip netns exec "$NS_B" wg set wg0 private-key "$W/b.sec" listen-port "$PORT_B"

peer_a() {   # (psk file) -> install the peer on A; sends an initiation if none
  ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" allowed-ips "$TUN_B/32" \
      endpoint "$IP_B:$PORT_B" persistent-keepalive 5 preshared-key "$1"
}
peer_b() {
  ip netns exec "$NS_B" wg set wg0 peer "$PUB_A" allowed-ips "$TUN_A/32" \
      endpoint "$IP_A:$PORT_A" persistent-keepalive 5 preshared-key "$1"
}
set_psk() { peer_a "$1"; peer_b "$1"; CUR="$1"; }   # both ends, same value

set_psk "$W/psk1"
ip -n "$NS_A" link set wg0 up; ip -n "$NS_B" link set wg0 up
ip -n "$NS_A" route add "$TUN_B/32" dev wg0
ip -n "$NS_B" route add "$TUN_A/32" dev wg0

hs() { ip netns exec "$NS_A" wg show wg0 latest-handshakes | awk '{print $2}'; }

# wait until a handshake NEWER than $1 has completed; echoes elapsed seconds
wait_hs() {
  local old="$1" t0="$2" i h
  for i in $(seq 1 $((HS_TIMEOUT * 20))); do
    h=$(hs)
    if [ -n "$h" ] && [ "$h" != "0" ] && [ "$h" != "$old" ]; then
      echo "$(date +%s.%N) - $t0" | bc; return 0
    fi
    sleep 0.05
  done
  echo "timeout"; return 1
}

# --- establish a baseline before widening the window -----------------------
say "-- bringing the tunnel up at the un-delayed path --"
for _ in $(seq 1 60); do
  ip netns exec "$NS_A" ping -c 1 -W 1 "$TUN_B" >/dev/null 2>&1 && break
  sleep 1
done
ip netns exec "$NS_A" ping -c 2 -W 2 -q "$TUN_B" | tail -1 | tee -a "$LOG"

say "-- widening the in-flight window: tc netem $DELAY each way --"
ip netns exec "$NS_A" tc qdisc add dev "$VETH_A" root netem delay "$DELAY"
ip netns exec "$NS_B" tc qdisc add dev "$VETH_B" root netem delay "$DELAY"
ip netns exec "$NS_A" ping -c 3 -W 3 -q "$IP_B" | tail -1 | tee -a "$LOG"

# --- one trial -------------------------------------------------------------
# $1 label, $2 write offset in seconds ("-" = no write), $3 psk file to write.
# The initiation is forced by removing and re-installing the peer on A, which
# is the only way to start one on demand; it costs A its keypair, so the
# quantity compared across trials is the time from the forced initiation to the
# next COMPLETED handshake, not tunnel uptime.
force_init() { ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" remove; peer_a "$CUR"; }

trial() {
  local label="$1" off="$2" pskf="$3" old t0 d
  old=$(hs); force_init; t0=$(date +%s.%N)
  if [ "$off" != "-" ]; then
    sleep "$off"
    set_psk "$pskf"                      # BOTH ends, same new value
    say "  [$label] wrote a new value at +${off}s"
  fi
  d=$(wait_hs "$old" "$t0") || { say "  [$label] NO handshake within ${HS_TIMEOUT}s"; echo "timeout"; return; }
  say "  [$label] handshake completed $(printf '%.3f' "$d")s after the initiation"
  echo "$d"
}

say ""
say "-- trials: each starts from a forced initiation; offsets are relative to it --"
B=$(trial baseline - "$CUR" | tail -1)
pre=$(trial mid-pre 0.6 "$W/psk2" | tail -1)       # peer has not seen the initiation yet
win=$(trial mid-win 1.0 "$W/psk3" | tail -1)       # peer answered; response in flight to A

# control: the write lands AFTER a completed handshake, then a fresh handshake
# is forced.  Same number of handshakes as the two mid-window trials, but the
# write is outside the window.
old=$(hs); force_init; t0=$(date +%s.%N); wait_hs "$old" "$t0" >/dev/null
sleep 1
set_psk "$W/psk4"
say "  [post] wrote a new value after the handshake had completed"
old2=$(hs); force_init; t2=$(date +%s.%N)
post=$(wait_hs "$old2" "$t2" | tail -1) || post="timeout"
say "  [post] handshake completed $(printf '%.3f' "$post")s after the initiation"

# --- does the tunnel still work after all of this? -------------------------
sleep 1
if ip netns exec "$NS_A" ping -c 3 -W 2 "$TUN_B" >/dev/null 2>&1; then
  say ""; say "tunnel: forwarding after the trials"
else
  say ""; say "tunnel: NOT forwarding after the trials"
fi
say "state:"; ip netns exec "$NS_A" wg show wg0 | sed 's/^/  A: /' | tee -a "$LOG"

say ""
say "VERDICT: a write inside the window versus one outside it"
say "  baseline (no write)          : ${B}s"
say "  write at +0.6 s (pre-arrival): ${pre}s"
say "  write at +1.0 s (in flight)  : ${win}s"
say "  write at +2.5 s (after)      : ${post}s"
say "  A write inside the window costs the SAME as one outside it if the last"
say "  two numbers agree; it costs one lost handshake if the inside number is"
say "  roughly one REKEY_TIMEOUT (5 s) larger."
say "log: $LOG"
