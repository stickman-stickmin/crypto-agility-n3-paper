#!/usr/bin/env bash
# =============================================================================
# E3 NEGATIVE CONTROL (optional, kept under results/e3/negative/): drop the
# Rosenpass UDP port on EGRESS (OUTPUT), not ingress.
#
# WHY THIS IS NOT EVIDENCE FOR THE PROTOCOL
#   Dropping locally generated packets makes sendto(2) return EPERM on this
#   kernel instead of silently discarding the datagram.  Rosenpass 0.2.3
#   propagates a send error out of its event loop, so the INITIATOR exits at
#   ~T_stale with "Operation not permitted (os error 1)" and never reaches its
#   own erasure.  Only the responder erases; after the rules are removed the
#   initiator is gone, so recovery is impossible.  The run measures the trigger
#   (a fatal send error), not a blocked port; E3 therefore drops on INPUT only.
#   It is committed so the difference between the two triggers is checkable.
#
# CONFIG (disclosed): single-initiator (B has no endpoint), verbosity Quiet,
#   no outfile, baseline keypair forced fresh under the shared OSK.
#
# USAGE:  sudo ./e3_negative_egress.sh [outdir]
# =============================================================================
set -uo pipefail
export LC_ALL=C

OUTDIR="${1:-./e3-negative-out}"
NS_A="e3n-a"; NS_B="e3n-b"
VETH_A="e3n-va"; VETH_B="e3n-vb"
IP_A="10.99.0.1"; IP_B="10.99.0.2"
TUN_A="10.99.1.1"; TUN_B="10.99.1.2"
RP_PORT="9999"
WG_PORT_A="51831"; WG_PORT_B="51832"
BASELINE_TIMEOUT=150
OBSERVE_TIMEOUT="${NEG_OBSERVE_TIMEOUT:-330}"
RECOVERY_WAIT="${NEG_RECOVERY_WAIT:-20}"
ZERO_FP="51643eac9777b63a"

mkdir -p "$OUTDIR"
W="$OUTDIR/work"; rm -rf "$W"; mkdir -p "$W"; umask 077
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="$OUTDIR/e3_negative_${STAMP}.log"
CSV="$OUTDIR/e3_negative_${STAMP}.csv"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }
now() { printf '%s\n' "${EPOCHREALTIME:-$(date +%s.%N)}"; }
fp_of() { printf '%s' "$1" | sha256sum | cut -c1-16; }

unblock() {
  set +e
  for ns in "$NS_A" "$NS_B"; do
    ip netns exec "$ns" iptables -D OUTPUT -p udp --dport "$RP_PORT" -j DROP 2>/dev/null
  done
}

cleanup() {
  set +e
  for pid in ${PA:-} ${PB:-}; do kill -9 "$pid" 2>/dev/null; done
  pkill -9 -f "exchange-config $W" 2>/dev/null
  unblock
  ip netns del "$NS_A" 2>/dev/null
  ip netns del "$NS_B" 2>/dev/null
}
trap cleanup EXIT INT TERM
pkill -9 -f "exchange-config $W" 2>/dev/null
ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
ip link del "$VETH_A" 2>/dev/null

say "== E3 NEGATIVE CONTROL: egress (OUTPUT) DROP of the Rosenpass UDP port =="
say "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "host: $(uname -srm)  kernel: $(uname -r)"
say "rosenpass: $(rosenpass --version 2>&1)  wg: $(wg --version 2>&1)  iptables: $(iptables --version 2>&1)"
say "cpu: $(nproc 2>/dev/null || echo '?')  loadavg: $(cut -d' ' -f1-3 /proc/loadavg)"
say "config: single-initiator (B has no endpoint); verbosity Quiet; no outfile."
say "trigger: iptables -I OUTPUT -p udp --dport ${RP_PORT} -j DROP in BOTH namespaces."
say "NOTE: this run measures a fatal send error (EPERM); it is NOT evidence about a blocked port."
say "csv: run,t_s,epoch,phase,psk_fp_a,psk_fp_b,hs_a,hs_b,ping_a2b,ping_b2a,event."

[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }
for t in ip wg iptables rosenpass ping awk sha256sum; do command -v "$t" >/dev/null || { say "FAIL: $t missing"; exit 2; }; done

printf '%s\n' "run,t_s,epoch,phase,psk_fp_a,psk_fp_b,hs_a,hs_b,ping_a2b,ping_b2a,event" > "$CSV"
row() { printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' "$1" "$2" "$3" "$4" "$5" "$6" "${7:-}" "${8:-}" "${9:-}" "${10:-}" "${11:-}" >> "$CSV"; }
hs_a() { ip netns exec "$NS_A" wg show wg0 latest-handshakes | awk '{print $2; exit}'; }
hs_b() { ip netns exec "$NS_B" wg show wg0 latest-handshakes | awk '{print $2; exit}'; }
psk_a_raw() { ip netns exec "$NS_A" wg show wg0 preshared-keys | awk '{print $2; exit}'; }
psk_b_raw() { ip netns exec "$NS_B" wg show wg0 preshared-keys | awk '{print $2; exit}'; }
daemon_alive() { pgrep -f "exchange-config $1" >/dev/null 2>&1; }
PING_RC_A2B=0; PING_RC_B2A=0
ping_both() {
  local cnt="$1" iv="$2" wt="$3" oa="$W/ping_a2b.txt" ob="$W/ping_b2a.txt" p1 p2
  ip netns exec "$NS_A" ping -c "$cnt" -i "$iv" -W "$wt" "$TUN_B" > "$oa" 2>&1 & p1=$!
  ip netns exec "$NS_B" ping -c "$cnt" -i "$iv" -W "$wt" "$TUN_A" > "$ob" 2>&1 & p2=$!
  wait "$p1"; PING_RC_A2B=$?
  wait "$p2"; PING_RC_B2A=$?
}

# ---- keys / topology ----
wg genkey > "$W/a.wg.sec"; wg pubkey < "$W/a.wg.sec" > "$W/a.wg.pub"
wg genkey > "$W/b.wg.sec"; wg pubkey < "$W/b.wg.sec" > "$W/b.wg.pub"
rosenpass gen-keys --public-key "$W/a.rp.pub" --secret-key "$W/a.rp.sec" || { say "FAIL: gen-keys a"; exit 2; }
rosenpass gen-keys --public-key "$W/b.rp.pub" --secret-key "$W/b.rp.sec" || { say "FAIL: gen-keys b"; exit 2; }
PUB_A="$(cat "$W/a.wg.pub")"; PUB_B="$(cat "$W/b.wg.pub")"

ip netns add "$NS_A"; ip netns add "$NS_B"
ip link add "$VETH_A" type veth peer name "$VETH_B"
ip link set "$VETH_A" netns "$NS_A"; ip link set "$VETH_B" netns "$NS_B"
ip -n "$NS_A" addr add "$IP_A/24" dev "$VETH_A"; ip -n "$NS_B" addr add "$IP_B/24" dev "$VETH_B"
ip -n "$NS_A" link set "$VETH_A" up; ip -n "$NS_B" link set "$VETH_B" up
ip -n "$NS_A" link set lo up; ip -n "$NS_B" link set lo up
ip -n "$NS_A" link add wg0 type wireguard; ip -n "$NS_B" link add wg0 type wireguard
ip -n "$NS_A" addr add "$TUN_A/32" dev wg0; ip -n "$NS_B" addr add "$TUN_B/32" dev wg0
ip netns exec "$NS_A" wg set wg0 private-key "$W/a.wg.sec" listen-port "$WG_PORT_A" \
    peer "$PUB_B" allowed-ips "$TUN_B/32" endpoint "$IP_B:$WG_PORT_B" persistent-keepalive 5
ip netns exec "$NS_B" wg set wg0 private-key "$W/b.wg.sec" listen-port "$WG_PORT_B" \
    peer "$PUB_A" allowed-ips "$TUN_A/32" endpoint "$IP_A:$WG_PORT_A" persistent-keepalive 5
ip -n "$NS_A" link set wg0 up; ip -n "$NS_B" link set wg0 up
ip -n "$NS_A" route add "$TUN_B/32" dev wg0; ip -n "$NS_B" route add "$TUN_A/32" dev wg0

cat > "$W/a.toml" <<EOF
public_key = "$W/a.rp.pub"
secret_key = "$W/a.rp.sec"
listen = ["$IP_A:$RP_PORT"]
verbosity = "Quiet"

[[peers]]
public_key = "$W/b.rp.pub"
endpoint = "$IP_B:$RP_PORT"
device = "wg0"
peer = "$PUB_B"
EOF
cat > "$W/b.toml" <<EOF
public_key = "$W/b.rp.pub"
secret_key = "$W/b.rp.sec"
listen = ["$IP_B:$RP_PORT"]
verbosity = "Quiet"

[[peers]]
public_key = "$W/a.rp.pub"
device = "wg0"
peer = "$PUB_A"
EOF

ip netns exec "$NS_A" rosenpass exchange-config "$W/a.toml" > "$W/a.rp.log" 2>&1 & PA=$!
ip netns exec "$NS_B" rosenpass exchange-config "$W/b.toml" > "$W/b.rp.log" 2>&1 & PB=$!
sleep 1
if ! kill -0 "$PA" 2>/dev/null || ! kill -0 "$PB" 2>/dev/null; then
  say "FAIL: a daemon exited at startup"; sed 's/^/    /' "$W"/*.rp.log | tee -a "$LOG"; exit 3
fi
say "daemon A pid=$PA (initiator)  daemon B pid=$PB (responder, no endpoint)"

say "-- waiting for a PSK-protected baseline (<= ${BASELINE_TIMEOUT}s) --"
ok=0
for _ in $(seq 1 "$BASELINE_TIMEOUT"); do
  pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
  if [ -n "$pa" ] && [ "$pa" != "(none)" ] && [ "$pa" = "$pb" ] && [ "$fa" != "$ZERO_FP" ]; then
    ping_both 1 0.2 2
    if [ "$PING_RC_A2B" = 0 ] && [ "$PING_RC_B2A" = 0 ]; then ok=1; break; fi
  fi
  sleep 0.4
done
[ "$ok" = 1 ] || { say "FAIL: no PSK-protected baseline"; exit 3; }
FP_BASE="$fa"
say "baseline: PSKs match (fp=$FP_BASE), tunnel forwards"

printf '%s\n' "$pa" > "$W/cur.psk"
ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" remove
for _ in $(seq 1 50); do
  hh="$(hs_a)"; if [ -z "$hh" ] || [ "$hh" = "0" ]; then break; fi; sleep 0.02
done
ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" allowed-ips "$TUN_B/32" endpoint "$IP_B:$WG_PORT_B" \
    persistent-keepalive 5 preshared-key "$W/cur.psk"
dl="$(awk -v t="$(now)" -v d=12 'BEGIN{printf "%.6f", t+d}')"
while :; do
  if ip netns exec "$NS_A" ping -c 1 -W 2 "$TUN_B" >/dev/null 2>&1; then break; fi
  hnow="${EPOCHREALTIME:-$(now)}"; [[ "$hnow" > "$dl" ]] && break; sleep 0.1
done
ping_both 2 0.2 2
ha="$(hs_a)"; hb="$(hs_b)"; pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
T_BASE="$(now)"
say "fresh WG handshake under the shared OSK: hs_A=$ha hs_B=$hb ; psk_fp A=$fa B=$fb"
row 1 "0.000" "$T_BASE" "pre" "$fa" "$fb" "$ha" "$hb" "1" "1" "baseline"
sleep 3

T_BLOCK="$(now)"
say ""
say "T_BLOCK = $(date -u -d @"$T_BLOCK" +%H:%M:%S.%3N) UTC : OUTPUT DROP udp/${RP_PORT} in both namespaces"
for ns in "$NS_A" "$NS_B"; do
  ip netns exec "$ns" iptables -I OUTPUT -p udp --dport "$RP_PORT" -j DROP
done
row 1 "0.000" "$T_BLOCK" "post" "$fa" "$fb" "$ha" "$hb" "1" "1" "block"

T_A_EXIT=""; T_B_ERASE=""; T_DOWN=""; T_CONFIRM=""
pending_fail=""; pending_ha=""; pending_hb=""; pending_fa=""; pending_fb=""; pending_ob=""
deadline="$(awk -v t="$T_BLOCK" -v d="$OBSERVE_TIMEOUT" 'BEGIN{printf "%.6f", t+d}')"
last_report=0; n_poll=0
while :; do
  pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
  ha="$(hs_a)"; hb="$(hs_b)"
  a_alive=0; daemon_alive "$W/a.toml" && a_alive=1
  t_probe="${EPOCHREALTIME:-$(now)}"
  ping_both 1 0.2 3
  oa=0; [ "$PING_RC_A2B" = 0 ] && oa=1
  ob=0; [ "$PING_RC_B2A" = 0 ] && ob=1
  ts="$(awk -v a="$t_probe" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
  row 1 "$ts" "$t_probe" "post" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "poll"
  n_poll=$(( n_poll + 1 ))

  if [ -z "$T_A_EXIT" ] && [ "$a_alive" = 0 ]; then
    T_A_EXIT="$t_probe"
    row 1 "$ts" "$t_probe" "post" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "a_exit"
    say "A daemon EXITED at t+${ts}s after block (pid $PA gone); a.rp.log is now $(wc -c < "$W/a.rp.log") bytes"
    say "  last lines of a.rp.log:"; tail -3 "$W/a.rp.log" | sed 's/^/    A: /' | tee -a "$LOG"
  fi
  if [ -z "$T_B_ERASE" ] && { [ "$fb" != "$FP_BASE" ] || [ "$fa" != "$FP_BASE" ]; }; then
    T_B_ERASE="$t_probe"
    row 1 "$ts" "$t_probe" "post" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "erase"
    say "ERASE at t+${ts}s after block: psk_fp A=$fa  B=$fb  (baseline=$FP_BASE) ; A changed=$([ "$fa" != "$FP_BASE" ] && echo yes || echo no) B changed=$([ "$fb" != "$FP_BASE" ] && echo yes || echo no)"
  fi
  if [ "$oa" = 0 ]; then
    if [ -z "$pending_fail" ]; then
      pending_fail="$t_probe"; pending_ha="$ha"; pending_hb="$hb"; pending_fa="$fa"; pending_fb="$fb"; pending_ob="$ob"
    else
      T_DOWN="$pending_fail"; T_CONFIRM="$t_probe"
      pts="$(awk -v a="$pending_fail" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
      row 1 "$pts" "$pending_fail" "post" "$pending_fa" "$pending_fb" "$pending_ha" "$pending_hb" "0" "$pending_ob" "down"
      row 1 "$ts" "$t_probe" "post" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "down_confirmed"
      say "down: first of two consecutive failed A->B probes at t+${pts}s after block (confirmed at t+${ts}s)"
      break
    fi
  else
    if [ -n "$pending_fail" ]; then
      pts2="$(awk -v a="$pending_fail" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
      row 1 "$pts2" "$pending_fail" "post" "$pending_fa" "$pending_fb" "$pending_ha" "$pending_hb" "0" "1" "probe_transient_fail"
      pending_fail=""
    fi
  fi
  if [ "$n_poll" -ge $(( last_report + 30 )) ]; then
    last_report=$n_poll
    say "  t+${ts}s ping=$oa/$ob psk_fp A=${fa} B=${fb} hs_A=$ha hs_B=$hb ; daemons A=$(daemon_alive "$W/a.toml" && echo alive || echo dead) B=$(daemon_alive "$W/b.toml" && echo alive || echo dead)"
  fi
  hnow="${EPOCHREALTIME:-$(now)}"
  if [[ "$hnow" > "$deadline" ]]; then break; fi
  sleep 0.8
done

# stop observation if A already exited and B already erased and no outage yet
# (we still unblock and check; no need to wait for the keypair deadline)
say ""
say "-- daemon state at end of observation --"
a_alive=0; daemon_alive "$W/a.toml" && a_alive=1
b_alive=0; daemon_alive "$W/b.toml" && b_alive=1
na="$(wc -c < "$W/a.rp.log")"; nb="$(wc -c < "$W/b.rp.log")"
say "A alive=$a_alive (log ${na} bytes)  B alive=$b_alive (log ${nb} bytes)"

# ---- unblock and try to recover ----
unblock
T_UNBLOCK="$(now)"
row 1 "$(awk -v a="$T_UNBLOCK" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')" "$T_UNBLOCK" "post" "$fa" "$fb" "$ha" "$hb" "0" "0" "unblock"
say "T_UNBLOCK = $(date -u -d @"$T_UNBLOCK" +%H:%M:%S.%3N) UTC : rules removed"
rec_ok=0
rdl="$(awk -v t="$T_UNBLOCK" -v d="$RECOVERY_WAIT" 'BEGIN{printf "%.6f", t+d}')"
while :; do
  pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; f1="$(fp_of "$pa")"; f2="$(fp_of "$pb")"
  ha="$(hs_a)"; hb="$(hs_b)"
  t_probe="${EPOCHREALTIME:-$(now)}"
  ping_both 1 0.2 3
  oa=0; [ "$PING_RC_A2B" = 0 ] && oa=1
  ob=0; [ "$PING_RC_B2A" = 0 ] && ob=1
  ts="$(awk -v a="$t_probe" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
  row 1 "$ts" "$t_probe" "post" "$f1" "$f2" "$ha" "$hb" "$oa" "$ob" "recovery_poll"
  if [ "$oa" = 1 ] && [ "$f1" = "$f2" ] && [ -n "$f1" ] && [ "$f1" != "$ZERO_FP" ]; then rec_ok=1; T_REC="$t_probe"; break; fi
  hnow="${EPOCHREALTIME:-$(now)}"; [[ "$hnow" > "$rdl" ]] && break
  sleep 0.5
done
a_alive_end=0; daemon_alive "$W/a.toml" && a_alive_end=1
b_alive_end=0; daemon_alive "$W/b.toml" && b_alive_end=1
if [ "$rec_ok" = 1 ]; then
  rec_s="$(awk -v a="$T_REC" -v b="$T_UNBLOCK" 'BEGIN{printf "%.3f", a-b}')"
  say "RECOVERED ${rec_s}s after unblocking (unexpected for this negative control)"
else
  rec_s=""
  say "NOT recovered within ${RECOVERY_WAIT}s after unblocking; A daemon alive=$a_alive_end, B daemon alive=$b_alive_end; psk_fp A=$(fp_of "$(psk_a_raw)") B=$(fp_of "$(psk_b_raw)")"
fi

eperm=0; grep -q "Operation not permitted" "$W/a.rp.log" && eperm=1
k2e=""; e2d=""; k2d=""; lha=""
if [ -n "$T_B_ERASE" ]; then k2e="$(awk -v a="$T_B_ERASE" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"; fi
if [ -n "$T_DOWN" ]; then
  k2d="$(awk -v a="$T_DOWN" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
  if [ -n "$T_B_ERASE" ]; then e2d="$(awk -v a="$T_DOWN" -v b="$T_B_ERASE" 'BEGIN{printf "%.3f", a-b}')"; fi
  lha="$(awk -v t="$T_DOWN" -v h="$pending_ha" 'BEGIN{printf "%.3f", t-h}')"
fi
a_exit_s=""; [ -n "$T_A_EXIT" ] && a_exit_s="$(awk -v a="$T_A_EXIT" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
psk_mismatch=0; [ "$(fp_of "$(psk_a_raw)")" != "$(fp_of "$(psk_b_raw)")" ] && psk_mismatch=1
say ""
say "A exit after block          : ${a_exit_s:-not observed}s ; EPERM in a.rp.log: $([ "$eperm" = 1 ] && echo yes || echo no)"
say "B erase after block         : ${k2e:-not observed}s"
say "block -> down               : ${k2d:-not observed}s"
say "erase -> down               : ${e2d:-not observed}s"
say "last handshake -> down      : ${lha:-not observed}s"
say "recovered after unblock     : $([ "$rec_ok" = 1 ] && echo yes || echo no); A daemon dead at end: $([ "$a_alive_end" = 0 ] && echo yes || echo no); B alive at end: $([ "$b_alive_end" = 1 ] && echo yes || echo no); PSK mismatch at end: $([ "$psk_mismatch" = 1 ] && echo yes || echo no)"
say "daemon log bytes            : A=${na} B=${nb}"

line="RUN_SUMMARY run=1 a_exit_s=${a_exit_s} b_erase_s=${k2e} block_to_down_s=${k2d} erase_to_down_s=${e2d} last_hs_to_down_s=${lha} a_exit_eperm=${eperm} a_daemon_dead_at_end=$([ "$a_alive_end" = 0 ] && echo 1 || echo 0) b_daemon_alive_at_end=$([ "$b_alive_end" = 1 ] && echo 1 || echo 0) recovered=${rec_ok} recovery_s=${rec_s} psk_mismatch=${psk_mismatch} log_bytes_a=${na} log_bytes_b=${nb} log_bytes=$((na+nb))"
say "$line"
row 1 "$(awk -v a="$(now)" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')" "$(now)" "post" "$(fp_of "$(psk_a_raw)")" "$(fp_of "$(psk_b_raw)")" "$(hs_a)" "$(hs_b)" "0" "0" "end"
say ""
if [ "$eperm" = 1 ] && [ "$a_alive_end" = 0 ] && [ "$rec_ok" = 0 ]; then
  say "VERDICT: egress DROP makes the initiator exit with EPERM (Operation not permitted), so this trigger measures the harness,"
  say "         not a blocked port; only the responder erases and recovery is impossible because the initiator is gone."
  RC=0
else
  say "VERDICT: DEVIATION from the expected negative-control outcome (eperm=${eperm}, a_dead=${a_alive_end}, recovered=${rec_ok})."
  RC=5
fi
say "log: $LOG"
say "csv: $CSV"
chmod 644 "$LOG" "$CSV" 2>/dev/null || true
rm -rf "$W"
exit "$RC"
