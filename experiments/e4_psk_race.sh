#!/usr/bin/env bash
# =============================================================================
# E4 (rewritten in v5): write the PSK while a WireGuard handshake is in flight.
#
# WHAT THIS MEASURES
#   Every write here goes to BOTH ends with the SAME new value; a write to one
#   end alone is a mismatch, not a race.  The in-flight window is widened with
#   tc netem (700 ms each way, ~1.4 s RTT).  An initiation is forced from a
#   chosen direction (remove + re-add that side's peer entry); T0 is the end of
#   that command, and the trial ends when the INITIATING side's
#   `latest-handshakes` changes.
#
#   The WireGuard initiation (InitHello) does not carry the PSK.  The responder
#   mixes the PSK when it creates RespHello (~+0.7 s) and the initiator mixes it
#   when it consumes RespHello (~+1.4 s).  Offsets relative to T0:
#     pre      +0.2 s  before the responder has received InitHello (~+0.7 s)
#     inflight +0.9 s  after the responder created RespHello under the old PSK,
#                      before the initiator consumes it (~+1.4 s)
#     post     +2.3 s  after the initiator completed (~+1.4 s) and after the
#                      responder installed (~+2.1 s)
#     baseline no write
#   Exactly these four conditions; directions A-initiates and B-initiates;
#   order randomised to avoid drift; a fresh PSK for every write trial.
#
# PER-TRIAL OBSERVATIONS
#   duration to the initiating side's latest-handshakes change; both ends'
#   latest-handshakes after the trial; whether the two ends' epochs disagree by
#   more than 2 s; a 3-ping sequence in EACH direction (half-open / silent AEAD
#   failure check); both ends' PSK fingerprints after the trial; pre-trial
#   tunnel check; whether the next retry was needed (duration > baseline median
#   + 2 s).  A failed ping or a handshake timeout is kept and reported, not
#   hidden.
#
# REPEATS: baseline 10 per direction, pre/inflight/post 5 per direction
#   (= 50 trials total, shuffled order).
#
# REQUIREMENTS: root, ip, wg, tc, awk, sha256sum.  (No Rosenpass daemon.)
# USAGE:  sudo ./e4_psk_race.sh [outdir]
# =============================================================================
set -uo pipefail
export LC_ALL=C

OUTDIR="${1:-./e4-out}"
NS_A="e4-a"; NS_B="e4-b"
VETH_A="e4-va"; VETH_B="e4-vb"
IP_A="10.99.0.1"; IP_B="10.99.0.2"
TUN_A="10.99.1.1"; TUN_B="10.99.1.2"
PORT_A="51831"; PORT_B="51832"
DELAY="700ms"
HS_TIMEOUT="${E4_HS_TIMEOUT:-40}"
RESP_TIMEOUT="${E4_RESP_TIMEOUT:-10}"
BASE_REPS="${E4_BASE_REPS:-10}"
OFFSET_REPS="${E4_OFFSET_REPS:-5}"
PING_COUNT="${E4_PING_COUNT:-3}"
OFF_PRE="0.2"; OFF_INFLIGHT="0.9"; OFF_POST="2.3"

mkdir -p "$OUTDIR"
W="$OUTDIR/work"; rm -rf "$W"; mkdir -p "$W"; umask 077
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="$OUTDIR/e4_${STAMP}.log"
CSV="$OUTDIR/e4_${STAMP}.csv"
TSV="$W/trials.tsv"
: > "$LOG"; : > "$TSV"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }
now() { printf '%s\n' "${EPOCHREALTIME:-$(date +%s.%N)}"; }
fp_of() { printf '%s' "$1" | sha256sum | cut -c1-16; }

cleanup() {
  set +e
  ip netns del "$NS_A" 2>/dev/null
  ip netns del "$NS_B" 2>/dev/null
}
trap cleanup EXIT INT TERM
ip netns del "$NS_A" 2>/dev/null; ip netns del "$NS_B" 2>/dev/null
ip link del "$VETH_A" 2>/dev/null

# ---------------------------------------------------------------- environment
say "== E4: PSK write racing an in-flight WireGuard handshake =="
say "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "host: $(uname -srm)"
say "kernel: $(uname -r)"
say "wg: $(wg --version 2>&1)"
say "rosenpass: $(rosenpass --version 2>&1 || echo 'not installed (not used)')"
say "cpu: $(nproc 2>/dev/null || echo '?')  loadavg: $(cut -d' ' -f1-3 /proc/loadavg)"
say "config: two netns (${NS_A}/${NS_B}), one wg0 each, both peers have endpoints;"
say "        tc netem ${DELAY} each way; both ends always written the same new PSK; no daemon."
say "notes: duration = T0 -> initiating side's latest-handshakes change;"
say "       T0 = immediately after the remove+re-add peer command that forces the initiation;"
say "       extra_retry = duration > (baseline median + 2 s); baseline n=${BASE_REPS}/direction;"
say "       pre/inflight/post n=${OFFSET_REPS}/direction; total $(( 2 * (BASE_REPS + 3 * OFFSET_REPS) )) trials, order shuffled."

[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }
for t in ip wg tc awk sha256sum; do command -v "$t" >/dev/null || { say "FAIL: $t missing"; exit 2; }; done

# ---------------------------------------------------------------- keys
wg genkey > "$W/a.sec"; wg pubkey < "$W/a.sec" > "$W/a.pub"
wg genkey > "$W/b.sec"; wg pubkey < "$W/b.sec" > "$W/b.pub"
PUB_A="$(cat "$W/a.pub")"; PUB_B="$(cat "$W/b.pub")"
N_WRITE=$(( 2 * 3 * OFFSET_REPS ))
for i in $(seq 0 "$N_WRITE"); do wg genkey > "$W/psk$(printf '%02d' "$i")"; done
CUR="$W/psk00"
PSK_FP_EXPECTED="$(fp_of "$(cat "$CUR")")"

# ---------------------------------------------------------------- topology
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

peer_a() { ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" allowed-ips "$TUN_B/32" \
    endpoint "$IP_B:$PORT_B" persistent-keepalive 5 preshared-key "$1"; }
peer_b() { ip netns exec "$NS_B" wg set wg0 peer "$PUB_A" allowed-ips "$TUN_A/32" \
    endpoint "$IP_A:$PORT_A" persistent-keepalive 5 preshared-key "$1"; }
set_psk() { peer_a "$1"; peer_b "$1"; }

peer_a "$CUR"; peer_b "$CUR"
ip -n "$NS_A" link set wg0 up; ip -n "$NS_B" link set wg0 up
ip -n "$NS_A" route add "$TUN_B/32" dev wg0
ip -n "$NS_B" route add "$TUN_A/32" dev wg0

hs_a() { ip netns exec "$NS_A" wg show wg0 latest-handshakes | awk '{print $2; exit}'; }
hs_b() { ip netns exec "$NS_B" wg show wg0 latest-handshakes | awk '{print $2; exit}'; }
hs_of() { case "$1" in A) hs_a;; B) hs_b;; esac; }
psk_a_raw() { ip netns exec "$NS_A" wg show wg0 preshared-keys | awk '{print $2; exit}'; }
psk_b_raw() { ip netns exec "$NS_B" wg show wg0 preshared-keys | awk '{print $2; exit}'; }

# ping_both COUNT INTERVAL TIMEOUT: both directions in parallel; sets globals
PING_RC_A2B=0; PING_RC_B2A=0; PING_RECV_A2B=0; PING_RECV_B2A=0
ping_both() {
  local cnt="$1" iv="$2" wt="$3" oa="$W/ping_a2b.txt" ob="$W/ping_b2a.txt" p1 p2 r
  ip netns exec "$NS_A" ping -c "$cnt" -i "$iv" -W "$wt" "$TUN_B" > "$oa" 2>&1 & p1=$!
  ip netns exec "$NS_B" ping -c "$cnt" -i "$iv" -W "$wt" "$TUN_A" > "$ob" 2>&1 & p2=$!
  wait "$p1"; PING_RC_A2B=$?
  wait "$p2"; PING_RC_B2A=$?
  r=$(sed -n 's/.*, \([0-9][0-9]*\) received.*/\1/p' "$oa" | tail -1); PING_RECV_A2B=${r:-0}
  r=$(sed -n 's/.*, \([0-9][0-9]*\) received.*/\1/p' "$ob" | tail -1); PING_RECV_B2A=${r:-0}
}

precheck_tunnel() {
  local ra rb
  ra="$(psk_a_raw)"; rb="$(psk_b_raw)"
  [ -n "$ra" ] && [ "$ra" != "(none)" ] && [ "$ra" = "$rb" ] || return 1
  ping_both 1 0.2 2
  [ "$PING_RC_A2B" = 0 ] && [ "$PING_RC_B2A" = 0 ] || return 1
  return 0
}

# force a fresh initiation from A under the current PSK and wait for both ends
recover_tunnel() {
  local f="$1" old t0 dl h nt old_resp
  peer_a "$f"; peer_b "$f"
  old="$(hs_a)"
  ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" remove
  peer_a "$f"
  t0="${EPOCHREALTIME:-$(now)}"
  dl="$(awk -v t="$t0" -v d=10 'BEGIN{printf "%.6f", t+d}')"
  while :; do
    h="$(hs_a)"; nt="${EPOCHREALTIME:-$(now)}"
    if [ -n "$h" ] && [ "$h" != "0" ] && [ "$h" != "$old" ]; then break; fi
    [[ "$nt" > "$dl" ]] && break
    sleep 0.05
  done
  old_resp="$(hs_b)"
  dl="$(awk -v t="${EPOCHREALTIME:-$(now)}" -v d=6 'BEGIN{printf "%.6f", t+d}')"
  while :; do
    h="$(hs_b)"; nt="${EPOCHREALTIME:-$(now)}"
    if [ -n "$h" ] && [ "$h" != "0" ] && [ "$h" != "$old_resp" ]; then break; fi
    [[ "$nt" > "$dl" ]] && break
    sleep 0.05
  done
  sleep 0.2
  precheck_tunnel
}

# ---------------------------------------------------------------- bring-up
say ""
say "-- bringing the tunnel up at the un-delayed path --"
up=0
for _ in $(seq 1 80); do
  ha="$(hs_a)"; hb="$(hs_b)"
  if [ -n "$ha" ] && [ "$ha" != "0" ] && [ -n "$hb" ] && [ "$hb" != "0" ]; then
    if precheck_tunnel; then up=1; break; fi
  fi
  sleep 0.25
done
[ "$up" = 1 ] || { say "FAIL: no baseline tunnel before netem"; ip netns exec "$NS_A" wg show wg0 | tee -a "$LOG"; exit 3; }
say "baseline (no netem): tunnel forwards both directions; psk fp=$(fp_of "$(psk_a_raw)")"

say "-- widening the in-flight window: tc netem $DELAY each way --"
ip netns exec "$NS_A" tc qdisc add dev "$VETH_A" root netem delay "$DELAY"
ip netns exec "$NS_B" tc qdisc add dev "$VETH_B" root netem delay "$DELAY"
ip netns exec "$NS_A" ping -c 3 -i 0.2 -W 3 -q "$IP_B" 2>&1 | tail -1 | tee -a "$LOG"
up_after=0
for _ in $(seq 1 5); do
  if precheck_tunnel; then up_after=1; break; fi
  sleep 0.5
done
[ "$up_after" = 1 ] || { say "FAIL: tunnel not forwarding after netem"; exit 3; }
say "tunnel forwards both directions at ~1.4 s RTT after netem"

# ---------------------------------------------------------------- trial list
{
  for d in A B; do
    for _ in $(seq 1 "$BASE_REPS"); do printf '%s baseline 0\n' "$d"; done
    for _ in $(seq 1 "$OFFSET_REPS"); do printf '%s pre %s\n' "$d" "$OFF_PRE"; done
    for _ in $(seq 1 "$OFFSET_REPS"); do printf '%s inflight %s\n' "$d" "$OFF_INFLIGHT"; done
    for _ in $(seq 1 "$OFFSET_REPS"); do printf '%s post %s\n' "$d" "$OFF_POST"; done
  done
} > "$W/order.txt"
shuf "$W/order.txt" > "$W/order_shuffled.txt"
N_TRIALS=$(wc -l < "$W/order_shuffled.txt")
say ""
say "-- trial order (shuffled; $N_TRIALS trials) --"
awk '{printf "  %s/%s", $1, $2} END{print ""}' "$W/order_shuffled.txt" | tee -a "$LOG"

declare -A REP
TRIAL=0; PSKI=0; ABORT=0

run_trial() {
  local idx="$1" dir="$2" off="$3" offs="$4" pskf="$5" rep="$6"
  local old_hs_a old_hs_b old_hs old_resp old_resp_hs resp_side
  local t0 t_hs nowt deadline h rh t_resp="" resp_delay="" timeout=0 wpid=""
  local pre_ok=0 notes="" wt0="" wt1="" write_time_s="" write_dur_s="" duration=""
  local ha hb hs_diff="" hs_ch_a=0 hs_ch_b=0
  local fa fb fp_a fp_b psk_match=0 exp_fp ping_cnt
  local ok_a2b=0 ok_b2a=0 fail_cnt=0

  old_hs_a="$(hs_a)"; old_hs_b="$(hs_b)"
  if precheck_tunnel; then
    pre_ok=1
  else
    if recover_tunnel "$CUR"; then notes="precheck_recovered"; else notes="precheck_failed"; fi
    old_hs_a="$(hs_a)"; old_hs_b="$(hs_b)"
  fi

  if [ "$dir" = A ]; then
    old_hs="$old_hs_a"; old_resp_hs="$old_hs_b"; resp_side="B"
    ip netns exec "$NS_A" wg set wg0 peer "$PUB_B" remove
    peer_a "$CUR"
  else
    old_hs="$old_hs_b"; old_resp_hs="$old_hs_a"; resp_side="A"
    ip netns exec "$NS_B" wg set wg0 peer "$PUB_A" remove
    peer_b "$CUR"
  fi
  t0="${EPOCHREALTIME:-$(now)}"

  rm -f "$W/write.times"
  if [ "$off" != "baseline" ]; then
    (
      sleep "$offs"
      local w0 w1
      w0="${EPOCHREALTIME:-$(now)}"
      peer_a "$pskf"; peer_b "$pskf"
      w1="${EPOCHREALTIME:-$(now)}"
      printf '%s %s\n' "$w0" "$w1" > "$W/write.times"
    ) 2>>"$W/stderr.log" &
    wpid=$!
  fi

  deadline="$(awk -v t="$t0" -v d="$HS_TIMEOUT" 'BEGIN{printf "%.6f", t+d}')"
  while :; do
    h="$(hs_of "$dir")"
    nowt="${EPOCHREALTIME:-$(now)}"
    if [ -n "$h" ] && [ "$h" != "0" ] && [ "$h" != "$old_hs" ]; then t_hs="$nowt"; break; fi
    if [[ "$nowt" > "$deadline" ]]; then timeout=1; break; fi
    sleep 0.02
  done
  if [ -n "$wpid" ]; then wait "$wpid"; fi

  if [ "$timeout" = 0 ]; then
    duration="$(awk -v a="$t0" -v b="$t_hs" 'BEGIN{printf "%.4f", b-a}')"
  fi
  if [ -f "$W/write.times" ]; then
    read -r wt0 wt1 < "$W/write.times" || true
    if [ -n "$wt0" ] && [ -n "$wt1" ]; then
      write_time_s="$(awk -v t0="$t0" -v w="$wt0" 'BEGIN{printf "%.4f", w-t0}')"
      write_dur_s="$(awk -v a="$wt0" -v b="$wt1" 'BEGIN{printf "%.4f", b-a}')"
    fi
  fi

  # wait for the responder's latest-handshakes to follow
  if [ "$timeout" = 0 ]; then
    deadline="$(awk -v t="${EPOCHREALTIME:-$(now)}" -v d="$RESP_TIMEOUT" 'BEGIN{printf "%.6f", t+d}')"
    while :; do
      rh="$(hs_of "$resp_side")"
      nowt="${EPOCHREALTIME:-$(now)}"
      if [ -n "$rh" ] && [ "$rh" != "0" ] && [ "$rh" != "$old_resp_hs" ]; then t_resp="$nowt"; break; fi
      [[ "$nowt" > "$deadline" ]] && break
      sleep 0.02
    done
    if [ -n "$t_resp" ]; then
      resp_delay="$(awk -v a="$t_hs" -v b="$t_resp" 'BEGIN{printf "%.3f", b-a}')"
    else
      notes="${notes:+$notes;}resp_hs_not_seen"
    fi
  fi
  sleep 0.10

  ha="$(hs_a)"; hb="$(hs_b)"
  if [ -n "$ha" ] && [ -n "$hb" ]; then
    hs_diff="$(awk -v a="$ha" -v b="$hb" 'BEGIN{d=a-b; if(d<0)d=-d; printf "%d", d}')"
  fi
  [ -n "$ha" ] && [ "$ha" != "0" ] && [ "$ha" != "$old_hs_a" ] && hs_ch_a=1
  [ -n "$hb" ] && [ "$hb" != "0" ] && [ "$hb" != "$old_hs_b" ] && hs_ch_b=1
  if [ -n "$hs_diff" ] && [ "$hs_diff" -gt 2 ]; then notes="${notes:+$notes;}hs_disagree_${hs_diff}s"; fi

  ping_cnt="$PING_COUNT"
  ping_both "$ping_cnt" 0.2 2
  [ "$PING_RC_A2B" = 0 ] && [ "$PING_RECV_A2B" = "$ping_cnt" ] && ok_a2b=1
  [ "$PING_RC_B2A" = 0 ] && [ "$PING_RECV_B2A" = "$ping_cnt" ] && ok_b2a=1
  fail_cnt=$(( ping_cnt - PING_RECV_A2B + ping_cnt - PING_RECV_B2A ))
  if [ "$ok_a2b" != 1 ] || [ "$ok_b2a" != 1 ]; then notes="${notes:+$notes;}ping_fail"; fi

  fa="$(psk_a_raw)"; fb="$(psk_b_raw)"
  fp_a="$(fp_of "$fa")"; fp_b="$(fp_of "$fb")"
  [ -n "$fa" ] && [ "$fa" != "(none)" ] && [ "$fa" = "$fb" ] && psk_match=1
  exp_fp="$(fp_of "$(cat "$pskf")")"
  if [ "$fp_a" != "$exp_fp" ] || [ "$fp_b" != "$exp_fp" ]; then notes="${notes:+$notes;}psk_unexpected"; fi

  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$idx" "$dir" "$off" "$offs" "$rep" "$write_time_s" "$write_dur_s" "$duration" \
    "$ha" "$hb" "$hs_diff" "$hs_ch_a" "$hs_ch_b" "$resp_delay" \
    "$ok_a2b" "$ok_b2a" "$PING_RECV_A2B" "$PING_RECV_B2A" "$fail_cnt" \
    "$fp_a" "$fp_b" "$psk_match" "$pre_ok" "$timeout" "$notes" >> "$TSV"

  local dur_txt="${duration:-TIMEOUT}"
  say "  trial $(printf '%02d' "$idx") $dir/$off rep=$rep: duration=${dur_txt}s write_at=${write_time_s:-n/a}s hs_a=${ha:-?} hs_b=${hb:-?} diff=${hs_diff:-?} resp_delay=${resp_delay:-?}s ping=${PING_RECV_A2B}/${PING_RECV_B2A}of${ping_cnt} pre=$pre_ok${notes:+ notes=$notes}"
}

say ""
say "-- trials --"
while read -r dir off offs; do
  TRIAL=$(( TRIAL + 1 ))
  if [ "$off" = "baseline" ]; then
    pskf="$CUR"
  else
    PSKI=$(( PSKI + 1 ))
    pskf="$W/psk$(printf '%02d' "$PSKI")"
  fi
  key="${dir}_${off}"
  rep=$(( ${REP[$key]:-0} + 1 )); REP[$key]=$rep
  run_trial "$TRIAL" "$dir" "$off" "$offs" "$pskf" "$rep"
  if [ "$off" != "baseline" ]; then CUR="$pskf"; fi
done < "$W/order_shuffled.txt"

# ---------------------------------------------------------------- post-process
say ""
say "-- post-processing: baseline median and extra-retry flag --"
awk -F'\t' '$3=="baseline" && $8!="" {print $8+0}' "$TSV" | sort -n > "$W/base_durs.txt"
BASE_N=$(wc -l < "$W/base_durs.txt")
BASE_MED="$(awk '{a[NR]=$1+0} END{ if(NR==0){print "nan"; exit} if(NR%2) printf "%.4f", a[(NR+1)/2]; else printf "%.4f", (a[NR/2]+a[NR/2+1])/2 }' "$W/base_durs.txt")"
THRESH="$(awk -v m="$BASE_MED" 'BEGIN{printf "%.4f", m+2.0}')"
say "baseline n=$BASE_N median=${BASE_MED}s  ->  extra_retry threshold = baseline median + 2.0 s = ${THRESH}s"

{
  printf '%s\n' "trial,direction,offset,offset_s,rep,write_time_s,write_dur_s,duration_s,hs_a,hs_b,hs_diff,hs_change_a,hs_change_b,resp_hs_delay_s,ping_ok_a2b,ping_ok_b2a,ping_a2b_recv,ping_b2a_recv,ping_fail_count,psk_fp_a,psk_fp_b,psk_match,precheck_ok,extra_retry,timeout,notes"
  awk -F'\t' -v th="$THRESH" '{
    d=$8; ex="";
    if (d != "") ex = (d+0 > th+0) ? 1 : 0;
    printf "%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n", \
      $1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22,$23,ex,$24,$25
  }' "$TSV"
} > "$CSV"

say ""
say "-- summary per (direction, offset) and per offset (both directions) --"
awk -F, '
NR==1 { next }
{
  d=$8; key=$2"|"$3; key2="*|"$3;
  if (d != "") { dur[key]=dur[key]" "d; dur[key2]=dur[key2]" "d }
  n[key]++; n[key2]++;
  if ($24=="1") { ex[key]++; ex[key2]++ }
  if ($15!=1 || $16!=1) { pf[key]++; pf[key2]++ }
  if ($25=="1") { to[key]++; to[key2]++ }
  if ($11!="" && $11+0>2) { hd[key]++; hd[key2]++ }
  if ($22!="1") { pm[key]++; pm[key2]++ }
  if ($23!="1") { pre[key]++; pre[key2]++ }
}
function med(s,   a,i,j,k,tmp,m) { sub(/^[ ]+/,"",s); k=split(s,a," "); if(k==0) return "nan"; for(i=1;i<=k;i++) tmp[i]=a[i]+0; for(i=2;i<=k;i++){m=tmp[i]; for(j=i-1;j>=1 && tmp[j]>m;j--) tmp[j+1]=tmp[j]; tmp[j+1]=m} if(k%2) return sprintf("%.3f",tmp[(k+1)/2]); return sprintf("%.3f",(tmp[k/2]+tmp[k/2+1])/2) }
function mn(s,  a,i,k,m) { sub(/^[ ]+/,"",s); k=split(s,a," "); if(k==0) return "nan"; m=a[1]+0; for(i=2;i<=k;i++) if(a[i]+0<m) m=a[i]+0; return sprintf("%.3f",m) }
function mx(s,  a,i,k,m) { sub(/^[ ]+/,"",s); k=split(s,a," "); if(k==0) return "nan"; m=a[1]+0; for(i=2;i<=k;i++) if(a[i]+0>m) m=a[i]+0; return sprintf("%.3f",m) }
function mean(s,  a,i,k,sum) { sub(/^[ ]+/,"",s); k=split(s,a," "); if(k==0) return "nan"; sum=0; for(i=1;i<=k;i++) sum+=a[i]+0; return sprintf("%.3f",sum/k) }
function row(k,   s, label) {
  label = k; gsub(/\|/, "/", label);
  s = dur[k];
  if (s == "") { printf "  %-12s n=%d (no completed durations)\n", label, n[k]; return }
  printf "  %-12s n=%d  min/med/mean/max = %s/%s/%s/%s  extra_retry=%d  ping_fail_trials=%d  timeout=%d  hs_disagree=%d  psk_mismatch=%d  precheck_fail=%d\n", \
    label, n[k], mn(s), med(s), mean(s), mx(s), ex[k]+0, pf[k]+0, to[k]+0, hd[k]+0, pm[k]+0, pre[k]+0
}
END {
  split("A B", dirs, " "); split("baseline pre inflight post", offs, " ");
  for (i=1;i<=2;i++) for (j=1;j<=4;j++) row(dirs[i]"|"offs[j]);
  print "  -- combined directions --";
  for (j=1;j<=4;j++) row("*|"offs[j]);
  bmed=med(dur["*|baseline"]); wmed=med(dur["*|inflight"]);
  printf "  median gap inflight - baseline = %.3f - %.3f = %.3f s\n", wmed, bmed, wmed-bmed;
}
' "$CSV" | tee -a "$LOG"

# ---------------------------------------------------------------- final check
say ""
say "-- final tunnel check after all trials --"
fin=0
if precheck_tunnel; then fin=1; fi
ping_both 3 0.2 2
say "final: precheck_tunnel=$fin  ping A->B ${PING_RECV_A2B}/3  ping B->A ${PING_RECV_B2A}/3  psk_match=$([ "$(psk_a_raw)" = "$(psk_b_raw)" ] && echo 1 || echo 0)"
ip netns exec "$NS_A" wg show wg0 | sed 's/^/  A: /' | tee -a "$LOG"
ip netns exec "$NS_B" wg show wg0 | sed 's/^/  B: /' | tee -a "$LOG"

# ---------------------------------------------------------------- verdict
TO_COUNT="$(awk -F, 'NR>1 && $25=="1" {c++} END{print c+0}' "$CSV")"
PF_COUNT="$(awk -F, 'NR>1 && ($15!=1 || $16!=1) {c++} END{print c+0}' "$CSV")"
HD_COUNT="$(awk -F, 'NR>1 && $11!="" && $11+0>2 {c++} END{print c+0}' "$CSV")"
say ""
say "VERDICT: measured $((TRIAL)) trials (baseline ${BASE_REPS}/direction; pre/inflight/post ${OFFSET_REPS}/direction)"
say "  completed handshakes: $(( TRIAL - TO_COUNT ))/${TRIAL}; timeouts: ${TO_COUNT}; ping-failing trials: ${PF_COUNT}; hs-disagreement(>2s) trials: ${HD_COUNT}"
say "  baseline median = ${BASE_MED}s; extra_retry threshold = ${THRESH}s"
say "  The table above is the result: in-flight writes are compared against the baseline and"
say "  against the pre/post controls; any pre/post trial that needed an extra retry is reported"
say "  in its own count rather than hidden."
say "log: $LOG"
say "csv: $CSV"
chmod 644 "$LOG" "$CSV" 2>/dev/null || true

if [ -s "$W/stderr.log" ]; then
  say "  child stderr (first 5 lines):"; head -5 "$W/stderr.log" | sed 's/^/    /' | tee -a "$LOG"
fi
rm -rf "$W"
if [ "$TO_COUNT" != "0" ]; then exit 5; fi
if [ "$fin" != "1" ]; then exit 6; fi
exit 0
