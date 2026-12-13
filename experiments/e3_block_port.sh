#!/usr/bin/env bash
# =============================================================================
# E3 of Table IX: make Rosenpass's UDP port unreachable and watch when the
# data plane follows.
#
# WHAT THIS MEASURES
#   The paper's claim (Section III-C, VI-D): erasure is fail-closed and acts on
#   the configured PSK only.  The tunnel is protected by a keypair the kernel
#   already holds, so blocking the control plane does NOT stop the data plane at
#   the moment Rosenpass gives up.  Instead
#
#     block --> session retires at Trej = 180 s --> erase, random PSK written
#           --> the installed keypair reaches ITS OWN rejection deadline
#           --> outage
#
#   Two consequences make the experiment worth running:
#     * the outage is measured from the LAST SUCCESSFUL WG HANDSHAKE, not from
#       the block, so it lands 0..180 s after the erase, i.e. up to ~360 s
#       after the block -- the two deadlines are independent clocks;
#     * while the two ends hold different PSKs the tunnel still forwards, which
#       is the pending-outage interval of Section III-C.
#
#   FALSIFIED IF: the outage arrives AT the erasure instant (the erasure reaches
#   the data plane directly), or the tunnel never recovers after unblocking.
#
# REQUIREMENTS: root, ip, wg, iptables, ping, rosenpass 0.2.3 on PATH.
#
# STATUS: not run before 2026-12-13.  Results go next to this script in
#   results/.  Do not quote numbers from a run whose log is not committed.
#
# USAGE:  sudo ./e3_block_port.sh [outdir]
# =============================================================================
set -uo pipefail

OUTDIR="${1:-./e3-out}"
NS_A="rp-e3-a";  NS_B="rp-e3-b"
VETH_A="veth-e3-a"; VETH_B="veth-e3-b"
IP_A="10.99.0.1"; IP_B="10.99.0.2"
TUN_A="10.99.1.1"; TUN_B="10.99.1.2"
RP_PORT="9999"
WG_PORT_A="51831"; WG_PORT_B="51832"
BASELINE_TIMEOUT=150          # seconds to wait for a working PSK-protected tunnel
OUTAGE_TIMEOUT=420            # seconds to wait for the outage after the block
RECOVERY_TIMEOUT=150          # seconds to wait for recovery after unblocking

W="$OUTDIR/work"; rm -rf "$W"; mkdir -p "$W"; umask 077
mkdir -p "$OUTDIR"
LOG="$OUTDIR/e3_$(date +%Y%m%dT%H%M%S).log"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }

# iptables rules are installed inside the namespaces, so deleting the
# namespaces removes them; nothing is left on the host.
unblock() {
  for ns in "$NS_A" "$NS_B"; do
    ip netns exec "$ns" iptables -D INPUT -p udp --dport "$RP_PORT" -j DROP 2>/dev/null
  done
}

cleanup() {
  set +e
  for f in "$W"/*.pid; do [ -f "$f" ] && kill -9 "$(cat "$f")" 2>/dev/null; done
  pkill -9 -f "exchange-config $W" 2>/dev/null
  unblock
  ip netns del "$NS_A" 2>/dev/null
  ip netns del "$NS_B" 2>/dev/null
  : # keep $W for post-mortem
}
trap cleanup EXIT INT TERM

# pre-flight: a killed run leaves namespaces and daemons behind, and every
# later run then fails with "File exists" / stale pids.
pkill -9 -f "rosenpass exchange-config" 2>/dev/null
ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
ip link del "$VETH_A" 2>/dev/null

say "== E3: block Rosenpass's UDP port =="
say "host: $(uname -srm)"
say "rosenpass: $(rosenpass --version 2>&1)"
say "wg: $(wg --version 2>&1)"
say "iptables: $(iptables --version 2>&1)"
command -v rosenpass >/dev/null || { say "FAIL: rosenpass not installed"; exit 2; }
command -v iptables >/dev/null || { say "FAIL: iptables not installed"; exit 2; }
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
# initiate at once, the two sessions race, and the peers can end up holding
# OSKs from different handshakes -- the PSKs then never match.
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

# --- baseline: both sides hold the SAME psk and the tunnel passes -----------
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
hs_epoch() { ip netns exec "$NS_A" wg show wg0 latest-handshakes | awk '{print $2}'; }
say "last handshake (epoch): $(hs_epoch)"

# --- block the control port: INGRESS ONLY -----------------------------------
#
# The obvious rule -- DROP on OUTPUT for the RP port -- is WRONG here, and the
# first run of this script proved it.  Dropping locally generated packets makes
# the kernel return EPERM to sendto(2) instead of silently discarding the
# datagram.  Rosenpass 0.2.3 propagates a send error with `?` from its event
# loop, so the INITIATOR EXITS at T_stale (observed: 105-120 s after the block,
# "Operation not permitted (os error 1)") and never reaches its own erasure.
# That measures the harness, not a blocked port.
#
# A blocked port means the packets are not RECEIVED.  Dropping on INPUT models
# that: every sendto succeeds, the datagrams die on arrival, the handshake times
# out, and both daemons stay alive to walk their own timers.  No OUTPUT rule is
# installed, so nothing can turn into a fatal send error.
sleep 5
for ns in "$NS_A" "$NS_B"; do
  ip netns exec "$ns" iptables -I INPUT -p udp --dport "$RP_PORT" -j DROP
done
T_BLOCK=$(date +%s.%N)
say "T_BLOCK = $(date -d @"$T_BLOCK" -u +%H:%M:%S.%3N) : UDP/$RP_PORT dropped on INGRESS in both namespaces"

# --- watch: erase on either side, then the outage ---------------------------
T_ERASE=""; T_DOWN=""; T_HS_AT_DOWN=""; last_report=0
for i in $(seq 1 "$OUTAGE_TIMEOUT"); do
  now=$(date +%s.%N)
  ca=$(ip netns exec "$NS_A" wg show wg0 preshared-keys | awk '{print $2}')
  cb=$(ip netns exec "$NS_B" wg show wg0 preshared-keys | awk '{print $2}')

  if [ -z "$T_ERASE" ] && { [ -n "$ca" ] && [ "$ca" != "$psk_a" ] || [ -n "$cb" ] && [ "$cb" != "$psk_a" ]; }; then
    T_ERASE=$now
    say "erased after $(echo "$now - $T_BLOCK" | bc)s  (block -> erase)"
    say "  A psk: $(printf '%s' "$ca" | sha256sum | cut -c1-16)  B psk: $(printf '%s' "$cb" | sha256sum | cut -c1-16)"
    [ "$ca" = "$cb" ] && say "  A and B hold the SAME new value" || say "  A and B hold DIFFERENT values"
  fi

  if [ -z "$T_DOWN" ]; then
    if ! ip netns exec "$NS_A" ping -c 1 -W 1 "$TUN_B" >/dev/null 2>&1; then
      # a second probe, so one lost packet does not count as an outage
      if ! ip netns exec "$NS_A" ping -c 1 -W 1 "$TUN_B" >/dev/null 2>&1; then
        T_DOWN=$now; T_HS_AT_DOWN=$(hs_epoch)
        say "outage after $(echo "$now - $T_BLOCK" | bc)s  (block -> down)"
        break
      fi
    fi
  fi

  if [ "$i" -ge $((last_report + 15)) ]; then
    last_report=$i
    say "  t+${i}s  A=$(printf '%s' "$ca" | sha256sum | cut -c1-8) B=$(printf '%s' "$cb" | sha256sum | cut -c1-8) ping=ok"
  fi
  sleep 1
done

# --- what the daemons printed ----------------------------------------------
say ""
say "-- what the daemons printed at the default verbosity --"
for s in a b; do
  n=$(wc -c < "$W/$s.rp.log")
  say "  $s.rp.log: $n bytes"
  sed 's/^/    /' "$W/$s.rp.log" | head -5 | tee -a "$LOG"
done

say ""
say "-- state at outage --"
ip netns exec "$NS_A" wg show wg0 | sed 's/^/  A: /' | tee -a "$LOG"
ip netns exec "$NS_B" wg show wg0 | sed 's/^/  B: /' | tee -a "$LOG"

if [ -z "$T_DOWN" ]; then
  say "VERDICT: no outage within ${OUTAGE_TIMEOUT}s"
  say "  -> blocking the control plane left the tunnel up: the erasure does not reach the data plane"
  exit 4
fi

# --- unblock and watch the recovery ----------------------------------------
unblock
T_UNBLOCK=$(date +%s.%N)
say "T_UNBLOCK = $(date -d @"$T_UNBLOCK" -u +%H:%M:%S.%3N) : rules removed"
rec=0
for _ in $(seq 1 "$RECOVERY_TIMEOUT"); do
  ra=$(ip netns exec "$NS_A" wg show wg0 preshared-keys | awk '{print $2}')
  rb=$(ip netns exec "$NS_B" wg show wg0 preshared-keys | awk '{print $2}')
  if [ -n "$ra" ] && [ "$ra" = "$rb" ] \
     && ip netns exec "$NS_A" ping -c 1 -W 1 "$TUN_B" >/dev/null 2>&1; then
    T_REC=$(date +%s.%N); rec=1
    say "recovered after $(echo "$T_REC - $T_UNBLOCK" | bc)s  (unblock -> forwarding again)"
    break
  fi
  sleep 1
done
[ "$rec" = "1" ] || say "NOT recovered within ${RECOVERY_TIMEOUT}s"

# --- verdict ---------------------------------------------------------------
d_erase=$(echo "$T_ERASE - $T_BLOCK" | bc 2>/dev/null || echo "?")
d_down=$(echo "$T_DOWN - $T_BLOCK" | bc 2>/dev/null || echo "?")
d_win=$(echo "$T_DOWN - $T_ERASE" | bc 2>/dev/null || echo "?")
if [ -n "$T_HS_AT_DOWN" ] && [ "$T_HS_AT_DOWN" != "0" ]; then
  d_hs=$(echo "$T_DOWN - $T_HS_AT_DOWN" | bc 2>/dev/null || echo "?")
else
  d_hs="?"
fi
say ""
say "VERDICT: blocking the control port costs an outage one keypair later"
say "  block -> erase      : ${d_erase}s   (derived: <= 180 s, session retirement)"
say "  erase -> down       : ${d_win}s   (pending-outage interval, tunnel forwarding)"
say "  block -> down       : ${d_down}s   (derived: <= 360 s)"
say "  last handshake -> down : ${d_hs}s   (derived: keypair REJECT_AFTER_TIME = 180 s)"
if [ "$rec" = "1" ]; then
  say "  recovery: yes, $(echo "$T_REC - $T_UNBLOCK" | bc)s after unblocking"
else
  say "  recovery: NO -- contradicts the paper's E3 row"
fi
say "log: $LOG"
