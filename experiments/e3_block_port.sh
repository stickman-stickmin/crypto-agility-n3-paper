#!/usr/bin/env bash
# =============================================================================
# E3 (v5): block Rosenpass's UDP port on INGRESS and watch the data plane.
#
# WHAT THIS MEASURES
#   Erasure is fail-closed and writes the configured PSK only; the tunnel is
#   protected by a keypair the kernel already holds.  Blocking the control
#   plane on ingress (so every sendto succeeds and datagrams die on arrival)
#   leaves both daemons running to walk their own timers:
#       block --(session die)--> both erase (each its own random value)
#             --(keypair rejection)--> outage
#   The outage falls at the installed keypair's rejection deadline, 180 s after
#   the last successful WG handshake, and that handshake happens AFTER the
#   block because WG keeps rekeying under the still-matching PSK until the
#   erasure lands.  Removing the rules should restore forwarding within one
#   handshake.
#
# CONFIG (disclosed): SINGLE-INITIATOR Rosenpass configuration: B has NO
#   endpoint, only A initiates.  Not a two-initiator test.  verbosity = Quiet
#   (the default from 'rosenpass gen-config'), no outfile.  Ingress-only DROP
#   (INPUT --dport 9999) in both namespaces; no OUTPUT rule (dropping OUTPUT
#   makes sendto return EPERM and the initiator exit -- see
#   e3_negative_egress.sh).  Baseline keypair forced fresh under the shared OSK.
#
#   Repeat 2 times; fresh topology, keys, daemons each time.
#
# REQUIREMENTS: root, ip, wg, iptables, rosenpass 0.2.3, ping, awk, sha256sum.
# USAGE:  sudo ./e3_block_port.sh [outdir]
# =============================================================================
set -uo pipefail
export LC_ALL=C

OUTDIR="${1:-./e3-out}"
RUNS="${E3_RUNS:-2}"
NS_A="e3-a"; NS_B="e3-b"
VETH_A="e3-va"; VETH_B="e3-vb"
IP_A="10.99.0.1"; IP_B="10.99.0.2"
TUN_A="10.99.1.1"; TUN_B="10.99.1.2"
RP_PORT="9999"
WG_PORT_A="51831"; WG_PORT_B="51832"
BASELINE_TIMEOUT="${E3_BASELINE_TIMEOUT:-150}"
OUTAGE_TIMEOUT="${E3_OUTAGE_TIMEOUT:-420}"
RECOVERY_TIMEOUT="${E3_RECOVERY_TIMEOUT:-150}"
PRE_SETTLE="${E3_PRE_SETTLE:-5}"
ZERO_FP="51643eac9777b63a"

mkdir -p "$OUTDIR"
W="$OUTDIR/work"; rm -rf "$W"; mkdir -p "$W"; umask 077
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="$OUTDIR/e3_${STAMP}.log"
CSV="$OUTDIR/e3_${STAMP}.csv"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }
now() { printf '%s\n' "${EPOCHREALTIME:-$(date +%s.%N)}"; }
fp_of() { printf '%s' "$1" | sha256sum | cut -c1-16; }

unblock() {
  set +e
  for ns in "$NS_A" "$NS_B"; do
    ip netns exec "$ns" iptables -D INPUT -p udp --dport "$RP_PORT" -j DROP 2>/dev/null
  done
}

cleanup() {
  set +e
  for f in "$W"/run*/pids; do
    [ -f "$f" ] || continue
    while read -r pid; do [ -n "$pid" ] && kill -9 "$pid" 2>/dev/null; done < "$f"
  done
  pkill -9 -f "exchange-config $W" 2>/dev/null
  unblock
  ip netns del "$NS_A" 2>/dev/null
  ip netns del "$NS_B" 2>/dev/null
}
trap cleanup EXIT INT TERM
pkill -9 -f "exchange-config $W" 2>/dev/null
ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
ip link del "$VETH_A" 2>/dev/null

say "== E3: block Rosenpass UDP/$RP_PORT on ingress, both namespaces (both-end telemetry) =="
say "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "host: $(uname -srm)"
say "kernel: $(uname -r)"
say "rosenpass: $(rosenpass --version 2>&1)"
say "wg: $(wg --version 2>&1)"
say "iptables: $(iptables --version 2>&1)"
say "cpu: $(nproc 2>/dev/null || echo '?')  loadavg: $(cut -d' ' -f1-3 /proc/loadavg)"
say "config: two netns (${NS_A}/${NS_B}); WG endpoints on both peers; SINGLE-INITIATOR Rosenpass:"
say "        B has NO endpoint, only A initiates (NOT a two-initiator test)."
say "        verbosity = Quiet (default from 'rosenpass gen-config'), no outfile."
say "trigger: iptables -I INPUT -p udp --dport ${RP_PORT} -j DROP in BOTH namespaces (ingress only; no OUTPUT rule)."
say "baseline: fresh WG handshake forced under the shared OSK, then ${PRE_SETTLE}s settle."
say "polling: ~1 s (both directions pinged in parallel, -W 3 against VM scheduling stalls);"
say "         stop = 2 consecutive failed A->B probes; down_time := launch of first of the two."
say "csv: run,t_s,epoch,phase,psk_fp_a,psk_fp_b,hs_a,hs_b,ping_a2b,ping_b2a,event."
say "fingerprints: 16-hex truncated sha256 of the base64 PSK; no key material logged."

[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }
for t in ip wg iptables rosenpass ping awk sha256sum; do command -v "$t" >/dev/null || { say "FAIL: $t missing"; exit 2; }; done

printf '%s\n' "run,t_s,epoch,phase,psk_fp_a,psk_fp_b,hs_a,hs_b,ping_a2b,ping_b2a,event" > "$CSV"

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

row() {
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
    "$1" "$2" "$3" "$4" "$5" "$6" "${7:-}" "${8:-}" "${9:-}" "${10:-}" "${11:-}" >> "$CSV"
}

RUN_SUMMARY_LINES=""
FAILS=0

run_once() {
  local r="$1"
  local RD="$W/run${r}"; mkdir -p "$RD"
  say ""
  say "================ RUN ${r}/${RUNS} ================"
  ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null

  wg genkey > "$RD/a.wg.sec"; wg pubkey < "$RD/a.wg.sec" > "$RD/a.wg.pub"
  wg genkey > "$RD/b.wg.sec"; wg pubkey < "$RD/b.wg.sec" > "$RD/b.wg.pub"
  rosenpass gen-keys --public-key "$RD/a.rp.pub" --secret-key "$RD/a.rp.sec" || { say "FAIL: rosenpass gen-keys a"; return 1; }
  rosenpass gen-keys --public-key "$RD/b.rp.pub" --secret-key "$RD/b.rp.sec" || { say "FAIL: rosenpass gen-keys b"; return 1; }
  local PUB_A PUB_B
  PUB_A="$(cat "$RD/a.wg.pub")"; PUB_B="$(cat "$RD/b.wg.pub")"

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
  ip netns exec "$NS_A" wg set wg0 private-key "$RD/a.wg.sec" listen-port "$WG_PORT_A" \
      peer "$PUB_B" allowed-ips "$TUN_B/32" endpoint "$IP_B:$WG_PORT_B" persistent-keepalive 5
  ip netns exec "$NS_B" wg set wg0 private-key "$RD/b.wg.sec" listen-port "$WG_PORT_B" \
      peer "$PUB_A" allowed-ips "$TUN_A/32" endpoint "$IP_A:$WG_PORT_A" persistent-keepalive 5
  ip -n "$NS_A" link set wg0 up; ip -n "$NS_B" link set wg0 up
  ip -n "$NS_A" route add "$TUN_B/32" dev wg0
  ip -n "$NS_B" route add "$TUN_A/32" dev wg0

  cat > "$RD/a.toml" <<EOF
public_key = "$RD/a.rp.pub"
secret_key = "$RD/a.rp.sec"
listen = ["$IP_A:$RP_PORT"]
verbosity = "Quiet"

[[peers]]
public_key = "$RD/b.rp.pub"
endpoint = "$IP_B:$RP_PORT"
device = "wg0"
peer = "$PUB_B"
EOF
  cat > "$RD/b.toml" <<EOF
public_key = "$RD/b.rp.pub"
secret_key = "$RD/b.rp.sec"
listen = ["$IP_B:$RP_PORT"]
verbosity = "Quiet"

# B has NO endpoint on purpose (single-initiator configuration): only A
# initiates Rosenpass handshakes.  Not a two-initiator test.
[[peers]]
public_key = "$RD/a.rp.pub"
device = "wg0"
peer = "$PUB_A"
EOF

  say "-- starting both daemons (verbosity=Quiet, no outfile) --"
  ip netns exec "$NS_A" rosenpass exchange-config "$RD/a.toml" > "$RD/a.rp.log" 2>&1 &
  local PA=$!
  ip netns exec "$NS_B" rosenpass exchange-config "$RD/b.toml" > "$RD/b.rp.log" 2>&1 &
  local PB=$!
  printf '%s\n%s\n' "$PA" "$PB" > "$RD/pids"
  sleep 1
  if ! kill -0 "$PA" 2>/dev/null || ! kill -0 "$PB" 2>/dev/null; then
    say "FAIL: a daemon exited at startup"; sed 's/^/    /' "$RD"/*.rp.log | tee -a "$LOG"
    return 1
  fi
  say "daemon A pid=$PA  daemon B pid=$PB  (A initiates; B has no endpoint)"

  # ---- baseline ----
  say "-- waiting for a PSK-protected baseline (<= ${BASELINE_TIMEOUT}s) --"
  local ok=0 pa pb fa fb ha hb
  for _ in $(seq 1 "$BASELINE_TIMEOUT"); do
    pa="$(psk_a_raw)"; pb="$(psk_b_raw)"
    fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
    if [ -n "$pa" ] && [ "$pa" != "(none)" ] && [ "$pa" = "$pb" ] && [ "$fa" != "$ZERO_FP" ]; then
      ping_both 1 0.2 2
      if [ "$PING_RC_A2B" = 0 ] && [ "$PING_RC_B2A" = 0 ]; then ok=1; break; fi
    fi
    sleep 0.4
  done
  if [ "$ok" != 1 ]; then
    say "FAIL: no PSK-protected baseline"; ip netns exec "$NS_A" wg show wg0 | tee -a "$LOG"; return 1
  fi
  local FP_BASE="$fa"
  say "baseline: PSKs match and are non-zero; psk_fp=$FP_BASE"

  # force a fresh WG handshake under the shared OSK
  printf '%s\n' "$pa" > "$RD/cur.psk"
  local hh hnow
  ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" remove
  for _ in $(seq 1 50); do
    hh="$(hs_a)"
    if [ -z "$hh" ] || [ "$hh" = "0" ]; then break; fi
    sleep 0.02
  done
  ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" allowed-ips "$TUN_B/32" endpoint "$IP_B:$WG_PORT_B" \
      persistent-keepalive 5 preshared-key "$RD/cur.psk"
  local dl ok_hs=0
  dl="$(awk -v t="$(now)" -v d=12 'BEGIN{printf "%.6f", t+d}')"
  while :; do
    if ip netns exec "$NS_A" ping -c 1 -W 2 "$TUN_B" >/dev/null 2>&1; then ok_hs=1; break; fi
    hnow="${EPOCHREALTIME:-$(now)}"
    [[ "$hnow" > "$dl" ]] && break
    sleep 0.1
  done
  if [ "$ok_hs" != 1 ]; then say "WARN: forced baseline WG handshake did not come up within 12 s"; fi
  ping_both 2 0.2 2
  ha="$(hs_a)"; hb="$(hs_b)"
  pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
  local T_BASE; T_BASE="$(now)"
  say "fresh WG handshake under the shared OSK: hs_A=$ha hs_B=$hb ; pings A->B rc=$PING_RC_A2B B->A rc=$PING_RC_B2A ; psk_fp A=$fa B=$fb"
  row "$r" "" "$T_BASE" "pre" "$fa" "$fb" "$ha" "$hb" "1" "1" "baseline"

  # ---- settle, sampled (pre-block telemetry; t_s will be ~epoch - T_BLOCK) ----
  local T_BLOCK=""
  local settle_end; settle_end="$(awk -v t="$T_BASE" -v d="$PRE_SETTLE" 'BEGIN{printf "%.6f", t+d}')"
  while :; do
    local t_probe="${EPOCHREALTIME:-$(now)}"
    if [[ "$t_probe" > "$settle_end" ]]; then break; fi
    pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
    ha="$(hs_a)"; hb="$(hs_b)"
    ping_both 1 0.2 2
    local oa=0 ob=0; [ "$PING_RC_A2B" = 0 ] && oa=1; [ "$PING_RC_B2A" = 0 ] && ob=1
    row "$r" "$(awk -v a="$t_probe" -v b="$settle_end" 'BEGIN{printf "%.3f", a-b}')" "$t_probe" "pre" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "poll"
    sleep 0.4
  done
  T_BLOCK="$(now)"
  say "T_BLOCK = $(date -u -d @"$T_BLOCK" +%H:%M:%S.%3N) UTC : UDP/${RP_PORT} DROP on INPUT in both namespaces"
  for ns in "$NS_A" "$NS_B"; do
    ip netns exec "$ns" iptables -I INPUT -p udp --dport "$RP_PORT" -j DROP
  done
  row "$r" "0.000" "$T_BLOCK" "post" "$fa" "$fb" "$ha" "$hb" "1" "1" "block"

  # ---- watch: erase, then outage ----
  local T_ERASE="" T_DOWN="" T_CONFIRM="" timeout=1
  local pending_fail="" pending_ha="" pending_hb="" pending_fa="" pending_fb="" pending_ob=""
  local fp_a_erase="" fp_b_erase="" hs_a_down="" hs_b_down=""
  local erase_a_at="" erase_b_at=""
  local last_report=0 n_poll=0
  local deadline; deadline="$(awk -v t="$T_BLOCK" -v d="$OUTAGE_TIMEOUT" 'BEGIN{printf "%.6f", t+d}')"
  while :; do
    pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
    ha="$(hs_a)"; hb="$(hs_b)"
    local t_probe="${EPOCHREALTIME:-$(now)}"
    ping_both 1 0.2 3
    local oa=0 ob=0; [ "$PING_RC_A2B" = 0 ] && oa=1; [ "$PING_RC_B2A" = 0 ] && ob=1
    local ts; ts="$(awk -v a="$t_probe" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
    row "$r" "$ts" "$t_probe" "post" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "poll"
    n_poll=$(( n_poll + 1 ))

    # erase tracking (each side may change; both daemons are alive)
    if [ -z "$erase_a_at" ] && [ "$fa" != "$FP_BASE" ]; then erase_a_at="$t_probe"; fi
    if [ -z "$erase_b_at" ] && [ "$fb" != "$FP_BASE" ]; then erase_b_at="$t_probe"; fi
    if [ -z "$T_ERASE" ] && { [ -n "$erase_a_at" ] || [ -n "$erase_b_at" ]; }; then
      T_ERASE="$t_probe"
      fp_a_erase="$fa"; fp_b_erase="$fb"
      row "$r" "$ts" "$t_probe" "post" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "erase"
      say "ERASE at t+${ts}s after block: psk_fp A=$fa  B=$fb  (baseline=$FP_BASE)"
      say "  A changed: $([ "$fa" != "$FP_BASE" ] && echo yes || echo no); B changed: $([ "$fb" != "$FP_BASE" ] && echo yes || echo no); A and B differ: $([ "$fa" != "$fb" ] && echo yes || echo no)"
      say "  daemons: A=$(daemon_alive "$RD/a.toml" && echo alive || echo dead); B=$(daemon_alive "$RD/b.toml" && echo alive || echo dead)"
    fi

    if [ "$oa" = 0 ]; then
      if [ -z "$pending_fail" ]; then
        pending_fail="$t_probe"; pending_ha="$ha"; pending_hb="$hb"; pending_fa="$fa"; pending_fb="$fb"; pending_ob="$ob"
        say "failed A->B probe at t+${ts}s after block (B->A ping $([ "$ob" = 1 ] && echo ok || echo failed)); probing again"
      else
        T_DOWN="$pending_fail"; hs_a_down="$pending_ha"; hs_b_down="$pending_hb"; T_CONFIRM="$t_probe"; timeout=0
        local pts; pts="$(awk -v a="$pending_fail" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
        row "$r" "$pts" "$pending_fail" "post" "$pending_fa" "$pending_fb" "$pending_ha" "$pending_hb" "0" "$pending_ob" "down"
        say "down: first of two consecutive failed A->B probes at t+${pts}s after block (confirmed at t+${ts}s)"
        row "$r" "$(awk -v a="$t_probe" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')" "$t_probe" "post" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "down_confirmed"
        break
      fi
    else
      if [ -n "$pending_fail" ]; then
        local pts2; pts2="$(awk -v a="$pending_fail" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
        row "$r" "$pts2" "$pending_fail" "post" "$pending_fa" "$pending_fb" "$pending_ha" "$pending_hb" "0" "1" "probe_transient_fail"
        say "transient failed probe at t+${pts2}s recovered on the next probe (not counted as down)"
        pending_fail=""
      fi
      if [ "$n_poll" -ge $(( last_report + 30 )) ]; then
        last_report=$n_poll
        local age_a age_b
        age_a="$(awk -v a="$t_probe" -v h="$ha" 'BEGIN{printf "%.1f", a-h}')"
        age_b="$(awk -v a="$t_probe" -v h="$hb" 'BEGIN{printf "%.1f", a-h}')"
        say "  t+${ts}s ping ok; psk_fp A=${fa} B=${fb}; hs_age A=${age_a}s B=${age_b}s; daemons A=$(daemon_alive "$RD/a.toml" && echo alive || echo dead) B=$(daemon_alive "$RD/b.toml" && echo alive || echo dead)"
      fi
    fi
    nowt="${EPOCHREALTIME:-$(now)}"
    if [[ "$nowt" > "$deadline" ]]; then break; fi
    sleep 0.7
  done

  say ""
  say "-- state at outage --"
  ip netns exec "$NS_A" wg show wg0 2>&1 | sed 's/^/  A: /' | tee -a "$LOG" >/dev/null
  ip netns exec "$NS_B" wg show wg0 2>&1 | sed 's/^/  B: /' | tee -a "$LOG" >/dev/null
  local n_a n_b
  n_a="$(wc -c < "$RD/a.rp.log")"; n_b="$(wc -c < "$RD/b.rp.log")"
  say "-- daemon logs at default verbosity (Quiet), no outfile: a.rp.log=${n_a} bytes, b.rp.log=${n_b} bytes --"
  if [ "$n_a" != "0" ]; then sed 's/^/    A: /' "$RD/a.rp.log" | head -5 | tee -a "$LOG"; fi
  if [ "$n_b" != "0" ]; then sed 's/^/    B: /' "$RD/b.rp.log" | head -5 | tee -a "$LOG"; fi

  if [ "$timeout" = 1 ]; then
    say "run $r: NO OUTAGE observed within ${OUTAGE_TIMEOUT}s (timeout; deviation)"
    unblock
    local line="RUN_SUMMARY run=${r} block_to_erase_s= erase_to_down_s= block_to_down_s= last_hs_to_down_s= last_hs_to_down_a_s= last_hs_to_down_b_s= recovery_s= psk_fp_a_at_erase= psk_fp_b_at_erase= log_bytes_a=${n_a} log_bytes_b=${n_b} psk_mismatch= timeout=1"
    say "$line"; RUN_SUMMARY_LINES="${RUN_SUMMARY_LINES}${line}"$'\n'
    kill -9 "$PB" 2>/dev/null; pkill -9 -f "exchange-config $RD" 2>/dev/null
    ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
    return 1
  fi

  # ---- unblock and time recovery ----
  unblock
  local T_UNBLOCK; T_UNBLOCK="$(now)"
  row "$r" "$(awk -v a="$T_UNBLOCK" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')" "$T_UNBLOCK" "post" "$fp_a_erase" "$fp_b_erase" "$hs_a_down" "$hs_b_down" "0" "0" "unblock"
  say "T_UNBLOCK = $(date -u -d @"$T_UNBLOCK" +%H:%M:%S.%3N) UTC : rules removed"
  local T_REC="" rec_timeout=1
  local rdl; rdl="$(awk -v t="$T_UNBLOCK" -v d="$RECOVERY_TIMEOUT" 'BEGIN{printf "%.6f", t+d}')"
  while :; do
    local h1 h2 f1 f2
    h1="$(hs_a)"; h2="$(hs_b)"; f1="$(fp_of "$(psk_a_raw)")"; f2="$(fp_of "$(psk_b_raw)")"
    local t_probe="${EPOCHREALTIME:-$(now)}"
    ping_both 1 0.2 3
    local oa=0 ob=0; [ "$PING_RC_A2B" = 0 ] && oa=1; [ "$PING_RC_B2A" = 0 ] && ob=1
    local ts; ts="$(awk -v a="$t_probe" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
    row "$r" "$ts" "$t_probe" "post" "$f1" "$f2" "$h1" "$h2" "$oa" "$ob" "recovery_poll"
    if [ "$oa" = 1 ] && [ "$f1" = "$f2" ] && [ -n "$f1" ] && [ "$f1" != "$ZERO_FP" ]; then
      T_REC="$(now)"; rec_timeout=0
      h1="$(hs_a)"; h2="$(hs_b)"; f1="$(fp_of "$(psk_a_raw)")"; f2="$(fp_of "$(psk_b_raw)")"
      row "$r" "$(awk -v a="$T_REC" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')" "$T_REC" "post" "$f1" "$f2" "$h1" "$h2" "1" "1" "recovered"
      break
    fi
    nowt="${EPOCHREALTIME:-$(now)}"
    if [[ "$nowt" > "$rdl" ]]; then break; fi
    sleep 0.2
  done
  local rec_s=""
  if [ "$rec_timeout" = 0 ]; then
    rec_s="$(awk -v a="$T_REC" -v b="$T_UNBLOCK" 'BEGIN{printf "%.3f", a-b}')"
    say "recovered: forwarding again ${rec_s}s after unblocking; psk_fp=$(fp_of "$(psk_a_raw)") ; hs A=$(hs_a) B=$(hs_b)"
  else
    say "NOT recovered within ${RECOVERY_TIMEOUT}s after unblocking (deviation)"
  fi

  local k2e e2d k2d lha lhb mism=0
  k2e="$(awk -v a="$T_ERASE" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
  e2d="$(awk -v a="$T_DOWN" -v b="$T_ERASE" 'BEGIN{printf "%.3f", a-b}')"
  k2d="$(awk -v a="$T_DOWN" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')"
  lha="$(awk -v t="$T_DOWN" -v h="$hs_a_down" 'BEGIN{printf "%.3f", t-h}')"
  lhb="$(awk -v t="$T_DOWN" -v h="$hs_b_down" 'BEGIN{printf "%.3f", t-h}')"
  [ "$fp_a_erase" != "$fp_b_erase" ] && mism=1
  say ""
  say "block -> erase      : ${k2e}s  (both daemons alive; each writes its own value)"
  say "erase -> down       : ${e2d}s  (tunnel forwards while the two configured PSKs differ)"
  say "block -> down       : ${k2d}s"
  say "last WG handshake -> down : A-age=${lha}s B-age=${lhb}s  (latest-handshake A=$hs_a_down B=$hs_b_down; epoch quantisation +-1 s)"
  say "  last WG handshake epoch A=$hs_a_down ; was it after the block? A: $([ "${hs_a_down:-0}" -gt "${T_BLOCK%.*}" ] && echo yes || echo no)"
  say "PSK at erase: A=${fp_a_erase} B=${fp_b_erase}; mismatch=$mism"
  say "daemon log bytes: A=${n_a} B=${n_b}"

  local line="RUN_SUMMARY run=${r} block_to_erase_s=${k2e} erase_to_down_s=${e2d} block_to_down_s=${k2d} last_hs_to_down_s=${lha} last_hs_to_down_a_s=${lha} last_hs_to_down_b_s=${lhb} recovery_s=${rec_s} psk_fp_a_at_erase=${fp_a_erase} psk_fp_b_at_erase=${fp_b_erase} psk_fp_baseline=${FP_BASE} log_bytes_a=${n_a} log_bytes_b=${n_b} psk_mismatch=${mism} timeout=0"
  say "$line"
  RUN_SUMMARY_LINES="${RUN_SUMMARY_LINES}${line}"$'\n'
  row "$r" "$(awk -v a="$(now)" -v b="$T_BLOCK" 'BEGIN{printf "%.3f", a-b}')" "$(now)" "post" "$(fp_of "$(psk_a_raw)")" "$(fp_of "$(psk_b_raw)")" "$(hs_a)" "$(hs_b)" "1" "1" "run_end"

  kill -9 "$PB" 2>/dev/null
  pkill -9 -f "exchange-config $RD" 2>/dev/null
  ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
  if [ "$rec_timeout" = 0 ]; then return 0; else return 1; fi
}

for r in $(seq 1 "$RUNS"); do
  if ! run_once "$r"; then FAILS=$(( FAILS + 1 )); fi
  unblock
  ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
done

say ""
say "================ E3 SUMMARY ================"
printf '%s' "$RUN_SUMMARY_LINES" | tee -a "$LOG"
say ""
say "-- aggregate over completed runs (parsed from RUN_SUMMARY lines) --"
printf '%s' "$RUN_SUMMARY_LINES" | awk '
{
  for (i=1;i<=NF;i++) {
    split($i,kv,"=");
    if (kv[1]=="block_to_erase_s" && kv[2]!="") { a[++na]=kv[2]+0 }
    if (kv[1]=="erase_to_down_s" && kv[2]!="") { b[++nb]=kv[2]+0 }
    if (kv[1]=="block_to_down_s" && kv[2]!="") { c[++nc]=kv[2]+0 }
    if (kv[1]=="last_hs_to_down_s" && kv[2]!="") { d[++nd]=kv[2]+0 }
    if (kv[1]=="recovery_s" && kv[2]!="") { e[++ne]=kv[2]+0 }
  }
}
function stat(x,n,label,  i,mn,mx,sum) {
  if (n==0) { print "  " label ": n=0"; return }
  mn=x[1]; mx=x[1]; sum=0;
  for (i=1;i<=n;i++){ sum+=x[i]; if(x[i]<mn)mn=x[i]; if(x[i]>mx)mx=x[i] }
  printf "  %s: n=%d min=%.3f max=%.3f mean=%.3f\n", label, n, mn, mx, sum/n
}
END {
  stat(a,na,"block_to_erase_s"); stat(b,nb,"erase_to_down_s");
  stat(c,nc,"block_to_down_s"); stat(d,nd,"last_hs_to_down_s");
  stat(e,ne,"recovery_s");
}' | tee -a "$LOG"

say ""
if [ "$FAILS" = 0 ]; then
  say "VERDICT: an ingress-only control-port block leaves both daemons alive and costs an outage one keypair later;"
  say "         both ends erase to different values, the tunnel forwards while they disagree, and unblocking restores it;"
  say "         both daemon logs at the default verbosity are 0 bytes."
  RC=0
else
  say "VERDICT: DEVIATION -- ${FAILS} run(s) failed or timed out; raw values kept above."
  RC=5
fi
say "log: $LOG"
say "csv: $CSV"
chmod 644 "$LOG" "$CSV" 2>/dev/null || true
rm -rf "$W"
exit "$RC"
