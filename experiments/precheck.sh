#!/usr/bin/env bash
# =============================================================================
# precheck.sh -- "can this machine run E1-E5 of the paper?"
#
# THE QUESTION THIS ANSWERS
#   The four experiments in Table IX need a Linux kernel with WireGuard, root,
#   two network namespaces, and (for E2-E3) a Rosenpass v0.2.3 binary. Whether a
#   given VM can do it depends on four things that are cheap to test and
#   expensive to guess: the kernel's WireGuard support, namespace privileges,
#   the presence of wg/ip/iptables, and whether a Rosenpass binary can be built
#   or downloaded. This script tests exactly those and prints a verdict per
#   experiment.
#
# WHAT IT DOES NOT DO
#   It does not run any experiment and it does not change the system outside a
#   throwaway network namespace and veth pair, which it deletes.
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
say " precheck for E1-E5 (paper Table IX)"
say " host: $(uname -srm)"
say " date: $(date -Is)"
say "=============================================================="

# ---------------------------------------------------------------- 0. platform
say ""
say "-- 0. platform --"
if [ -f /.dockerenv ] || [ -f /run/.containerenv ]; then
  warn_ "container detected (.dockerenv): the kernel is the HOST's kernel, and
        loading a WireGuard module usually fails. Prefer a real VM."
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
        install wireguard-dkms + matching kernel headers and disable Secure Boot.
        On CentOS 7 (3.10) this is the main source of friction."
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
    bad "no wireguard module for this kernel -- E1/E3/E4 cannot run"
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
  pass "running as root (netns and wg set need it)"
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
need="ip wg ping awk"
for t in $need; do
  if command -v "$t" >/dev/null 2>&1; then pass "$t: $(command -v "$t")"
  else bad "$t missing (E1 needs ip, wg, ping, awk)"; fi
done
if command -v iptables >/dev/null 2>&1 || command -v nft >/dev/null 2>&1; then
  pass "iptables/nft present (E3/E4 port blocking)"
else
  bad "neither iptables nor nft: E3 (blocked UDP port) cannot be set up"
fi
command -v python3 >/dev/null 2>&1 && pass "python3: $(python3 -V 2>&1)" \
  || warn_ "python3 missing (only needed for the repo's own scripts)"

# ---------------------------------------------------------------- 4. netns
say ""
say "-- 4. network namespaces (E1/E3/E4 put both peers on one host) --"
NS="pb-$$"; V0="pbv0-$$"; V1="pbv1-$$"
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
      ip -n "$NS" link del wg0 2>/dev/null || true
    else
      bad "cannot create a WireGuard interface in a namespace"
    fi
  else
    bad "veth pair into a namespace failed (CONFIG_VETH?)"
  fi
else
  bad "ip netns add failed: namespaces unavailable or not permitted"
fi

# ---------------------------------------------------------------- 5. rosenpass
say ""
say "-- 5. Rosenpass (needed by E2 and E3, not by E1) --"
if command -v rosenpass >/dev/null 2>&1; then
  pass "rosenpass on PATH: $(command -v rosenpass)"
  rosenpass --version 2>/dev/null | head -1 | sed 's/^/   /' || true
else
  warn_ "rosenpass not installed. Two routes:
        (a) prebuilt release binary for v0.2.3 from the project's releases page;
        (b) build from source with cargo (needs ~4 GB RAM and network access)."
  if command -v cargo >/dev/null 2>&1; then
    pass "cargo present: $(cargo --version 2>&1)"
  else
    warn_ "cargo missing: building from source would need rustup first"
  fi
fi
if command -v curl >/dev/null 2>&1; then
  if curl -sSfI --max-time 8 https://github.com >/dev/null 2>&1; then
    pass "outbound HTTPS to github.com works (can fetch the binary)"
  else
    warn_ "no outbound HTTPS to github.com (offline VM: copy the binary in by hand)"
  fi
fi

# ---------------------------------------------------------------- 6. resources
say ""
say "-- 6. resources and clock --"
mem=$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)
if [ "$mem" -ge 3500 ]; then pass "RAM ${mem} MiB (enough to build Rosenpass if needed)"
else warn_ "RAM ${mem} MiB: fine for E1/E3/E4, tight for a from-source Rosenpass build"; fi
say "   cpus: $(nproc 2>/dev/null || echo '?')   disk free: $(df -h / | awk 'NR==2 {print $4}')"
if command -v timedatectl >/dev/null 2>&1; then
  say "   NTP synced: $(timedatectl show -p NTPSynchronized --value 2>/dev/null || echo unknown)"
fi
say "   note: do NOT snapshot or suspend the VM during a run -- Rosenpass and"
say "         WireGuard both read a monotonic clock, and a suspend stretches it."

# ---------------------------------------------------------------- verdict
say ""
say "=============================================================="
say " verdict"
say "=============================================================="
if [ "$fail" -eq 0 ]; then
  say " E1 (PSK write vs installed keypair) : runnable now -- needs only 2 + 4 above"
  say " E3 (blocked control port)           : runnable if rosenpass is present"
  say " E4 (PSK write racing a handshake)   : runnable if E1 is"
  say " E5 (two writes, do they stay ordered): runnable if E1 is"
  say " E2 (SIGKILL one daemon)             : needs rosenpass v0.2.3 on this host"
else
  say " $fail blocking problem(s) above. Fix them before booking time on the VM."
fi
if [ "$warn" -gt 0 ]; then
  say " $warn warning(s): read them, they are the usual reasons a run stalls."
fi
say ""
say " Rerun with: sudo $0"
