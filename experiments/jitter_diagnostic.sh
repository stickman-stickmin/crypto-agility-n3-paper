#!/usr/bin/env bash
# =============================================================================
# jitter_diagnostic.sh -- harness diagnostic, NOT a WireGuard/Rosenpass
# experiment.
#
# WHY IT EXISTS
#   E4's post-trial 3-ping health checks use `ping -c 3 -i 0.2 -W 2` at
#   ~1.4 s RTT (only ~0.6 s of slack), and E4's writer uses `sleep 2.3` to
#   place the post-offset write.  On the lab VM, host scheduling stalls stretch
#   sleeps and can delay ping replies.  This script measures that jitter on the
#   otherwise idle guest: sequential `sleep 2.3` trials, a 20 ms parent loop
#   with a background sleep, and 10 staggered background `sleep 2.3` children.
#   The output supports the interpretation of E4's transient ping losses and
#   late post-offset writes (see notes/exp-report.md and summary.json notes).
#
# USAGE:  sudo ./jitter_diagnostic.sh [outdir]     (no root needed)
# =============================================================================
set -uo pipefail
export LC_ALL=C

OUTDIR="${1:-./jitter-out}"
SEQ_N="${JITTER_SEQ_N:-12}"
SEQ_SLEEP="${JITTER_SEQ_SLEEP:-2.3}"
LOOP_S="${JITTER_LOOP_S:-8}"
Z="2.3"; W="0.6"

mkdir -p "$OUTDIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="$OUTDIR/jitter_${STAMP}.log"
CSV="$OUTDIR/jitter_${STAMP}.csv"
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }
now() { printf '%s\n' "${EPOCHREALTIME:-$(date +%s.%N)}"; }

say "== scheduling-jitter diagnostic on the lab VM (not a protocol experiment) =="
say "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "host: $(uname -srm)  kernel: $(uname -r)  nproc: $(nproc 2>/dev/null || echo '?')"
say "loadavg start: $(cut -d' ' -f1-3 /proc/loadavg)"
say "tests: ${SEQ_N} sequential sleep ${SEQ_SLEEP} s; one background sleep 3.0 s + ${LOOP_S} s parent loop (20 ms sleep); 10 staggered background sleep ${SEQ_SLEEP} s children."
say "csv: kind,trial,expected_s,actual_s,overshoot_s"

printf '%s\n' "kind,trial,expected_s,actual_s,overshoot_s" > "$CSV"
addrow() { printf '%s,%s,%s,%.3f,%.3f\n' "$1" "$2" "$3" "$4" "$(awk -v d="$4" -v e="$3" 'BEGIN{printf "%.3f", d-e}')" >> "$CSV"; }

# 1) sequential sleeps
say ""
say "-- sequential sleep ${SEQ_SLEEP} s (no other load from this script) --"
for i in $(seq 1 "$SEQ_N"); do
  t0="$(now)"; sleep "$SEQ_SLEEP"; t1="$(now)"
  d="$(awk -v a="$t0" -v b="$t1" 'BEGIN{printf "%.3f", b-a}')"
  addrow seq "$i" "$SEQ_SLEEP" "$d"
  say "  seq $i: ${d}s (overshoot $(awk -v d="$d" -v e="$SEQ_SLEEP" 'BEGIN{printf "%.3f", d-e}')s)"
done

# 2) background sleep + parent 20 ms loop
say ""
say "-- background sleep 3.0 s + parent 20 ms loop for ${LOOP_S} s --"
( t0="$(now)"; sleep 3.0; t1="$(now)"; d="$(awk -v a="$t0" -v b="$t1" 'BEGIN{printf "%.3f", b-a}')"; addrow bg "$d" 3.0 "$d"; echo "$d" > "$OUTDIR/.bg"; ) &
bgpid=$!
ts="$(now)"; prev="$ts"; maxgap=0; n=0
while :; do
  cur="$(now)"
  gap="$(awk -v a="$prev" -v b="$cur" 'BEGIN{printf "%.4f", b-a}')"
  maxgap="$(awk -v g="$gap" -v m="$maxgap" 'BEGIN{print (g>m)?g:m}')"
  prev="$cur"; n=$(( n + 1 ))
  if awk -v a="$ts" -v b="$cur" -v l="$LOOP_S" 'BEGIN{exit !(b-a >= l)}'; then break; fi
  sleep 0.02
done
wait "$bgpid" 2>/dev/null || true
bgd="$(cat "$OUTDIR/.bg" 2>/dev/null || echo '?')"; rm -f "$OUTDIR/.bg"
say "  parent loop: ${n} iterations, max gap ${maxgap}s"
say "  background sleep 3.0: ${bgd}s (overshoot $(awk -v d="$bgd" -v e="3.0" 'BEGIN{printf "%.3f", d-e}')s)"

# 3) 10 staggered children
say ""
say "-- 10 staggered background sleep ${SEQ_SLEEP} s children (0.2 s apart) --"
for i in $(seq 1 10); do
  ( t0="$(now)"; sleep "$SEQ_SLEEP"; t1="$(now)"; d="$(awk -v a="$t0" -v b="$t1" 'BEGIN{printf "%.3f", b-a}')"; addrow child "$i" "$SEQ_SLEEP" "$d"; echo "$i $d" >> "$OUTDIR/.children" ) &
  sleep 0.2
done
wait
if [ -f "$OUTDIR/.children" ]; then
  sort -n "$OUTDIR/.children" | while read -r i d; do
    say "  child $i: ${d}s (overshoot $(awk -v d="$d" -v e="$SEQ_SLEEP" 'BEGIN{printf "%.3f", d-e}')s)"
  done
  rm -f "$OUTDIR/.children"
fi

say ""
say "-- summary --"
awk -F, 'NR>1 { n[$1]++; ov=$5+0; if (ov>0.6) big[$1]++; if (!(($1) in mx) || ov>mx[$1]) mx[$1]=ov; sum[$1]+=ov }
END {
  for (k in n) printf "  %s: n=%d overshoot>0.6s: %d/%d max_overshoot=%.3fs mean_overshoot=%.3fs\n", k, n[k], big[k]+0, n[k], mx[k], sum[k]/n[k]
  printf "  total overshoot>0.6s: %d/%d\n", big["seq"]+big["child"]+big["bg"], n["seq"]+n["child"]+n["bg"]
}' "$CSV" | tee -a "$LOG"
say "  (a 2.3 s sleep overshoot > 0.6 s is what can move an E4 post write past +2.9 s;"
say "   a >0.6 s delay during a 1.4 s RTT ping can exceed the -W 2 reply timeout.)"
say ""
say "NOTE: this is a harness diagnostic for interpreting E4; it is not evidence about"
say "      WireGuard or Rosenpass and is not a timing experiment about the protocol."
say "log: $LOG"
say "csv: $CSV"
chmod 644 "$LOG" "$CSV" 2>/dev/null || true
exit 0
