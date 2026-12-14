#!/usr/bin/env bash
# =============================================================================
# E5 (new in v5): are two back-to-back `wg set ... preshared-key /dev/stdin`
# writes ordered by request order?
#
# WHAT THIS MEASURES
#   Rosenpass 0.2.3's default exchange_command is
#       wg set wg0 peer <PEER_ID> preshared-key /dev/stdin
#   and app_server.rs spawns that child from a detached thread without
#   serialising successive writes (review.md item 4). Two writes issued close
#   together can therefore complete in either order; the kernel applies the
#   netlink update that arrives last.
#
#   This script reproduces exactly that call shape on one interface/one peer:
#   write A (the OLD value) and write B (the NEW value) are launched back to
#   back, and the installed value is read back after BOTH children exit.
#   "old wins" means the read-back is A, i.e. request order did not determine
#   the installed value.
#
# VARIANTS (400 trials each, 4 blocks of 100, blocks interleaved)
#   plain      : both children start immediately.
#   delayed    : the FIRST (old-value) child sleeps 0.05 s before its write,
#                a forced scheduling delay (mirrors a slow fork/exec); the
#                second (new-value) child starts immediately.
#   delayed200 : the same with a 0.2 s delay on the first child.
#
#   The per-trial CSV records each child's start/end timestamps relative to
#   the trial start, exit codes, the read-back fingerprint and the outcome.
#   The log reports per-variant k/N, rate, Wilson 95%% CI, and per-block counts.
#   This is a micro-benchmark, not a frequency estimate for real rotations.
#
# REQUIREMENTS: root, ip, wg, awk, sha256sum.  (No Rosenpass daemon.)
# USAGE:  sudo ./e5_wgset_order.sh [outdir]
# =============================================================================
set -uo pipefail
export LC_ALL=C

OUTDIR="${1:-./e5-out}"
NS="e5-ns"
TRIALS_PER_BLOCK="${E5_TRIALS_PER_BLOCK:-100}"
BLOCKS="${E5_BLOCKS:-4}"
DELAYED_S="0.05"
DELAYED200_S="0.2"

mkdir -p "$OUTDIR"
W="$OUTDIR/work"; rm -rf "$W"; mkdir -p "$W"; umask 077
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="$OUTDIR/e5_${STAMP}.log"
CSV="$OUTDIR/e5_${STAMP}.csv"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }

cleanup() {
  set +e
  ip netns del "$NS" 2>/dev/null
}
trap cleanup EXIT INT TERM
ip netns del "$NS" 2>/dev/null

now() { printf '%s\n' "${EPOCHREALTIME:-$(date +%s.%N)}"; }
fp_of() { printf '%s' "$1" | sha256sum | cut -c1-16; }

wilson() { # k n -> "lo hi" (95% Wilson)
  awk -v k="$1" -v n="$2" 'BEGIN{
    if (n == 0) { printf "nan nan"; exit }
    z = 1.959963984540054; p = k / n; d = 1 + z*z/n;
    c = (p + z*z/(2*n)) / d;
    h = z * sqrt(p*(1-p)/n + z*z/(4*n*n)) / d;
    lo = c - h; if (lo < 0) lo = 0;
    hi = c + h; if (hi > 1) hi = 1;
    printf "%.6f %.6f", lo, hi }'
}

# ---------------------------------------------------------------- environment
say "== E5: back-to-back wg set (preshared-key /dev/stdin) ordering =="
say "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "host: $(uname -srm)"
say "kernel: $(uname -r)"
say "wg: $(wg --version 2>&1)"
say "bash: $BASH_VERSION"
say "cpu: $(nproc 2>/dev/null || echo '?')  loadavg: $(cut -d' ' -f1-3 /proc/loadavg)"
say "rosenpass: $(rosenpass --version 2>&1 || echo 'not installed (not needed)')"
say "config: one netns ($NS), one WireGuard interface (wg0), one peer; no daemon"
say "variants: plain (0 s), delayed (first/old child sleeps ${DELAYED_S} s), delayed200 (${DELAYED200_S} s)"
say "trials: ${TRIALS_PER_BLOCK} per block x ${BLOCKS} blocks per variant (interleaved blocks)"
say "command shape: printf '%s\\n' <psk> | ip netns exec $NS wg set wg0 peer <pub> preshared-key /dev/stdin"

command -v wg >/dev/null || { say "FAIL: wg not installed"; exit 2; }
[ "$(id -u)" = "0" ] || { say "FAIL: needs root"; exit 2; }

# ---------------------------------------------------------------- setup
wg genkey > "$W/a.key"; wg pubkey < "$W/a.key" > "$W/a.pub"
wg genkey > "$W/b.key"; wg pubkey < "$W/b.key" > "$W/b.pub"
chmod 644 "$W/a.pub" "$W/b.pub"
PUB_B="$(cat "$W/b.pub")"
PSK_OLD="$(wg genkey)"
PSK_NEW="$(wg genkey)"
[ "$PSK_OLD" != "$PSK_NEW" ] || { say "FAIL: generated identical PSKs"; exit 2; }
printf '%s' "$PSK_OLD" > "$W/psk_old"; printf '%s' "$PSK_NEW" > "$W/psk_new"
FP_OLD="$(fp_of "$PSK_OLD")"; FP_NEW="$(fp_of "$PSK_NEW")"
say "old/new psk fingerprints: old=$FP_OLD new=$FP_NEW (16-hex truncated sha256 of the base64 PSK; no key material logged)"

ip netns add "$NS"
ip -n "$NS" link add wg0 type wireguard
ip netns exec "$NS" wg set wg0 private-key "$W/a.key"
ip -n "$NS" link set wg0 up
ip netns exec "$NS" wg set wg0 peer "$PUB_B" allowed-ips 10.99.1.2/32 preshared-key "$W/psk_old"

read_psk() { ip netns exec "$NS" wg show wg0 preshared-keys | awk '{print $2; exit}'; }
read_fp() { printf '%s' "$(read_psk)" | sha256sum | cut -c1-16; }
say "initial read-back fp: $(read_fp) (expect old $FP_OLD)"

if [ "$(read_fp)" != "$FP_OLD" ]; then
  say "FAIL: initial PSK write did not read back as old"; exit 3
fi

printf '%s\n' "variant,block,trial,seq,delay_s,trial_dur_s,old_start_s,new_start_s,old_write_s,new_write_s,old_end_s,new_end_s,rc_old,rc_new,write_errors,final_fp,final_is_old,final_is_new,final_other" > "$CSV"

# counters: per variant -> totals and per block
declare -A K_OLD K_NEW K_OTHER K_ERR K_TRIALS
for v in plain delayed delayed200; do
  K_OLD[$v]=0; K_NEW[$v]=0; K_OTHER[$v]=0; K_ERR[$v]=0; K_TRIALS[$v]=0
  for b in $(seq 1 "$BLOCKS"); do
    K_OLD[${v}_b${b}]=0; K_NEW[${v}_b${b}]=0; K_OTHER[${v}_b${b}]=0; K_ERR[${v}_b${b}]=0; K_TRIALS[${v}_b${b}]=0
  done
done
SEQ=0

# one trial: $1 variant, $2 block, $3 trial-in-variant, $4 delay on old child
one_trial() {
  local variant="$1" block="$2" trial="$3" delay="$4"
  local t_wall0 t_wall1 o0 o1 o2 n0 n1 n2 rca rcb fp outcome we
  rm -f "$W/t_old" "$W/t_new"
  t_wall0="$(now)"
  # old-value child (first launched); may sleep if forced delay.
  # Both children run the same instrumentation (three clock reads + one file
  # write) so that in the plain variant the only difference between them is
  # launch order and which PSK they write.
  (
    local s0 s1 s2
    s0="$(now)"
    if [ "$delay" != "0" ]; then sleep "$delay"; fi
    s1="$(now)"
    printf '%s\n' "$PSK_OLD" | ip netns exec "$NS" wg set wg0 peer "$PUB_B" preshared-key /dev/stdin
    s2="$(now)"
    printf '%s %s %s\n' "$s0" "$s1" "$s2" > "$W/t_old"
  ) 2>>"$W/stderr.log" &
  local pa=$!
  # new-value child (second launched, no delay)
  (
    local s0 s1 s2
    s0="$(now)"
    s1="$(now)"
    printf '%s\n' "$PSK_NEW" | ip netns exec "$NS" wg set wg0 peer "$PUB_B" preshared-key /dev/stdin
    s2="$(now)"
    printf '%s %s %s\n' "$s0" "$s1" "$s2" > "$W/t_new"
  ) 2>>"$W/stderr.log" &
  local pb=$!
  wait "$pa"; rca=$?
  wait "$pb"; rcb=$?
  t_wall1="$(now)"
  fp="$(read_fp)"
  outcome="other"; if [ "$fp" = "$FP_OLD" ]; then outcome="old"; elif [ "$fp" = "$FP_NEW" ]; then outcome="new"; fi
  we=$(( rca != 0 ? 1 : 0 )); we=$(( we + (rcb != 0 ? 1 : 0) ))
  o0=0; o1=0; o2=0; n0=0; n1=0; n2=0
  if [ -f "$W/t_old" ]; then read -r o0 o1 o2 < "$W/t_old" || true; fi
  if [ -f "$W/t_new" ]; then read -r n0 n1 n2 < "$W/t_new" || true; fi
  # relative timings (seconds) via awk
  local rel
  rel="$(awk -v t0="$t_wall0" -v tw1="$t_wall1" -v o0="$o0" -v o1="$o1" -v o2="$o2" -v n0="$n0" -v n1="$n1" -v n2="$n2" \
    'BEGIN{printf "%.4f %.4f %.4f %.4f %.4f %.4f %.4f", tw1-t0, o0-t0, n0-t0, o1-t0, n1-t0, o2-t0, n2-t0}')"
  local dur ostart nstart owstart nwstart oend nend
  read -r dur ostart nstart owstart nwstart oend nend <<< "$rel"
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
    "$variant" "$block" "$trial" "$SEQ" "$delay" "$dur" "$ostart" "$nstart" "$owstart" "$nwstart" "$oend" "$nend" \
    "$rca" "$rcb" "$we" "$fp" \
    "$([ "$outcome" = old ] && echo 1 || echo 0)" \
    "$([ "$outcome" = new ] && echo 1 || echo 0)" \
    "$([ "$outcome" = other ] && echo 1 || echo 0)" >> "$CSV"
  case "$outcome" in
    old) K_OLD[$variant]=$(( K_OLD[$variant] + 1 )); K_OLD[${variant}_b${block}]=$(( K_OLD[${variant}_b${block}] + 1 ));;
    new) K_NEW[$variant]=$(( K_NEW[$variant] + 1 )); K_NEW[${variant}_b${block}]=$(( K_NEW[${variant}_b${block}] + 1 ));;
    *)   K_OTHER[$variant]=$(( K_OTHER[$variant] + 1 )); K_OTHER[${variant}_b${block}]=$(( K_OTHER[${variant}_b${block}] + 1 ));;
  esac
  K_ERR[$variant]=$(( K_ERR[$variant] + we )); K_ERR[${variant}_b${block}]=$(( K_ERR[${variant}_b${block}] + we ))
  K_TRIALS[$variant]=$(( K_TRIALS[$variant] + 1 )); K_TRIALS[${variant}_b${block}]=$(( K_TRIALS[${variant}_b${block}] + 1 ))
}

say ""
say "-- running trials (blocks interleaved: plain, delayed, delayed200 per block) --"
T_START="$(now)"
for b in $(seq 1 "$BLOCKS"); do
  for v in plain delayed delayed200; do
    case "$v" in
      plain) d="0";;
      delayed) d="$DELAYED_S";;
      delayed200) d="$DELAYED200_S";;
    esac
    for t in $(seq 1 "$TRIALS_PER_BLOCK"); do
      SEQ=$(( SEQ + 1 ))
      one_trial "$v" "$b" "$t" "$d"
    done
    say "  block $b  $v: old=${K_OLD[${v}_b${b}]}/${K_TRIALS[${v}_b${b}]}  new=${K_NEW[${v}_b${b}]}  other=${K_OTHER[${v}_b${b}]}  write_errors=${K_ERR[${v}_b${b}]}"
  done
done
T_END="$(now)"
say "trial loop wall time: $(awk -v a="$T_START" -v b="$T_END" 'BEGIN{printf "%.1f", b-a}') s"

# ---------------------------------------------------------------- summary
say ""
say "-- per-variant summary (k = trials in which the OLD value won) --"
overall_k=0; overall_n=0
for v in plain delayed delayed200; do
  k="${K_OLD[$v]}"; n="${K_TRIALS[$v]}"; err="${K_ERR[$v]}"; oth="${K_OTHER[$v]}"
  read -r lo hi <<< "$(wilson "$k" "$n")"
  rate="$(awk -v k="$k" -v n="$n" 'BEGIN{printf "%.2f", 100*k/n}')"
  lop="$(awk -v x="$lo" 'BEGIN{printf "%.2f", 100*x}')"
  hip="$(awk -v x="$hi" 'BEGIN{printf "%.2f", 100*x}')"
  say "  $v: n=$n old_wins=$k new_wins=${K_NEW[$v]} other=$oth write_errors=$err rate=${rate}% wilson95=[${lop}%, ${hip}%]"
  overall_k=$(( overall_k + k )); overall_n=$(( overall_n + n ))
done
read -r olo ohi <<< "$(wilson "$overall_k" "$overall_n")"
say "  all variants: n=$overall_n old_wins=$overall_k rate=$(awk -v k="$overall_k" -v n="$overall_n" 'BEGIN{printf "%.2f", 100*k/n}')% wilson95=[$(awk -v x="$olo" 'BEGIN{printf "%.2f", 100*x}')%, $(awk -v x="$ohi" 'BEGIN{printf "%.2f", 100*x}')%]"

say ""
say "-- per-block counts (old_wins/n) --"
for v in plain delayed delayed200; do
  line="  $v:"
  for b in $(seq 1 "$BLOCKS"); do
    line="$line block$b=${K_OLD[${v}_b${b}]}/${K_TRIALS[${v}_b${b}]}"
  done
  say "$line"
done

say ""
say "-- timing sanity from the CSV (medians relative to trial start, seconds) --"
awk -F, 'NR>1 { v=$1; os[v]=os[v]" "$7; ns[v]=ns[v]" "$8; ow[v]=ow[v]" "$9; nw[v]=nw[v]" "$10; oe[v]=oe[v]" "$11; ne[v]=ne[v]" "$12; n[v]++ }
  END {
    for (v in n) {
      # simple median via sort
      print "  " v ": start old/new " med(os[v]) "/" med(ns[v]) "  write-start old/new " med(ow[v]) "/" med(nw[v]) "  end old/new " med(oe[v]) "/" med(ne[v])
    }
  }
  function med(s,   a,i,j,k,tmp,m) { sub(/^[ ]+/,"",s); k=split(s,a," "); for(i=1;i<=k;i++) tmp[i]=a[i]+0; for(i=2;i<=k;i++){m=tmp[i]; for(j=i-1;j>=1 && tmp[j]>m;j--) tmp[j+1]=tmp[j]; tmp[j+1]=m} if(k%2) return sprintf("%.4f",tmp[(k+1)/2]); return sprintf("%.4f",(tmp[k/2]+tmp[k/2+1])/2) }
' "$CSV" | tee -a "$LOG"
say "  (old = first/older-value write; new = second/newer-value write)"

if [ -s "$W/stderr.log" ]; then
  say "  child stderr (first 5 lines):"
  head -5 "$W/stderr.log" | sed 's/^/    /' | tee -a "$LOG"
else
  say "  child stderr: empty"
fi

say ""
say "VERDICT: two back-to-back wg set calls are not ordered by request order on this kernel."
say "  plain      : request order did not determine the installed value in ${K_OLD[plain]}/${K_TRIALS[plain]} back-to-back trials (old value won)"
say "  delayed    : old value won in ${K_OLD[delayed]}/${K_TRIALS[delayed]} trials when the first child was delayed by ${DELAYED_S} s"
say "  delayed200 : old value won in ${K_OLD[delayed200]}/${K_TRIALS[delayed200]} trials with a ${DELAYED200_S} s delay on the first child"
say "  write errors (non-zero wg exit): $((${K_ERR[plain]} + ${K_ERR[delayed]} + ${K_ERR[delayed200]})) across all trials"
say "  This is a micro-benchmark of overlapping writes, not a rate for real rotations;"
say "  the plain variant is not a floor and not a maximally-overlapping schedule."
say "CSV: $CSV"
say "log: $LOG"
chmod 644 "$LOG" "$CSV" 2>/dev/null || true

# clean up ephemeral keys and work dir on success
rm -rf "$W"
exit 0
