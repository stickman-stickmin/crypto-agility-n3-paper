#!/usr/bin/env bash
# =============================================================================
# precheck.sh -- "can this host run E1-E6 of the paper, and what will it cost?"
#
# THE QUESTION THIS ANSWERS
#   E1-E6 need a Linux kernel with WireGuard, root, two network namespaces,
#   wireguard-tools 1.0.20210914, tc/netem (E4), iptables (E3) and (for
#   E2/E3/E6) Rosenpass 0.2.3.  This script tests those cheaply and prints a
#   verdict per experiment plus the wall-clock estimate for an exclusive run.
#
# WHAT IT DOES NOT DO
#   It does not run any experiment and it does not change the system outside a
#   throwaway network namespace and veth pair, which it deletes.  Run
#   `bash /e/vmware/vm.sh doctor` (or the equivalent on the target host) before
#   a timing run to see leftover netns/daemons and load.
#
# USAGE
#   ./precheck.sh            # read-only checks; namespace test needs root
#   sudo ./precheck.sh       # full checks
# =============================================================================
set -uo pipefail

OK="[ ok ]"; NO="[FAIL]"; WARN="[warn]"
fail=0
warn=0

say()  { printf '%s\n' "$*"; }
pass() { printf '%s %s\n' "$OK" "$*"; }
bad()  { printf '%s %s\n' "$NO" "$*"; fail=$((fail+1)); }
warn_() { printf '%s %s\n' "$WARN" "$*"; warn=$((warn+1)); }

say "=============================================================="
say " precheck for E1-E6 (paper experiments)"
say " host: $(uname -srm)"
say " date: $(date -Is)"
say "=============================================================="

# ---------------------------------------------------------------- 0. platform
say ""
say "-- 0. platform --"
if [ -f /.dockerenv ] || [ -f /run/.containerenv ]; then
  warn_ "container detected (.dockerenv): the kernel is the HOST's kernel, and
        netns/WireGuard may behave differently. Prefer a full VM."
fi
if grep -qi microsoft /proc/version 2>/dev/null; then
  warn_ "WSL2 detected: netns works on recent WSL2, but kernel WireGuard support
        depends on the WSL kernel build. Check section 1 carefully."
fi
if command -v systemd-detect-virt >/dev/null 2>&1; then
  v=$(systemd-detect-virt 2>/dev/null || true)
  say "   virtualization: ${v:-unknown}"
fi

# ---------------------------------------------------------------- 1. kernel
say ""
say "-- 1. kernel and WireGuard --"
say "   kernel: $(uname -r)"
kver=$(uname -r | cut -d. -f1-2)
kmaj=$(printf '%s' "$kver" | cut -d. -f1)
kmin=$(printf '%s' "$kver" | cut -d. -f2)
if [ "$kmaj" -gt 5 ] || { [ "$kmaj" -eq 5 ] && [ "$kmin" -ge 6 ]; }; then
  pass "kernel >= 5.6: WireGuard is in-tree (no out-of-tree module needed)"
else
  warn_ "kernel < 5.6: WireGuard is NOT in-tree. Options: upgrade the kernel, or
        install wireguard-dkms + matching kernel headers and disable Secure Boot."
fi

if lsmod 2>/dev/null | grep -q '^wireguard'; then
  pass "wireguard module already loaded"
elif modprobe wireguard 2>/dev/null; then
  pass "modprobe wireguard succeeded"
elif [ -d /sys/module/wireguard ]; then
  pass "wireguard present (built-in or already loaded)"
else
  if ls /lib/modules/"$(uname -r)"/kernel/ 2>/dev/null | grep -qi wireguard; then
    bad "module exists but modprobe failed (Secure Boot? see below)"
  else
    bad "no wireguard module for this kernel -- E1-E6 cannot run"
  fi
fi

if command -v mokutil >/dev/null 2>&1; then
  sb=$(mokutil --sb-state 2>/dev/null || true)
  case "$sb" in
    *enabled*) warn_ "Secure Boot is ENABLED ($sb): unsigned DKMS modules will not load" ;;
    *)         say "   secure boot: ${sb:-unknown}" ;;
  esac
fi

# ---------------------------------------------------------------- 2. privilege
say ""
say "-- 2. privilege --"
if [ "$(id -u)" -eq 0 ]; then
  pass "running as root (netns, wg set, tc, iptables need it)"
else
  if sudo -n true 2>/dev/null; then
    warn_ "not root, but passwordless sudo works: re-run as 'sudo $0' for the
        namespace test"
  else
    bad "not root and no passwordless sudo: the experiments need root"
  fi
fi

# ---------------------------------------------------------------- 3. tools
say ""
say "-- 3. user-space tools --"
need="ip wg ping awk sha256sum"
for t in $need; do
  if command -v "$t" >/dev/null 2>&1; then pass "$t: $(command -v "$t")"
  else bad "$t missing (E1-E6 need ip, wg, ping, awk, sha256sum)"; fi
done
if command -v tc >/dev/null 2>&1; then pass "tc: $(command -v tc) (E4 netem)"
else bad "tc missing: E4 (widened in-flight window) cannot be set up"; fi
if command -v iptables >/dev/null 2>&1 || command -v nft >/dev/null 2>&1; then
  pass "iptables/nft present: $(command -v iptables || command -v nft) (E3 block, negative control)"
else
  bad "neither iptables nor nft: E3 (blocked UDP port) cannot be set up"
fi
command -v python3 >/dev/null 2>&1 && pass "python3: $(python3 -V 2>&1)" \
  || warn_ "python3 missing (needed only for experiments/analyze_results.py on the host)"

# ---------------------------------------------------------------- 4. netns
say ""
say "-- 4. network namespaces and per-namespace features --"
NS="pc-$$"; V0="pcv0-$$"; V1="pcv1-$$"
cleanup() { set +e; ip netns del "$NS" 2>/dev/null; ip link del "$V0" 2>/dev/null; }
trap cleanup EXIT

if [ "$(id -u)" -ne 0 ]; then
  warn_ "skipped (needs root)"
elif ip netns add "$NS" 2>/dev/null; then
  pass "ip netns add works"
  if ip link add "$V0" type veth peer name "$V1" 2>/dev/null \
     && ip link set "$V1" netns "$NS" 2>/dev/null; then
    pass "veth pair into a namespace works"
    ip -n "$NS" link set lo up 2>/dev/null || true
    if ip -n "$NS" link add wg0 type wireguard 2>/dev/null; then
      pass "WireGuard interface can be created INSIDE a namespace"
      ip -n "$NS" link set wg0 up 2>/dev/null || true
      if ip netns exec "$NS" tc qdisc add dev wg0 root netem delay 10ms 2>/dev/null; then
        pass "tc netem works inside a namespace (E4 needs it on the veth)"
        ip netns exec "$NS" tc qdisc del dev wg0 root 2>/dev/null || true
      else
        bad "tc netem failed inside a namespace: E4 cannot widen the window"
      fi
      ip -n "$NS" link del wg0 2>/dev/null || true
    else
      bad "cannot create a WireGuard interface in a namespace"
    fi
    if ip netns exec "$NS" iptables -I INPUT -p udp --dport 9 -j DROP 2>/dev/null; then
      ip netns exec "$NS" iptables -D INPUT -p udp --dport 9 -j DROP 2>/dev/null || true
      pass "iptables works inside a namespace (E3 ingress DROP)"
    else
      bad "iptables failed inside a namespace: E3 cannot block the control port"
    fi
  else
    bad "veth pair into a namespace failed (CONFIG_VETH?)"
  fi
else
  bad "ip netns add failed: namespaces unavailable or not permitted"
fi

# ---------------------------------------------------------------- 5. rosenpass
say ""
say "-- 5. Rosenpass (needed by E2, E3, E6; not by E1, E4, E5) --"
if command -v rosenpass >/dev/null 2>&1; then
  rpver=$(rosenpass --version 2>/dev/null | head -1 || true)
  pass "rosenpass on PATH: $(command -v rosenpass) -- ${rpver:-version unknown}"
  case "$rpver" in
    *0.2.3*) pass "rosenpass version is the pinned v0.2.3" ;;
    *) warn_ "rosenpass version is not 0.2.3: $rpver (the scripts were written for v0.2.3)" ;;
  esac
else
  bad "rosenpass not installed: E2/E3/E6 cannot run (E1/E4/E5 do not need it)
        install v0.2.3 from the release tarball or build from source"
  if command -v cargo >/dev/null 2>&1; then
    say "   cargo present: $(cargo --version 2>&1)"
  fi
fi

# ---------------------------------------------------------------- 6. state
say ""
say "-- 6. current state, resources and clock --"
# exclude our own throwaway test namespace (created in section 4)
left_ns=$(ip netns list 2>/dev/null | awk -v me="$NS" '$1 != me {printf "%s ", $0}' || true)
left_rp=$(pgrep -fc "[e]xchange-config" 2>/dev/null || true)
say "   leftover netns : ${left_ns:-none}"
say "   exchange-config daemons: ${left_rp:-0}"
if [ -n "${left_ns// /}" ]; then
  warn_ "netns already exist: check nobody is running an experiment; scripts
        clean only their own e1-..e6- namespaces and would fail on leftovers"
fi
if [ "${left_rp:-0}" != "0" ]; then
  warn_ "Rosenpass daemons already running: a timing run must be exclusive"
fi
say "   loadavg: $(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?')"
say "   cpus: $(nproc 2>/dev/null || echo '?')   mem: $(awk '/MemTotal/ {printf "%d MiB", $2/1024}' /proc/meminfo 2>/dev/null || echo '?')   disk free: $(df -h / | awk 'NR==2 {print $4}')"
if command -v timedatectl >/dev/null 2>&1; then
  say "   NTP synced: $(timedatectl show -p NTPSynchronized --value 2>/dev/null || echo unknown)"
fi
say "   note: do NOT snapshot/suspend the VM during a run -- WireGuard and"
say "         Rosenpass read clocks that a suspend stretches."

# ---------------------------------------------------------------- verdict
say ""
say "=============================================================="
say " verdict and exclusive-VM wall-clock estimate"
say "=============================================================="
if [ "$fail" -eq 0 ]; then
  say " E1 (PSK write vs installed keypair, 3 runs)          ~10-12 min"
  say " E2 (SIGKILL one daemon, 2 runs)                     ~10-12 min"
  say " E3 (ingress control-port block, 2 runs)             ~11-13 min"
  say " E4 (in-flight PSK race, 50 trials, netem)            ~6-10 min"
  say " E5 (back-to-back wg set ordering, 1200 trials)       ~3-5 min"
  say " E6 (both daemons stopped, 480 s window)             ~11-13 min"
  say " E3 negative control (egress DROP, 1 run, optional)   ~3-4 min"
  say " ------------------------------------------------------------------"
  say " total exclusive VM time, all of the above            ~55-70 min"
  say ""
  say " Run order that validates the harness first: E5 -> E4 -> E1 -> E2 -> E3 -> E6."
  say " Before each timing run: doctor/loadavg; netns empty; daemons 0; one run at a time."
  say " Fetch outputs: tar the .log/.csv (not the work/ dir with keys) and untar under"
  say " experiments/results/<eN>/, then run: python3 experiments/analyze_results.py"
else
  say " $fail blocking problem(s) above. Fix them before booking time on the VM."
fi
if [ "$warn" -gt 0 ]; then
  say " $warn warning(s): read them, they are the usual reasons a run stalls."
fi
say ""
say " Rerun with: sudo $0"
