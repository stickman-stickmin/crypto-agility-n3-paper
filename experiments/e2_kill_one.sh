#!/usr/bin/env bash
# =============================================================================
# E2 of Table IX: kill ONE Rosenpass daemon and leave the other running.
#
# WHAT THIS MEASURES
#   The paper's corrected claim (Section III-E): a single-peer crash is not a
#   silent freeze. The surviving peer keeps evaluating its own session, retires,
#   fails to handshake, erases its PSK at Trej = 180 s, and the data plane goes
#   down when the installed WireGuard keypair reaches its own rejection deadline.
#   So we expect:
#
#     kill --(<= 180 s)--> surviving peer erases  --(<= 180 s)--> tunnel down
#
#   and, at the default verbosity with no outfile, NO record of any of it.
#
#   The older, single-process model predicted "availability is unaffected".
#   This script is the experiment that decides between the two.
#
# REQUIREMENTS: root, ip, wg, ping, rosenpass 0.2.3 on PATH.
#
# STATUS: not run before 2026-12-13; results go next to this script in
#   results/. Do not quote numbers from a run whose log is not committed.
#
# USAGE:  sudo ./e2_kill_one.sh [outdir]
# =============================================================================
set -uo pipefail

OUTDIR="${1:-./e2-out}"
NS_A="rp-e2-a";  NS_B="rp-e2-b"
VETH_A="veth-e2-a"; VETH_B="veth-e2-b"
IP_A="10.99.0.1"; IP_B="10.99.0.2"
TUN_A="10.99.1.1"; TUN_B="10.99.1.2"
RP_PORT="9999"
WG_PORT_A="51831"; WG_PORT_B="51832"
BASELINE_TIMEOUT=150          # seconds to wait for a working PSK-protected tunnel
OUTAGE_TIMEOUT=420            # seconds to wait for the outage after the kill

W="$OUTDIR/work"; rm -rf "$W"; mkdir -p "$W"; umask 077
mkdir -p "$OUTDIR"
LOG="$OUTDIR/e2_$(date +%Y%m%dT%H%M%S).log"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }

cleanup() {
  set +e
  for f in "$W"/*.pid; do [ -f "$f" ] && kill -9 "$(cat "$f")" 2>/dev/null; done
  pkill -9 -f "exchange-config $W" 2>/dev/null
  ip netns del "$NS_A" 2>/dev/null
  ip netns del "$NS_B" 2>/dev/null
  : # keep $W for post-mortem
}
trap cleanup EXIT INT TERM

# pre-flight: a run that was killed can leave its namespaces and daemons behind,
# and every later run then fails with "File exists" / stale pids.
pkill -9 -f "rosenpass exchange-config" 2>/dev/null
ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
ip link del "$VETH_A" 2>/dev/null

say "== E2: SIGKILL one Rosenpass daemon =="
say "host: $(uname -srm)"
say "rosenpass: $(rosenpass --version 2>&1)"
say "wg: $(wg --version 2>&1)"
command -v rosenpass >/dev/null || { say "FAIL: rosenpass not installed"; exit 2; }
[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }

# --- keys -------------------------------------------------------------------
wg genkey > "$W/a.wg.sec"; wg pubkey < "$W/a.wg.sec" > "$W/a.wg.pub"
wg genkey > "$W/b.wg.sec"; wg pubkey < "$W/b.wg.sec" > "$W/b.wg.pub"
rosenpass gen-keys --public-key "$W/a.rp.pub" --secret-key "$W/a.rp.sec" \
  || { say "FAIL: rosenpass gen-keys (local)"; exit 2; }
rosenpass gen-keys --public-key "$W/b.rp.pub" --secret-key "$W/b.rp.sec" \
  || { say "FAIL: rosenpass gen-keys (remote)"; exit 2; }

# --- topology ---------------------------------------------------------------
ip netns add "$NS_A"; ip netns add "$NS_B"
ip link add "$VETH_A" type veth peer name "$VETH_B"
ip link set "$VETH_A" netns "$NS_A"; ip link set "$VETH_B" netns "$NS_B"
ip -n "$NS_A" addr add "$IP_A/24" dev "$VETH_A"
ip -n "$NS_B" addr add "$IP_B/24" dev "$VETH_B"
ip -n "$NS_A" link set "$VETH_A" up; ip -n "$NS_B" link set "$VETH_B" up
ip -n "$NS_A" link set lo up;        ip -n "$NS_B" link set lo up

# --- wireguard, no PSK yet (Rosenpass supplies it) ---------------------------
ip -n "$NS_A" link add wg0 type wireguard
ip -n "$NS_B" link add wg0 type wireguard
ip -n "$NS_A" addr add "$TUN_A/32" dev wg0
ip -n "$NS_B" addr add "$TUN_B/32" dev wg0
ip netns exec "$NS_A" wg set wg0 private-key "$W/a.wg.sec" listen-port "$WG_PORT_A" \
    peer "$(cat "$W/b.wg.pub")" allowed-ips "$TUN_B/32" \
    endpoint "$IP_B:$WG_PORT_B" persistent-keepalive 5
ip netns exec "$NS_B" wg set wg0 private-key "$W/b.wg.sec" listen-port "$WG_PORT_B" \
    peer "$(cat "$W/a.wg.pub")" allowed-ips "$TUN_A/32" \
    endpoint "$IP_A:$WG_PORT_A" persistent-keepalive 5
ip -n "$NS_A" link set wg0 up; ip -n "$NS_B" link set wg0 up
ip -n "$NS_A" route add "$TUN_B/32" dev wg0
ip -n "$NS_B" route add "$TUN_A/32" dev wg0

# --- rosenpass configs (wg integration: device + peer are flattened) --------
cat > "$W/a.toml" <<EOF
public_key = "$W/a.rp.pub"
secret_key = "$W/a.rp.sec"
listen = ["$IP_A:$RP_PORT"]
verbosity = "Quiet"

[[peers]]
public_key = "$W/b.rp.pub"
endpoint = "$IP_B:$RP_PORT"
device = "wg0"
peer = "$(cat "$W/b.wg.pub")"
EOF
cat > "$W/b.toml" <<EOF
public_key = "$W/b.rp.pub"
secret_key = "$W/b.rp.sec"
listen = ["$IP_B:$RP_PORT"]
verbosity = "Quiet"

# B has NO endpoint on purpose: with an endpoint on both sides both daemons
# initiate at once, the two sessions race, and the two peers can end up holding
# OSKs from different handshakes -- the PSKs then never match.  One initiator is
# also what the role asymmetry of the source is for.
[[peers]]
public_key = "$W/a.rp.pub"
device = "wg0"
peer = "$(cat "$W/a.wg.pub")"
EOF

say "-- starting both daemons at the default verbosity, no outfile --"
ip netns exec "$NS_A" rosenpass exchange-config "$W/a.toml" > "$W/a.rp.log" 2>&1 &
ip netns exec "$NS_B" rosenpass exchange-config "$W/b.toml" > "$W/b.rp.log" 2>&1 &
sleep 3
PA=$(pgrep -f "exchange-config $W/a.toml" | head -1)
PB=$(pgrep -f "exchange-config $W/b.toml" | head -1)
say "daemon A pid=$PA  daemon B pid=$PB"
sleep 2
for s in a b; do
  if ! pgrep -f "exchange-config $W/$s.toml" >/dev/null; then
    say "FAIL: daemon $s exited; its log:"; sed 's/^/    /' "$W/$s.rp.log" | tee -a "$LOG"
    exit 3
  fi
done
[ -n "$PA" ] && [ -n "$PB" ] || { say "FAIL: a daemon did not start"; cat "$W"/*.rp.log; exit 3; }

# --- baseline: both sides must hold the SAME psk and the tunnel must pass ---
say "-- waiting for a PSK-protected tunnel (<= ${BASELINE_TIMEOUT}s) --"
psk_a=""; psk_b=""; ok=0
for _ in $(seq 1 "$BASELINE_TIMEOUT"); do
  psk_a=$(ip netns exec "$NS_A" wg show wg0 preshared-keys | awk '{print $2}')
  psk_b=$(ip netns exec "$NS_B" wg show wg0 preshared-keys | awk '{print $2}')
  if [ -n "$psk_a" ] && [ -n "$psk_b" ] && [ "$psk_a" = "$psk_b" ] \
     && ip netns exec "$NS_A" ping -c 1 -W 1 "$TUN_B" >/dev/null 2>&1; then
    ok=1; break
  fi
  sleep 1
done
[ "$ok" = "1" ] || { say "FAIL: no PSK-protected baseline"; ip netns exec "$NS_A" wg show; exit 3; }
say "baseline: PSKs match, tunnel forwards"
say "psk fingerprint: $(printf '%s' "$psk_a" | sha256sum | cut -c1-16)"

# --- kill one daemon --------------------------------------------------------
sleep 5
T_KILL=$(date +%s.%N)
say "T_KILL = $(date -d @"$T_KILL" -u +%H:%M:%S.%3N) : SIGKILL daemon A, B keeps running"
kill -9 "$PA" 2>/dev/null
wait "$PA" 2>/dev/null

# --- watch: erase on B, then outage ----------------------------------------
T_ERASE=""; T_DOWN=""
for _ in $(seq 1 "$OUTAGE_TIMEOUT"); do
  now=$(date +%s.%N)
  cur=$(ip netns exec "$NS_B" wg show wg0 preshared-keys | awk '{print $2}')
  if [ -z "$T_ERASE" ] && [ -n "$cur" ] && [ "$cur" != "$psk_a" ]; then
    T_ERASE=$now
    say "survivor erased its PSK after $(echo "$now - $T_KILL" | bc)s"
    say "  new psk fingerprint: $(printf '%s' "$cur" | sha256sum | cut -c1-16)"
  fi
  if ! ip netns exec "$NS_A" ping -c 1 -W 1 "$TUN_B" >/dev/null 2>&1; then
    # confirm with a second probe, so a single lost packet does not count
    if ! ip netns exec "$NS_A" ping -c 1 -W 1 "$TUN_B" >/dev/null 2>&1; then
      T_DOWN=$now; break
    fi
  fi
  sleep 1
done

# --- verdict ---------------------------------------------------------------
say ""
say "-- state at end --"
ip netns exec "$NS_A" wg show wg0 | sed 's/^/  A: /' | tee -a "$LOG"
ip netns exec "$NS_B" wg show wg0 | sed 's/^/  B: /' | tee -a "$LOG"

say ""
say "-- what the daemons printed at the default verbosity --"
for s in a b; do
  n=$(wc -c < "$W/$s.rp.log")
  say "  $s.rp.log: $n bytes"
  sed 's/^/    /' "$W/$s.rp.log" | head -5 | tee -a "$LOG"
done

if [ -z "$T_DOWN" ]; then
  say "VERDICT: no outage within ${OUTAGE_TIMEOUT}s"
  say "  -> a single-peer crash left the tunnel up: the OLD model's claim"
  exit 4
fi
d_erase=$(echo "$T_ERASE - $T_KILL" | bc 2>/dev/null || echo "?")
d_down=$(echo "$T_DOWN - $T_ERASE" | bc 2>/dev/null || echo "?")
d_total=$(echo "$T_DOWN - $T_KILL" | bc 2>/dev/null || echo "?")
say "VERDICT: single-peer crash DOES take the tunnel down"
say "  kill -> erase : ${d_erase}s   (paper: <= 180 s)"
say "  erase -> down : ${d_down}s   (paper: <= 180 s)"
say "  kill -> down  : ${d_total}s  (paper: <= 360 s)"
say "log: $LOG"
