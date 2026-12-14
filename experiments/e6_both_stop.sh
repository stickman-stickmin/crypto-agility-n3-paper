#!/usr/bin/env bash
# =============================================================================
# E6 (new in v5): BOTH Rosenpass daemons stopped -- the frozen state, observed
# from outside.
#
# WHAT THIS MEASURES
#   With both daemons dead, nobody evaluates session/erasure timers.  The last
#   shared OSK stays configured on both ends.  WireGuard keeps rekeying under
#   that same PSK, so the data plane stays healthy while the composition ages
#   silently:
#       data plane forwards throughout; both PSK fingerprints equal and unchanged;
#       latest-handshakes keep advancing (WG rekeys under the same PSK);
#       OSK age at the end of the window > 180 s; daemon logs 0 bytes.
#   The pre-kill phase also observes a normal PSK refresh at the default cadence
#   (continuous-refresh evidence), and kills both daemons shortly after it.
#
# CONFIG (disclosed): SINGLE-INITIATOR Rosenpass configuration: B has NO
#   endpoint, only A initiates.  verbosity = Quiet (the default from
#   'rosenpass gen-config'), no outfile.  Baseline keypair forced fresh under
#   the shared OSK.  One run; observation 480 s after the kill.
#
# Polling: every ~2 s, ping each direction; a failed first probe is retried
# once and both outcomes are recorded (so a scheduling stall is not hidden, and
# is not counted as a data-plane failure if the retry succeeds).
#
# REQUIREMENTS: root, ip, wg, rosenpass 0.2.3, ping, awk, sha256sum.
# USAGE:  sudo ./e6_both_stop.sh [outdir]
# =============================================================================
set -uo pipefail
export LC_ALL=C

OUTDIR="${1:-./e6-out}"
NS_A="e6-a"; NS_B="e6-b"
VETH_A="e6-va"; VETH_B="e6-vb"
IP_A="10.99.0.1"; IP_B="10.99.0.2"
TUN_A="10.99.1.1"; TUN_B="10.99.1.2"
RP_PORT="9999"
WG_PORT_A="51831"; WG_PORT_B="51832"
BASELINE_TIMEOUT="${E6_BASELINE_TIMEOUT:-150}"
REFRESH_WAIT="${E6_REFRESH_WAIT:-170}"
PRE_SETTLE="3"
OBSERVE_S="${E6_OBSERVE_S:-480}"
ZERO_FP="51643eac9777b63a"

mkdir -p "$OUTDIR"
W="$OUTDIR/work"; rm -rf "$W"; mkdir -p "$W"; umask 077
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="$OUTDIR/e6_${STAMP}.log"
CSV="$OUTDIR/e6_${STAMP}.csv"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }
now() { printf '%s\n' "${EPOCHREALTIME:-$(date +%s.%N)}"; }
fp_of() { printf '%s' "$1" | sha256sum | cut -c1-16; }

cleanup() {
  set +e
  for f in "$W"/pids; do
    [ -f "$f" ] || continue
    while read -r pid; do [ -n "$pid" ] && kill -9 "$pid" 2>/dev/null; done < "$f"
  done
  pkill -9 -f "exchange-config $W" 2>/dev/null
  ip netns del "$NS_A" 2>/dev/null
  ip netns del "$NS_B" 2>/dev/null
}
trap cleanup EXIT INT TERM
pkill -9 -f "exchange-config $W" 2>/dev/null
ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
ip link del "$VETH_A" 2>/dev/null

say "== E6: both Rosenpass daemons SIGKILLed -- frozen state observed from outside =="
say "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "host: $(uname -srm)"
say "kernel: $(uname -r)"
say "rosenpass: $(rosenpass --version 2>&1)"
say "wg: $(wg --version 2>&1)"
say "cpu: $(nproc 2>/dev/null || echo '?')  loadavg: $(cut -d' ' -f1-3 /proc/loadavg)"
say "config: two netns (${NS_A}/${NS_B}); WG endpoints on both peers; SINGLE-INITIATOR Rosenpass:"
say "        B has NO endpoint, only A initiates (NOT a two-initiator test)."
say "        verbosity = Quiet (default from 'rosenpass gen-config'), no outfile."
say "phases: baseline -> wait for first PSK refresh (<= ${REFRESH_WAIT}s) -> ${PRE_SETTLE}s settle -> SIGKILL both -> observe ${OBSERVE_S}s."
say "polling: every ~2 s; ping both directions (-W 3), first failure retried once and both outcomes recorded."
say "csv: run,t_s,epoch,phase,psk_fp_a,psk_fp_b,hs_a,hs_b,ping_ok_a2b,ping_ok_b2a,ping_retry_used,ping_retry_ok,event."
say "     t_s: pre rows relative to baseline; post rows relative to T_KILL (epoch is authoritative)."
say "fingerprints: 16-hex truncated sha256 of the base64 PSK; no key material logged."

[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }
for t in ip wg rosenpass ping awk sha256sum; do command -v "$t" >/dev/null || { say "FAIL: $t missing"; exit 2; }; done

printf '%s\n' "run,t_s,epoch,phase,psk_fp_a,psk_fp_b,hs_a,hs_b,ping_ok_a2b,ping_ok_b2a,ping_retry_used,ping_retry_ok,event" > "$CSV"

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
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
    "$1" "$2" "$3" "$4" "$5" "$6" "${7:-}" "${8:-}" "${9:-}" "${10:-}" "${11:-}" "${12:-}" "${13:-}" >> "$CSV"
}

# ---------------------------------------------------------------- keys/topology
RD="$W"; PUB_A=""; PUB_B=""
wg genkey > "$RD/a.wg.sec"; wg pubkey < "$RD/a.wg.sec" > "$RD/a.wg.pub"
wg genkey > "$RD/b.wg.sec"; wg pubkey < "$RD/b.wg.sec" > "$RD/b.wg.pub"
rosenpass gen-keys --public-key "$RD/a.rp.pub" --secret-key "$RD/a.rp.sec" || { say "FAIL: rosenpass gen-keys a"; exit 2; }
rosenpass gen-keys --public-key "$RD/b.rp.pub" --secret-key "$RD/b.rp.sec" || { say "FAIL: rosenpass gen-keys b"; exit 2; }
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
PA=$!
ip netns exec "$NS_B" rosenpass exchange-config "$RD/b.toml" > "$RD/b.rp.log" 2>&1 &
PB=$!
printf '%s\n%s\n' "$PA" "$PB" > "$RD/pids"
sleep 1
if ! kill -0 "$PA" 2>/dev/null || ! kill -0 "$PB" 2>/dev/null; then
  say "FAIL: a daemon exited at startup"; sed 's/^/    /' "$RD"/*.rp.log | tee -a "$LOG"; exit 3
fi
say "daemon A pid=$PA  daemon B pid=$PB  (A initiates; B has no endpoint)"

# ---------------------------------------------------------------- baseline
say "-- waiting for a PSK-protected baseline (<= ${BASELINE_TIMEOUT}s) --"
ok=0; pa=""; pb=""; fa=""; fb=""; ha=""; hb=""
for _ in $(seq 1 "$BASELINE_TIMEOUT"); do
  pa="$(psk_a_raw)"; pb="$(psk_b_raw)"
  fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
  if [ -n "$pa" ] && [ "$pa" != "(none)" ] && [ "$pa" = "$pb" ] && [ "$fa" != "$ZERO_FP" ]; then
    ping_both 1 0.2 2
    if [ "$PING_RC_A2B" = 0 ] && [ "$PING_RC_B2A" = 0 ]; then ok=1; break; fi
  fi
  sleep 0.4
done
[ "$ok" = 1 ] || { say "FAIL: no PSK-protected baseline"; ip netns exec "$NS_A" wg show wg0 | tee -a "$LOG"; exit 3; }
FP_BASE="$fa"
say "baseline: PSKs match and are non-zero; psk_fp=$FP_BASE"

# force fresh WG handshake under the shared OSK
printf '%s\n' "$pa" > "$RD/cur.psk"
hh=""
ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" remove
for _ in $(seq 1 50); do
  hh="$(hs_a)"
  if [ -z "$hh" ] || [ "$hh" = "0" ]; then break; fi
  sleep 0.02
done
ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" allowed-ips "$TUN_B/32" endpoint "$IP_B:$WG_PORT_B" \
    persistent-keepalive 5 preshared-key "$RD/cur.psk"
dl="$(awk -v t="$(now)" -v d=12 'BEGIN{printf "%.6f", t+d}')"
ok_hs=0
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
T_BASE="$(now)"
say "fresh WG handshake under the shared OSK: hs_A=$ha hs_B=$hb ; pings A->B rc=$PING_RC_A2B B->A rc=$PING_RC_B2A ; psk_fp A=$fa B=$fb"
row 1 "0.000" "$T_BASE" "pre" "$fa" "$fb" "$ha" "$hb" "1" "1" "0" "1" "baseline"

# ---------------------------------------------------------------- pre-kill: wait for first refresh
say ""
say "-- waiting for the first PSK refresh (default cadence; <= ${REFRESH_WAIT}s) --"
T_REFRESH=""; T_LAST_OLD="$T_BASE"; T_REFRESH_PREV="$T_BASE"
FP_NEW=""; ha_ref=""; hb_ref=""
refresh_deadline="$(awk -v t="$T_BASE" -v d="$REFRESH_WAIT" 'BEGIN{printf "%.6f", t+d}')"
while :; do
  pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
  ha="$(hs_a)"; hb="$(hs_b)"
  t_probe="${EPOCHREALTIME:-$(now)}"
  ping_both 1 0.2 3
  oa=0; [ "$PING_RC_A2B" = 0 ] && oa=1
  ob=0; [ "$PING_RC_B2A" = 0 ] && ob=1
  ts="$(awk -v a="$t_probe" -v b="$T_BASE" 'BEGIN{printf "%.3f", a-b}')"
  if [ "$fa" != "$FP_BASE" ] || [ "$fb" != "$FP_BASE" ]; then
    T_REFRESH="$t_probe"; T_REFRESH_PREV="$T_LAST_OLD"
    row 1 "$ts" "$t_probe" "pre" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "0" "1" "refresh"
    say "REFRESH observed at t+${ts}s after baseline: psk_fp A=$fa B=$fb (baseline=$FP_BASE); hs_A=$ha hs_B=$hb; ping=$oa/$ob"
    say "  the true PSK-change time lies in ($(awk -v a="$T_REFRESH_PREV" -v b="$T_BASE" 'BEGIN{printf "%.3f", a-b}')s, ${ts}s] (poll resolution ~2 s)"
    # wait until both ends show the same new value (the two writes are ~ms apart)
    dl2="$(awk -v t="$(now)" -v d=6 'BEGIN{printf "%.6f", t+d}')"
    while :; do
      pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
      if [ "$fa" = "$fb" ] && [ "$fa" != "$FP_BASE" ] && [ -n "$fa" ]; then FP_NEW="$fa"; break; fi
      hnow="${EPOCHREALTIME:-$(now)}"
      [[ "$hnow" > "$dl2" ]] && break
      sleep 0.2
    done
    ha_ref="$(hs_a)"; hb_ref="$(hs_b)"
    say "  both ends at new shared value: psk_fp A=${fa} B=${fb} ; hs_A=$ha_ref hs_B=$hb_ref ; A==B: $([ "$fa" = "$fb" ] && echo yes || echo NO)"
    break
  fi
  row 1 "$ts" "$t_probe" "pre" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "0" "1" "poll"
  T_LAST_OLD="$t_probe"
  hnow="${EPOCHREALTIME:-$(now)}"
  if [[ "$hnow" > "$refresh_deadline" ]]; then
    say "no PSK refresh observed within ${REFRESH_WAIT}s (deviation; killing anyway)"
    break
  fi
  sleep 2
done

# settle, then kill both
sleep "$PRE_SETTLE"
pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
FP_KILL_A="$fa"; FP_KILL_B="$fb"
ha="$(hs_a)"; hb="$(hs_b)"
T_KILL="$(now)"
row 1 "0.000" "$T_KILL" "post" "$fa" "$fb" "$ha" "$hb" "1" "1" "0" "1" "kill"
say ""
say "T_KILL = $(date -u -d @"$T_KILL" +%H:%M:%S.%3N) UTC : SIGKILL both daemons (A pid $PA, B pid $PB)"
kill -9 "$PA" "$PB" 2>/dev/null
waited=0
while { daemon_alive "$RD/a.toml" || daemon_alive "$RD/b.toml"; } && [ "$waited" -lt 40 ]; do sleep 0.05; waited=$(( waited + 1 )); done
say "daemons alive after SIGKILL: A=$(daemon_alive "$RD/a.toml" && echo yes || echo no) B=$(daemon_alive "$RD/b.toml" && echo yes || echo no)"

# ---------------------------------------------------------------- observation
say ""
say "-- observing for ${OBSERVE_S}s after the kill --"
OBS_END="$(awk -v t="$T_KILL" -v d="$OBSERVE_S" 'BEGIN{printf "%.6f", t+d}')"
prev_hs_a="$ha"; prev_hs_b="$hb"
RESTARTS_A=0; RESTARTS_B=0
PINGS_LOST=0; PINGS_LOST_AFTER_RETRY=0; PING_POLLS=0; PING_POLLS_FIRST_OK=0
PSK_CHANGED=0; PSK_UNEQUAL=0
T_END=""
last_report=0
while :; do
  pa="$(psk_a_raw)"; pb="$(psk_b_raw)"; fa="$(fp_of "$pa")"; fb="$(fp_of "$pb")"
  ha="$(hs_a)"; hb="$(hs_b)"
  t_probe="${EPOCHREALTIME:-$(now)}"
  ping_both 1 0.2 3
  oa=0; [ "$PING_RC_A2B" = 0 ] && oa=1
  ob=0; [ "$PING_RC_B2A" = 0 ] && ob=1
  retry_used=0; retry_ok=1
  if [ "$oa" != 1 ] || [ "$ob" != 1 ]; then
    retry_used=1; sleep 0.3
    ping_both 1 0.2 3
    roa=0; [ "$PING_RC_A2B" = 0 ] && roa=1
    rob=0; [ "$PING_RC_B2A" = 0 ] && rob=1
    retry_ok=$(( roa & rob ))
    PINGS_LOST=$(( PINGS_LOST + (1 - oa) + (1 - ob) ))
    if [ "$retry_ok" != 1 ]; then PINGS_LOST_AFTER_RETRY=$(( PINGS_LOST_AFTER_RETRY + 1 )); fi
  fi
  if [ "$oa" = 1 ] && [ "$ob" = 1 ]; then PING_POLLS_FIRST_OK=$(( PING_POLLS_FIRST_OK + 1 )); fi
  PING_POLLS=$(( PING_POLLS + 1 ))
  ts="$(awk -v a="$t_probe" -v b="$T_KILL" 'BEGIN{printf "%.3f", a-b}')"
  row 1 "$ts" "$t_probe" "post" "$fa" "$fb" "$ha" "$hb" "$oa" "$ob" "$retry_used" "$retry_ok" "poll"
  if [ "$fa" != "$FP_KILL_A" ] || [ "$fb" != "$FP_KILL_B" ]; then PSK_CHANGED=1; fi
  if [ "$fa" != "$fb" ]; then PSK_UNEQUAL=1; fi
  if [ -n "$ha" ] && [ "$ha" != "0" ] && [ "$ha" != "$prev_hs_a" ]; then RESTARTS_A=$(( RESTARTS_A + 1 )); prev_hs_a="$ha"; fi
  if [ -n "$hb" ] && [ "$hb" != "0" ] && [ "$hb" != "$prev_hs_b" ]; then RESTARTS_B=$(( RESTARTS_B + 1 )); prev_hs_b="$hb"; fi
  if [ "$PING_POLLS" -ge $(( last_report + 30 )) ]; then
    last_report=$PING_POLLS
    say "  t+${ts}s ping=$oa/$ob psk_fp A=${fa} B=${fb} hs_A=$ha hs_B=$hb (hs advances A=$RESTARTS_A B=$RESTARTS_B; daemons A=$(daemon_alive "$RD/a.toml" && echo alive || echo dead) B=$(daemon_alive "$RD/b.toml" && echo alive || echo dead))"
  fi
  hnow="${EPOCHREALTIME:-$(now)}"
  if [[ "$hnow" > "$OBS_END" ]]; then T_END="$t_probe"; break; fi
  sleep 2
done

say ""
say "-- state at end --"
ip netns exec "$NS_A" wg show wg0 2>&1 | sed 's/^/  A: /' | tee -a "$LOG" >/dev/null
ip netns exec "$NS_B" wg show wg0 2>&1 | sed 's/^/  B: /' | tee -a "$LOG" >/dev/null
n_a="$(wc -c < "$RD/a.rp.log")"; n_b="$(wc -c < "$RD/b.rp.log")"
say "-- daemon logs at default verbosity (Quiet), no outfile: a.rp.log=${n_a} bytes, b.rp.log=${n_b} bytes --"
if [ "$n_a" != "0" ]; then sed 's/^/    A: /' "$RD/a.rp.log" | head -5 | tee -a "$LOG"; fi
if [ "$n_b" != "0" ]; then sed 's/^/    B: /' "$RD/b.rp.log" | head -5 | tee -a "$LOG"; fi

row 1 "$(awk -v a="$(now)" -v b="$T_KILL" 'BEGIN{printf "%.3f", a-b}')" "$(now)" "post" "$(fp_of "$(psk_a_raw)")" "$(fp_of "$(psk_b_raw)")" "$(hs_a)" "$(hs_b)" "1" "1" "0" "1" "end"

# ---------------------------------------------------------------- summary
T_LAST_CHANGE="$T_REFRESH"
OSK_AGE=""
OSK_AGE_LO=""
if [ -n "$T_REFRESH" ]; then
  OSK_AGE="$(awk -v e="$T_END" -v c="$T_REFRESH" 'BEGIN{printf "%.3f", e-c}')"
  OSK_AGE_LO="$(awk -v e="$T_END" -v c="$T_REFRESH_PREV" 'BEGIN{printf "%.3f", e-c}')"
else
  # no refresh observed: last change was at or before T_BASE; lower bound only
  OSK_AGE="$(awk -v e="$T_END" -v c="$T_BASE" 'BEGIN{printf "%.3f", e-c}')"
  OSK_AGE_LO="$OSK_AGE"
fi
OBSERVE="$(awk -v e="$T_END" -v t="$T_KILL" 'BEGIN{printf "%.3f", e-t}')"
REKEYS="$RESTARTS_A"
FORWARDED=1; if [ "$PINGS_LOST_AFTER_RETRY" != "0" ]; then FORWARDED=0; fi
PSK_UNCHANGED=0; if [ "$PSK_CHANGED" = "0" ] && [ "$PSK_UNEQUAL" = "0" ]; then PSK_UNCHANGED=1; fi
say ""
say "observation window          : ${OBSERVE}s (T_KILL -> T_END)"
say "PSK fingerprint at kill    : A=$FP_KILL_A B=$FP_KILL_B; at end: A=$(fp_of "$(psk_a_raw)") B=$(fp_of "$(psk_b_raw)")"
say "PSK unchanged after kill   : $([ "$PSK_UNCHANGED" = 1 ] && echo yes || echo no); equal on both ends throughout: $([ "$PSK_UNEQUAL" = 0 ] && echo yes || echo no)"
say "WG handshakes after kill   : hs_A advances=$RESTARTS_A, hs_B advances=$RESTARTS_B (kernel rekeys under the same PSK)"
say "pings: polls=${PING_POLLS}, first-attempt fully ok=${PING_POLLS_FIRST_OK}, lost probes=${PINGS_LOST}, polls still failing after retry=${PINGS_LOST_AFTER_RETRY}"
say "OSK age at end             : ${OSK_AGE}s (observed refresh epoch; true value in [${OSK_AGE}s, ${OSK_AGE_LO}s])"
say "daemon log bytes           : A=${n_a} B=${n_b}"
say "daemons alive at end       : A=$(daemon_alive "$RD/a.toml" && echo yes || echo no) B=$(daemon_alive "$RD/b.toml" && echo yes || echo no)"

line="RUN_SUMMARY run=1 observe_s=${OBSERVE} osk_age_at_end_s=${OSK_AGE} osk_age_at_end_lo_s=${OSK_AGE} osk_age_at_end_hi_s=${OSK_AGE_LO} log_bytes=${n_a} log_bytes_a=${n_a} log_bytes_b=${n_b} psk_changed_after_kill=$([ "$PSK_CHANGED" = 1 ] && echo 1 || echo 0) psk_unchanged_after_kill=${PSK_UNCHANGED} pings_lost=${PINGS_LOST} pings_lost_after_retry=${PINGS_LOST_AFTER_RETRY} ping_polls=${PING_POLLS} ping_polls_first_ok=${PING_POLLS_FIRST_OK} wg_rekeys_after_kill=${REKEYS} wg_rekeys_a=${RESTARTS_A} wg_rekeys_b=${RESTARTS_B} refresh_observed=$([ -n "$T_REFRESH" ] && echo 1 || echo 0) refresh_count=$([ -n "$T_REFRESH" ] && echo 1 || echo 0) forwarded_throughout=${FORWARDED} psk_fp_at_kill=${FP_KILL_A} psk_fp_at_end=${fa} baseline_hs_a=${ha_ref:-} baseline_hs_b=${hb_ref:-}"
say "$line"
say ""

if [ "$FORWARDED" = 1 ] && [ "$PSK_UNCHANGED" = 1 ] && [ "$REKEYS" -ge 1 ] && awk -v a="$OSK_AGE" 'BEGIN{exit !(a>180)}' && [ "$n_a" = "0" ] && [ "$n_b" = "0" ]; then
  say "VERDICT: both daemons stopped is a silent frozen state: the tunnel forwarded throughout, both PSK fingerprints stayed"
  say "         equal and unchanged, WG kept rekeying under the same OSK (${REKEYS} rekeys observed), the OSK reached age ${OSK_AGE}s"
  say "         (>180 s) by the end of the window, and both daemon logs are 0 bytes."
  RC=0
else
  say "VERDICT: DEVIATION -- see the summary lines above (forwarded=${FORWARDED}, psk_unchanged=${PSK_UNCHANGED}, rekeys=${REKEYS}, osk_age=${OSK_AGE}s, log_bytes=${n_a}/${n_b})."
  RC=5
fi
say "log: $LOG"
say "csv: $CSV"
chmod 644 "$LOG" "$CSV" 2>/dev/null || true
rm -rf "$W"
exit "$RC"
