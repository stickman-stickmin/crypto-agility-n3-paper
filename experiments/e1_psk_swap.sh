#!/usr/bin/env bash
# =============================================================================
# E1 (v5): does a PSK write invalidate the installed WireGuard keypair?
#
# WHAT THIS MEASURES
#   Two WireGuard peers with a shared PSK exchange traffic.  At T0 we write a
#   PSK to ONE side only, which the other side does not share.  The prediction
#   is: the installed keypair survives the write, and the tunnel stops when that
#   keypair reaches WireGuard's 180 s rejection deadline (REJECT_AFTER_TIME).
#   Falsifiers kept visible: traffic stops at T0 (write expires keypair), or
#   traffic survives beyond ~190 s (something else holds the tunnel up).
#
#   We poll every ~0.5 s: ping A->B and B->A, both ends' latest-handshakes and
#   both ends' PSK fingerprints.  Stop = two consecutive failed A->B probes.
#   Timestamps bracket the stop: last successful probe launch (lo) and the
#   first failed probe launch (hi, which is the reported outage_s).
#   Then the shared PSK is restored on A only and recovery is timed.
#
#   Repeat 3 times with a FRESH topology/keys/PSKs each time.  Both ends are
#   observed throughout; the CSV keeps one row per side per poll.
#
# CONFIG: no Rosenpass daemon.  B has no endpoint (A is the WG initiator).
#
# REQUIREMENTS: root, ip, wg, ping, awk, sha256sum.
# USAGE:  sudo ./e1_psk_swap.sh [outdir]
# =============================================================================
set -uo pipefail
export LC_ALL=C

OUTDIR="${1:-./e1-out}"
RUNS="${E1_RUNS:-3}"
STOP_TIMEOUT="${E1_STOP_TIMEOUT:-245}"
RECOVERY_TIMEOUT="${E1_RECOVERY_TIMEOUT:-75}"
NS_A="e1-a"; NS_B="e1-b"
VETH_A="e1-va"; VETH_B="e1-vb"
IP_A="10.99.0.1"; IP_B="10.99.0.2"
TUN_A="10.99.1.1"; TUN_B="10.99.1.2"
PORT="51820"

mkdir -p "$OUTDIR"
W="$OUTDIR/work"; rm -rf "$W"; mkdir -p "$W"; umask 077
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="$OUTDIR/e1_${STAMP}.log"
CSV="$OUTDIR/e1_${STAMP}.csv"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }
now() { printf '%s\n' "${EPOCHREALTIME:-$(date +%s.%N)}"; }
fp_of() { printf '%s' "$1" | sha256sum | cut -c1-16; }
f3() { awk -v x="$1" 'BEGIN{printf "%.3f", x}'; }

cleanup() {
  set +e
  ip netns del "$NS_A" 2>/dev/null
  ip netns del "$NS_B" 2>/dev/null
}
trap cleanup EXIT INT TERM
ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
ip link del "$VETH_A" 2>/dev/null

say "== E1: PSK write on one side vs the installed keypair (both-end telemetry) =="
say "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "host: $(uname -srm)"
say "kernel: $(uname -r)"
say "wg: $(wg --version 2>&1)"
say "rosenpass: $(rosenpass --version 2>&1 || echo 'not installed (not used)')"
say "cpu: $(nproc 2>/dev/null || echo '?')  loadavg: $(cut -d' ' -f1-3 /proc/loadavg)"
say "config: two netns (${NS_A}/${NS_B}), one wg0 each, shared PSK, A has B's endpoint, B has no endpoint;"
say "        no daemon.  Each repeat rebuilds topology, keys and PSKs from scratch."
say "polling: ~0.5 s; stop = 2 consecutive failed A->B pings; stop_time := launch time of the first failed probe."
say "csv: run,t_s,epoch,side,latest_handshake,psk_fp,ping_ok,event ; t_s is relative to T0 (write on A);"
say "     side=A row ping_ok is the A->B probe, side=B row ping_ok is the B->A probe; stop uses A->B."
say "fingerprints: 16-hex truncated sha256 of the base64 PSK; no key material logged."

[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }
for t in ip wg ping awk sha256sum; do command -v "$t" >/dev/null || { say "FAIL: $t missing"; exit 2; }; done

printf '%s\n' "run,t_s,epoch,side,latest_handshake,psk_fp,ping_ok,event" > "$CSV"

hs_a() { ip netns exec "$NS_A" wg show wg0 latest-handshakes | awk '{print $2; exit}'; }
hs_b() { ip netns exec "$NS_B" wg show wg0 latest-handshakes | awk '{print $2; exit}'; }
psk_a_raw() { ip netns exec "$NS_A" wg show wg0 preshared-keys | awk '{print $2; exit}'; }
psk_b_raw() { ip netns exec "$NS_B" wg show wg0 preshared-keys | awk '{print $2; exit}'; }

PING_RC_A2B=0; PING_RC_B2A=0
ping_both() { # count interval timeout ; both directions in parallel
  local cnt="$1" iv="$2" wt="$3" oa="$W/ping_a2b.txt" ob="$W/ping_b2a.txt" p1 p2
  ip netns exec "$NS_A" ping -c "$cnt" -i "$iv" -W "$wt" "$TUN_B" > "$oa" 2>&1 & p1=$!
  ip netns exec "$NS_B" ping -c "$cnt" -i "$iv" -W "$wt" "$TUN_A" > "$ob" 2>&1 & p2=$!
  wait "$p1"; PING_RC_A2B=$?
  wait "$p2"; PING_RC_B2A=$?
}

# one CSV line: run, t_s, epoch, side, hs, psk_fp, ping_ok, event
row() {
  local run="$1" t_s="$2" epoch="$3" side="$4" hs="$5" pf="$6" pok="$7" ev="$8"
  printf '%s,%s,%s,%s,%s,%s,%s,%s\n' "$run" "$t_s" "$epoch" "$side" "${hs:-}" "${pf:-}" "$pok" "$ev" >> "$CSV"
}

RUN_SUMMARY_LINES=""
OUTAGE_VALUES=""

run_once() {
  local r="$1"
  local RD="$W/run${r}"; mkdir -p "$RD"
  say ""
  say "================ RUN ${r}/${RUNS} ================"
  ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null

  wg genkey > "$RD/a.key"; wg pubkey < "$RD/a.key" > "$RD/a.pub"
  wg genkey > "$RD/b.key"; wg pubkey < "$RD/b.key" > "$RD/b.pub"
  wg genkey > "$RD/shared.psk"
  wg genkey > "$RD/mismatch.psk"
  local PUB_A PUB_B FP_SHARED FP_MISMATCH
  PUB_A="$(cat "$RD/a.pub")"; PUB_B="$(cat "$RD/b.pub")"
  FP_SHARED="$(fp_of "$(cat "$RD/shared.psk")")"; FP_MISMATCH="$(fp_of "$(cat "$RD/mismatch.psk")")"
  say "run $r: keys/PSKs fresh; psk_shared_fp=$FP_SHARED psk_mismatch_fp=$FP_MISMATCH"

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
  ip netns exec "$NS_A" wg set wg0 private-key "$RD/a.key" listen-port "$PORT" \
      peer "$PUB_B" allowed-ips "$TUN_B/32" endpoint "$IP_B:$PORT" \
      persistent-keepalive 5 preshared-key "$RD/shared.psk"
  ip netns exec "$NS_B" wg set wg0 private-key "$RD/b.key" listen-port "$PORT" \
      peer "$PUB_A" allowed-ips "$TUN_A/32" \
      persistent-keepalive 5 preshared-key "$RD/shared.psk"
  ip -n "$NS_A" link set wg0 up; ip -n "$NS_B" link set wg0 up
  ip -n "$NS_A" route add "$TUN_B/32" dev wg0
  ip -n "$NS_B" route add "$TUN_A/32" dev wg0

  # -- wait for baseline handshake --
  local up=0 ha hb
  for _ in $(seq 1 150); do
    ha="$(hs_a)"; hb="$(hs_b)"
    if [ -n "$ha" ] && [ "$ha" != "0" ] && [ -n "$hb" ] && [ "$hb" != "0" ]; then
      ping_both 1 0.2 1
      if [ "$PING_RC_A2B" = 0 ] && [ "$PING_RC_B2A" = 0 ]; then up=1; break; fi
    fi
    sleep 0.2
  done
  if [ "$up" != 1 ]; then
    say "run $r FAIL: no baseline tunnel"
    row "$r" "" "" "-" "" "" "" "run_failed"
    return 1
  fi
  # baseline ping sequence (short; keeps T0 close to the keypair's birth).
  # Retry if a scheduling stall made a probe time out; the baseline must be up.
  local btry
  for btry in 1 2 3; do
    ping_both 3 0.2 2
    if [ "$PING_RC_A2B" = 0 ] && [ "$PING_RC_B2A" = 0 ]; then break; fi
    sleep 0.2
  done
  local T_BASE; T_BASE="$(now)"
  ha="$(hs_a)"; hb="$(hs_b)"
  local pa pb fp_a fp_b
  pa="$(psk_a_raw)"; pb="$(psk_b_raw)"
  fp_a="$(fp_of "$pa")"; fp_b="$(fp_of "$pb")"
  say "run $r baseline: tunnel forwards both ways (A->B rc=$PING_RC_A2B, B->A rc=$PING_RC_B2A)"
  say "  latest-handshakes: A=$ha B=$hb ; psk_fp A=$fp_a B=$fp_b"

  # -- T0: mismatched PSK to A only --
  local T0; T0="$(now)"
  ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" preshared-key "$RD/mismatch.psk"
  local T_WRITE_END; T_WRITE_END="$(now)"
  local pa2 pb2 fp_a2 fp_b2
  pa2="$(psk_a_raw)"; pb2="$(psk_b_raw)"
  fp_a2="$(fp_of "$pa2")"; fp_b2="$(fp_of "$pb2")"
  say "T0 = $(date -u -d @"$T0" +%H:%M:%S.%3N) UTC : wrote mismatched PSK to A only; psk_fp A=$fp_a2 (new) B=$fp_b2 (old)"
  say "  T0 - latest_handshake_A = $(awk -v t="$T0" -v h="$ha" 'BEGIN{printf "%.3f", t-h}') s ; T0 - latest_handshake_B = $(awk -v t="$T0" -v h="$hb" 'BEGIN{printf "%.3f", t-h}') s"
  # baseline rows (t_s relative to T0)
  row "$r" "$(awk -v a="$T_BASE" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$T_BASE" "A" "$ha" "$fp_a" "1" "baseline"
  row "$r" "$(awk -v a="$T_BASE" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$T_BASE" "B" "$hb" "$fp_b" "1" "baseline"
  row "$r" "$(awk -v a="$T_WRITE_END" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$T_WRITE_END" "A" "$ha" "$fp_a2" "1" "T0_write"
  row "$r" "$(awk -v a="$T_WRITE_END" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$T_WRITE_END" "B" "$hb" "$fp_b2" "1" "T0_write"

  # -- poll until 2 consecutive failed A->B probes --
  # A single failed probe can be a scheduling stall in the VM (measured sleep
  # overshoot up to ~2.6 s on this host), so only two CONSECUTIVE failures count
  # and the stop time is the launch time of the first of the two.
  local first_fail="" last_ok="" fail_count=0 T_CONFIRM="" timeout=1
  local pending_fail="" pending_ha="" pending_hb="" pending_fa="" pending_fb=""
  local deadline; deadline="$(awk -v t="$T0" -v d="$STOP_TIMEOUT" 'BEGIN{printf "%.6f", t+d}')"
  local t_probe epoch ha2 hb2 pa3 pb3 fa3 fb3 okA okB n_poll=0
  local last_report=0
  while :; do
    ha2="$(hs_a)"; hb2="$(hs_b)"; pa3="$(psk_a_raw)"; pb3="$(psk_b_raw)"
    fa3="$(fp_of "$pa3")"; fb3="$(fp_of "$pb3")"
    t_probe="${EPOCHREALTIME:-$(now)}"
    ping_both 1 0.2 3
    epoch="$t_probe"
    okA=0; [ "$PING_RC_A2B" = 0 ] && okA=1
    okB=0; [ "$PING_RC_B2A" = 0 ] && okB=1
    row "$r" "$(awk -v a="$epoch" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$epoch" "A" "$ha2" "$fa3" "$okA" "poll"
    row "$r" "$(awk -v a="$epoch" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$epoch" "B" "$hb2" "$fb3" "$okB" "poll"
    n_poll=$(( n_poll + 1 ))
    if [ "$okA" = 1 ]; then
      if [ -n "$pending_fail" ]; then
        # the earlier failure was transient (scheduling stall); keep it in the telemetry
        row "$r" "$(awk -v a="$pending_fail" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$pending_fail" "A" "$pending_ha" "$pending_fa" "0" "probe_transient_fail"
        row "$r" "$(awk -v a="$pending_fail" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$pending_fail" "B" "$pending_hb" "$pending_fb" "0" "probe_transient_fail"
        say "  transient failed probe at t+$(awk -v a="$pending_fail" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')s recovered on the next probe (not counted as stop)"
        pending_fail=""
      fi
      fail_count=0; last_ok="$epoch"
      if [ "$n_poll" -ge $(( last_report + 20 )) ]; then
        last_report=$n_poll
        say "  t+$(awk -v a="$epoch" -v b="$T0" 'BEGIN{printf "%.1f", a-b}')s ping A->B ok, B->A $([ "$okB" = 1 ] && echo ok || echo FAIL) ; hs_age A=$(awk -v a="$epoch" -v h="$ha2" 'BEGIN{printf "%.1f", a-h}')s B=$(awk -v a="$epoch" -v h="$hb2" 'BEGIN{printf "%.1f", a-h}')s"
      fi
    else
      if [ -z "$pending_fail" ]; then
        pending_fail="$epoch"; pending_ha="$ha2"; pending_hb="$hb2"; pending_fa="$fa3"; pending_fb="$fb3"
        fail_count=1
        say "  failed A->B probe at t+$(awk -v a="$epoch" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')s (A->B failed, B->A $([ "$okB" = 1 ] && echo ok || echo failed)); probing again"
      else
        fail_count=2
        first_fail="$pending_fail"
        row "$r" "$(awk -v a="$pending_fail" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$pending_fail" "A" "$pending_ha" "$pending_fa" "0" "stop_first_fail"
        row "$r" "$(awk -v a="$pending_fail" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$pending_fail" "B" "$pending_hb" "$pending_fb" "0" "stop_first_fail"
        T_CONFIRM="$epoch"; timeout=0
        row "$r" "$(awk -v a="$epoch" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$epoch" "A" "$ha2" "$fa3" "0" "stop_confirmed"
        row "$r" "$(awk -v a="$epoch" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$epoch" "B" "$hb2" "$fb3" "0" "stop_confirmed"
        break
      fi
    fi
    nowt="${EPOCHREALTIME:-$(now)}"
    if [[ "$nowt" > "$deadline" ]]; then break; fi
    sleep 0.4
  done

  if [ "$timeout" = 1 ]; then
    say "run $r: NO STOP within ${STOP_TIMEOUT}s after the write (deviation)"
    row "$r" "$(awk -v a="${EPOCHREALTIME:-$(now)}" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "${EPOCHREALTIME:-$(now)}" "A" "$(hs_a)" "$(fp_of "$(psk_a_raw)")" "1" "no_stop"
    # still restore the shared value
    ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" preshared-key "$RD/shared.psk"
    local line="RUN_SUMMARY run=${r} outage_s= outage_lo_s= outage_hi_s= last_hs_age_a_s= last_hs_age_b_s= t0_minus_hs_a_s= t0_minus_hs_b_s= recovery_s= psk_fp_shared=${FP_SHARED} psk_fp_mismatch=${FP_MISMATCH} psk_fp_a_at_stop=${fa3} psk_fp_b_at_stop=${fb3} timeout=1"
    say "$line"; RUN_SUMMARY_LINES="${RUN_SUMMARY_LINES}${line}"$'\n'
    return 1
  fi

  local outage outage_lo outage_hi age_a age_b t0_hs_a t0_hs_b
  outage="$(awk -v a="$first_fail" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')"
  outage_lo="$(awk -v a="$last_ok" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')"
  outage_hi="$(awk -v a="$T_CONFIRM" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')"
  # hs values at first failure were written into the CSV event row; recompute ages from the probe values
  local ha_f hb_f fa_f fb_f
  ha_f="$(awk -F, -v r="$r" '$1==r && $8=="stop_first_fail" && $4=="A"{print $5; exit}' "$CSV")"
  hb_f="$(awk -F, -v r="$r" '$1==r && $8=="stop_first_fail" && $4=="B"{print $5; exit}' "$CSV")"
  fa_f="$(awk -F, -v r="$r" '$1==r && $8=="stop_first_fail" && $4=="A"{print $6; exit}' "$CSV")"
  fb_f="$(awk -F, -v r="$r" '$1==r && $8=="stop_first_fail" && $4=="B"{print $6; exit}' "$CSV")"
  age_a="$(awk -v t="$first_fail" -v h="$ha_f" 'BEGIN{printf "%.3f", t-h}')"
  age_b="$(awk -v t="$first_fail" -v h="$hb_f" 'BEGIN{printf "%.3f", t-h}')"
  t0_hs_a="$(awk -v t="$T0" -v h="$ha_f" 'BEGIN{printf "%.3f", t-h}')"
  t0_hs_b="$(awk -v t="$T0" -v h="$hb_f" 'BEGIN{printf "%.3f", t-h}')"
  say "-- state at stop (first failed probe at t+${outage}s, confirmed at t+${outage_hi}s) --"
  say "  outage: lo=${outage_lo}s (last ok probe)  point=${outage}s (first failed probe)  hi=${outage_hi}s (confirmed)"
  say "  handshake ages at first failed probe: A=${age_a}s  B=${age_b}s  (latest-handshake A=$ha_f B=$hb_f)"
  say "  PSK at stop: A=$fa_f (mismatch)  B=$fb_f (shared);  B unchanged: $([ "$fb_f" = "$FP_SHARED" ] && echo yes || echo NO); A changed: $([ "$fa_f" = "$FP_MISMATCH" ] && echo yes || echo NO)"
  say "  both ends' latest-handshakes: A=$ha_f B=$hb_f"
  ip netns exec "$NS_A" wg show wg0 | sed 's/^/  A: /' | tee -a "$LOG" >/dev/null
  ip netns exec "$NS_B" wg show wg0 | sed 's/^/  B: /' | tee -a "$LOG" >/dev/null

  # -- restore shared PSK on A and time recovery --
  local T_RESTORE T_REC="" rec_timeout=1
  T_RESTORE="$(now)"
  ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" preshared-key "$RD/shared.psk"
  local par pbr far fbr
  par="$(psk_a_raw)"; pbr="$(psk_b_raw)"; far="$(fp_of "$par")"; fbr="$(fp_of "$pbr")"
  row "$r" "$(awk -v a="$T_RESTORE" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$T_RESTORE" "A" "$(hs_a)" "$far" "1" "restore"
  row "$r" "$(awk -v a="$T_RESTORE" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$T_RESTORE" "B" "$(hs_b)" "$fbr" "1" "restore"
  say "T_RESTORE = $(date -u -d @"$T_RESTORE" +%H:%M:%S.%3N) UTC : shared PSK restored on A only (A=$far B=$fbr)"
  local rdl; rdl="$(awk -v t="$T_RESTORE" -v d="$RECOVERY_TIMEOUT" 'BEGIN{printf "%.6f", t+d}')"
  while :; do
    local h1 h2 f1 f2
    h1="$(hs_a)"; h2="$(hs_b)"; f1="$(fp_of "$(psk_a_raw)")"; f2="$(fp_of "$(psk_b_raw)")"
    t_probe="${EPOCHREALTIME:-$(now)}"
    ping_both 1 0.2 3
    okA=0; [ "$PING_RC_A2B" = 0 ] && okA=1
    okB=0; [ "$PING_RC_B2A" = 0 ] && okB=1
    row "$r" "$(awk -v a="$t_probe" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$t_probe" "A" "$h1" "$f1" "$okA" "recovery_poll"
    row "$r" "$(awk -v a="$t_probe" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$t_probe" "B" "$h2" "$f2" "$okB" "recovery_poll"
    if [ "$okA" = 1 ] && [ "$f1" = "$f2" ]; then
      T_REC="$(now)"; rec_timeout=0
      h1="$(hs_a)"; h2="$(hs_b)"; f1="$(fp_of "$(psk_a_raw)")"; f2="$(fp_of "$(psk_b_raw)")"
      row "$r" "$(awk -v a="$T_REC" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$T_REC" "A" "$h1" "$f1" "1" "recovered"
      row "$r" "$(awk -v a="$T_REC" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "$T_REC" "B" "$h2" "$f2" "1" "recovered"
      break
    fi
    nowt="${EPOCHREALTIME:-$(now)}"
    if [[ "$nowt" > "$rdl" ]]; then break; fi
    sleep 0.2
  done
  local rec_s=""
  if [ "$rec_timeout" = 0 ]; then
    rec_s="$(awk -v a="$T_REC" -v b="$T_RESTORE" 'BEGIN{printf "%.3f", a-b}')"
    say "recovered: tunnel forwards again ${rec_s}s after restoring the shared PSK on A (no change on B); hs A=$(hs_a) B=$(hs_b); psk_fp=$(fp_of "$(psk_a_raw)")"
  else
    say "NOT recovered within ${RECOVERY_TIMEOUT}s after restoring the PSK (deviation)"
  fi
  local line="RUN_SUMMARY run=${r} outage_s=${outage} outage_lo_s=${outage_lo} outage_hi_s=${outage_hi} last_hs_age_a_s=${age_a} last_hs_age_b_s=${age_b} t0_minus_hs_a_s=${t0_hs_a} t0_minus_hs_b_s=${t0_hs_b} recovery_s=${rec_s} psk_fp_shared=${FP_SHARED} psk_fp_mismatch=${FP_MISMATCH} psk_fp_a_at_stop=${fa_f} psk_fp_b_at_stop=${fb_f} timeout=0"
  say "$line"
  RUN_SUMMARY_LINES="${RUN_SUMMARY_LINES}${line}"$'\n'
  OUTAGE_VALUES="${OUTAGE_VALUES} ${outage}"
  row "$r" "$(awk -v a="${EPOCHREALTIME:-$(now)}" -v b="$T0" 'BEGIN{printf "%.3f", a-b}')" "${EPOCHREALTIME:-$(now)}" "-" "" "" "" "run_end"
  if [ "$rec_timeout" = 0 ]; then return 0; else return 1; fi
}

FAILS=0
for r in $(seq 1 "$RUNS"); do
  if ! run_once "$r"; then FAILS=$(( FAILS + 1 )); fi
  ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
done

say ""
say "================ E1 SUMMARY ================"
if [ -n "${OUTAGE_VALUES// /}" ]; then
  say "outage_s values:${OUTAGE_VALUES}"
  say "$(awk -v s="$OUTAGE_VALUES" 'BEGIN{
    n=split(s,a," "); for(i=1;i<=n;i++){v[i]=a[i]+0; sum+=v[i]; if(i==1||v[i]<mn) mn=v[i]; if(i==1||v[i]>mx) mx=v[i]}
    for(i=2;i<=n;i++){m=v[i]; for(j=i-1;j>=1 && v[j]>m;j--) v[j+1]=v[j]; v[j+1]=m}
    if(n%2) med=v[(n+1)/2]; else med=(v[n/2]+v[n/2+1])/2;
    printf "outage_s: n=%d min=%.3f max=%.3f mean=%.3f median=%.3f", n, mn, mx, sum/n, med }')"
fi
say "per-run lines:"
printf '%s' "$RUN_SUMMARY_LINES" | tee -a "$LOG"

# expected: outage in [175, 190] s (keypair rejection deadline after the write)
EXPECT_FAIL=0
for v in $OUTAGE_VALUES; do
  awk -v x="$v" 'BEGIN{exit !(x >= 175 && x <= 190)}' || EXPECT_FAIL=$(( EXPECT_FAIL + 1 ))
done
say ""
if [ "$FAILS" = 0 ] && [ "$EXPECT_FAIL" = 0 ]; then
  say "VERDICT: b -- data stopped at the keypair rejection deadline, not at the write; restoring the shared PSK recovered the tunnel."
  say "         The installed keypair survived the PSK write on A; the current PSK matched neither side's installed keypair until rekey."
  RC=0
else
  say "VERDICT: DEVIATION -- ${FAILS} run(s) had a failed step, ${EXPECT_FAIL} outage value(s) outside 175-190 s; raw values kept above."
  RC=5
fi
say "log: $LOG"
say "csv: $CSV"
chmod 644 "$LOG" "$CSV" 2>/dev/null || true
rm -rf "$W"
exit "$RC"
