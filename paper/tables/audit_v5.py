#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent recomputation of the v5 key numbers from data/*.csv and
experiments/results/summary.json, compared with sim_v4_summary.json.
Uses repo/data/stats.py; does not import the paper generators.  Run: python paper/tables/audit_v5.py"""
import csv, json, math, pathlib, random, sys, collections

HERE = pathlib.Path(__file__).resolve().parent          # paper/tables
REPO = HERE.parent.parent                               # repo
DATA = REPO / "data"
EXP = REPO / "experiments" / "results" / "summary.json"
sys.path.insert(0, str(DATA))
import stats as S

def rows(p):
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))

def f(r, k, default=0.0):
    v = r.get(k, "")
    try:
        return float(v)
    except (TypeError, ValueError):
        return default

S_ = json.loads((DATA / "sim_v4_summary.json").read_text(encoding="utf-8"))
ok = 0
fails = []
known = []

def check(name, got, want, tol=1e-6):
    global ok
    if want is None:
        return
    if abs(got - want) <= tol * max(1.0, abs(want)):
        ok += 1
    else:
        fails.append((name, got, want))

def known_diff(name, got, want):
    known.append((name, got, want))

# =====================================================================
# Scenario A
# =====================================================================
runs = rows(DATA / "scenario_a_runs.csv")
cycles = rows(DATA / "scenario_a_cycles.csv")
by_cell = collections.defaultdict(list)
for r in runs:
    key = (r["arm"], r["channel"], float(r["beta"]), round(float(r["p"]), 6),
           r["phase"], float(r["latency_s"]))
    by_cell[key].append(r)
cyc_cell = collections.defaultdict(list)
for r in cycles:
    key = (r["arm"], r["channel"], float(r["beta"]), round(float(r["p"]), 6),
           r["phase"], 0.5)
    cyc_cell[key].append(r)

cells = S_["scenario_a"]["cells"]
for skey, meta in cells.items():
    arm, ch, beta, p, phase, lat = skey.split("|")
    key = (arm, ch, float(beta), round(float(p), 6), phase, float(lat))
    rs = by_cell.get(key)
    if rs is None:
        # known metadata mismatch: the summary key for the epoch arm records
        # latency 0.5 s while the runs CSV records latency_s=0.0 (the epoch
        # arm is latency-independent).  Find the cell by the other fields.
        alt = None
        for k2 in by_cell:
            if (k2[0] == arm and k2[1] == ch and abs(k2[2] - float(beta)) < 1e-9
                    and abs(k2[3] - round(float(p), 6)) < 1e-9
                    and k2[4] == phase):
                alt = k2
                break
        if alt is None:
            fails.append(("A missing cell " + skey, 0, 1))
            continue
        known_diff("epoch latency metadata key (summary %s vs runs %s)"
                   % (lat, alt[5]), float(lat), alt[5])
        rs = by_cell[alt]
    R = len(rs)
    N = sum(int(f(r, "cycles")) for r in rs)
    K = sum(int(f(r, "erased_cycles")) for r in rs)
    any_k = sum(1 for r in rs if int(f(r, "any_erasure")) == 1)
    check(skey + " R", R, meta["n_runs"], 0)
    check(skey + " N", N, meta["n_cycles"], 0)
    check(skey + " K", K, meta["n_erased_cycles"], 0)
    check(skey + " any_k", any_k, meta["n_erased_runs"], 0)
    check(skey + " rate", K / N if N else 0, meta["rate_cycles"], 1e-6)
    check(skey + " rate_runs", any_k / R if R else 0, meta["rate_runs_any"], 1e-6)
    # zero bound
    if K == 0:
        check(skey + " zero_upper", S.zero_event_upper(R),
              meta["run_upper95_one_sided"], 1e-5)
    # windows / attempts from cycles if present
    cs = cyc_cell.get(key)
    if cs:
        w = sorted(float(c["silent_window_s"]) for c in cs)
        check(skey + " W mean", math.fsum(w) / len(w), meta["windows"]["mean"], 1e-5)
        # p95: the generator uses type-7 linear interpolation; the summary
        # uses an order statistic.  Difference <=0.02 s is a known convention
        # difference, not a failure.
        p95 = S.percentile(w, 0.95)
        want95 = meta["windows"]["p95"]
        if abs(p95 - want95) <= 1e-5 * max(1.0, abs(want95)):
            ok += 1
        elif abs(p95 - want95) <= 0.02:
            known_diff(skey + " W p95 estimator (type-7 vs order stat)",
                       p95, want95)
        else:
            fails.append((skey + " W p95", p95, want95))
        check(skey + " W max", w[-1], meta["windows"]["max"], 1e-9)
        check(skey + " W min", w[0], meta["windows"]["min"], 1e-9)
        for comp, col in (("att_hello", "att_hello"), ("att_resp", "att_resp"),
                          ("att_conf", "att_conf"), ("att_empty", "att_empty"),
                          ("attempts", "attempts")):
            got = math.fsum(float(c[col]) for c in cs) / len(cs)
            check(skey + " " + comp, got,
                  meta["attempts_by_type"][comp], 1e-5)
    else:
        # per-run sums only: mean W from window_sum / cycles
        wmean = sum(f(r, "window_sum_s") for r in rs) / N
        check(skey + " W mean", wmean, meta["windows"]["mean"], 1e-5)
        att = sum(f(r, "attempts") for r in rs) / N
        check(skey + " att", att, meta["attempts_by_type"]["attempts"], 1e-5)
        for comp, col in (("att_hello", "att_hello"), ("att_resp", "att_resp"),
                          ("att_conf", "att_conf"), ("att_empty", "att_empty")):
            got = sum(f(r, col) for r in rs) / N
            check(skey + " " + comp, got,
                  meta["attempts_by_type"][comp], 1e-5)

# key explicit checks
def cell(arm, ch, p, beta=0.0, phase="n/a"):
    for key, rs in by_cell.items():
        if (key[0] == arm and key[1] == ch and abs(key[2] - beta) < 1e-9
                and abs(key[3] - p) < 1e-9 and key[4] == phase):
            return rs
    raise KeyError((arm, ch, p, beta, phase))

def rate_of(arm, ch, p, beta=0.0, phase="n/a"):
    rs = cell(arm, ch, p, beta, phase)
    N = sum(int(f(r, "cycles")) for r in rs)
    K = sum(int(f(r, "erased_cycles")) for r in rs)
    return K, N, len(rs), sum(1 for r in rs if int(f(r, "any_erasure")) == 1)

print("A key cells (independent):")
for p in (0, .05, .1, .2, .3, .4, .5):
    K, N, R, Rk = rate_of("src", "independent", p)
    print("  p=%-4s k=%-5d N=%-6d runs=%d/%d rate=%.4f%%" % (p, K, N, Rk, R, 100 * K / N))
print("A burst p=30 stationary:")
for b in (5, 10, 20, 40, 80):
    K, N, R, Rk = rate_of("src", "burst", 0.30, b, "stationary")
    print("  beta=%-3g k=%-5d N=%-6d runs=%d/%d rate=%.3f%%" % (b, K, N, Rk, R, 100 * K / N))
print("A epoch/perstage:")
for arm in ("epoch", "perstage"):
    for p in (0.30, 0.50):
        K, N, R, Rk = rate_of(arm, "independent", p)
        print("  %-9s p=%.2f k=%-5d N=%-6d runs=%d/%d rate=%.3f%%" % (arm, p, K, N, Rk, R, 100 * K / N))

# =====================================================================
# Scenario B
# =====================================================================
brows = rows(DATA / "scenario_b_runs.csv")
bcfg = collections.defaultdict(list)
for r in brows:
    if r.get("kind", "scenario_b") in ("scenario_b", "main", ""):
        bcfg[r["config"]].append(r)
bmeta = S_["scenario_b"]["configs"]
print("B configs:", len(bcfg), "runs each:", sorted(set(len(v) for v in bcfg.values())))
for cfg, meta in bmeta.items():
    rs = bcfg.get(cfg)
    if not rs:
        fails.append(("B missing config " + cfg, 0, 1))
        continue
    check("B %s n_runs" % cfg, len(rs), meta["n_runs"], 0)
    if "mean_hours" in meta:
        for key, col in (("classic_pq_unprotected_s", "classic_pq_unprotected_s"),
                         ("kappa_gt180_s", "kappa_gt180_s"),
                         ("mismatch_stuck_forwarding_s", "mismatch_stuck_forwarding_s"),
                         ("dataplane_down_s", "dataplane_down_s"),
                         ("frozen_s", "frozen_s"), ("one_stopped_s", "one_stopped_s"),
                         ("osk_age_gt180_s", "osk_age_gt180_s")):
            got = math.fsum(f(r, col) for r in rs) / len(rs) / 3600.0
            check("B %s %s" % (cfg, key), got, meta["mean_hours"].get(key), 1e-4)
    # invariants
    for r in rs:
        if f(r, "frozen_s") > f(r, "one_stopped_s") + 1e-6:
            fails.append(("B frozen>one_stopped " + cfg, f(r, "frozen_s"),
                          f(r, "one_stopped_s")))
        if f(r, "transport_key_age_gt_180_s") > 1e-9:
            fails.append(("B tk>180 " + cfg, f(r, "transport_key_age_gt_180_s"), 0))
        if f(r, "max_transport_key_age_s") > 180.0 + 1e-6:
            fails.append(("B max tk age " + cfg, f(r, "max_transport_key_age_s"), 180))
        total5 = (f(r, "classic_pq_unprotected_s") + f(r, "kappa_gt180_s")
                  + f(r, "mismatch_stuck_forwarding_s") + f(r, "dataplane_down_s")
                  + f(r, "healthy_residual_s"))
        if abs(total5 - 86400.0) > 1e-2:
            fails.append(("B 5-seg sum " + cfg, total5, 86400.0))
        if "pair" in cfg and not ("pair" in cfg and f(r, "frozen_s") == f(r, "one_stopped_s")):
            pass
    if "pair" in cfg:
        bad = sum(1 for r in rs if abs(f(r, "frozen_s") - f(r, "one_stopped_s")) > 1e-6)
        check("B %s paired frozen==one" % cfg, bad, 0, 0)
    # never counts
    nnever = sum(1 for r in rs if int(f(r, "never_mode")) == 1)
    check("B %s n_never" % cfg, nnever, meta.get("n_never"), 0)
    # totals vs meta
    tot = meta.get("totals", {})
    for col, tkey in (("n_crashes", "n_crashes"),
                      ("n_crashes_with_outage", "n_crashes_with_outage"),
                      ("n_erasures", "n_erasures"),
                      ("erasures_with_outage", "erasures_with_outage")):
        got = sum(f(r, col) for r in rs)
        check("B %s total %s" % (cfg, tkey), got, tot.get(tkey), 1e-6)
    # baseline deterministic
    if cfg == "baseline":
        for col in ("decision_points", "psk_writes", "wg_keypair_replacements"):
            vals = {f(r, col) for r in rs}
            check("B baseline deterministic " + col, len(vals), 1, 0)

# paired crash window / independent conversion
p1 = bcfg["crash-pair-1.00/h"]
pc_total = sum(f(r, "n_crashes") for r in p1)
pc_out = sum(f(r, "n_crashes_with_outage") for r in p1)
print("paired 1/h: pair crashes %d, with outage %d (%.2f%%), down mean %.4f h, stuck mean %.4f h, frozen %.3f h"
      % (pc_total, pc_out, 100 * pc_out / pc_total,
         math.fsum(f(r, "dataplane_down_s") for r in p1) / len(p1) / 3600,
         math.fsum(f(r, "mismatch_stuck_forwarding_s") for r in p1) / len(p1) / 3600,
         math.fsum(f(r, "frozen_s") for r in p1) / len(p1) / 3600))
i1 = bcfg["crash-ind-1.00/h"]
ic = sum(f(r, "n_crashes") for r in i1)
io = sum(f(r, "n_crashes_with_outage") for r in i1)
print("indep 1/h: crashes %d, with outage %d (%.1f%%), down %.2f h, stuck %.2f h, frozen %.3f h, one_stopped %.3f h"
      % (ic, io, 100 * io / ic,
         math.fsum(f(r, "dataplane_down_s") for r in i1) / len(i1) / 3600,
         math.fsum(f(r, "mismatch_stuck_forwarding_s") for r in i1) / len(i1) / 3600,
         math.fsum(f(r, "frozen_s") for r in i1) / len(i1) / 3600,
         math.fsum(f(r, "one_stopped_s") for r in i1) / len(i1) / 3600))

# =====================================================================
# Sensitivity
# =====================================================================
srows = rows(DATA / "sensitivity_v4_runs.csv")
sg = collections.defaultdict(list)
for r in srows:
    sg[(r["kind"], r["setting"], r["config"])].append(r)
print("Sensitivity groups:", len(sg))
for key in (("write_fault", "D=0,f=0.01", "baseline"),
            ("write_fault", "D=0,f=0.01", "crash-ind-0.20/h"),
            ("write_fault", "D=0.5,f=0", "crash-ind-0.20/h"),
            ("write_fault", "reorder", "crash-ind-0.20/h"),
            ("downtime_sigma", "sigma=1.2", "crash-ind-1.00/h"),
            ("downtime_sigma", "sigma=0", "crash-pair-1.00/h")):
    rs = sg.get(key, [])
    if not rs:
        fails.append(("sens missing " + str(key), 0, 1))
        continue
    down = math.fsum(f(r, "dataplane_down_s") for r in rs) / len(rs) / 3600
    stuck = math.fsum(f(r, "mismatch_stuck_forwarding_s") for r in rs) / len(rs) / 3600
    fail = math.fsum(f(r, "psk_write_failures") for r in rs) / len(rs)
    reo = math.fsum(f(r, "write_reorders") for r in rs)
    close = math.fsum(f(r, "write_close_pairs") for r in rs)
    print("  %-14s %-16s %-18s n=%d down=%.3f h stuck=%.3f h fail=%.2f reorders=%.0f close=%.0f"
          % (key[0], key[1], key[2], len(rs), down, stuck, fail, reo, close))

# =====================================================================
# Latency
# =====================================================================
lat = rows(DATA / "sensitivity_v4_latency.csv")
lg = collections.defaultdict(list)
for r in lat:
    lg[(float(r["latency_s"]), r["channel"], float(r["beta"]))].append(r)
print("Latency cells:")
for key in sorted(lg):
    rs = lg[key]
    N = sum(int(f(r, "cycles")) for r in rs)
    K = sum(int(f(r, "erased_cycles")) for r in rs)
    wsum = sum(f(r, "window_sum_s") for r in rs)
    att = sum(f(r, "attempts") for r in rs)
    print("  L=%-4g %-11s beta=%-4g k=%d/%d (%.3f%%) Wmean=%.2f att=%.2f"
          % (key[0], key[1], key[2], K, N, 100 * K / N, wsum / N, att / N))

# =====================================================================
# Experiments
# =====================================================================
exp = json.loads(EXP.read_text(encoding="utf-8"))
print("Experiments present:", {k: exp[k].get("present") for k in ("e1", "e2", "e3", "e4", "e5", "e6")})
if exp["e1"].get("present"):
    vals = [float(r["outage_s"]) for r in exp["e1"]["runs"]]
    print("  E1 outage: min %.3f max %.3f mean %.3f" % (min(vals), max(vals), math.fsum(vals) / len(vals)))
    hs = [float(r["last_hs_age_a_s"]) for r in exp["e1"]["runs"]]
    lag = [float(r["t0_minus_hs_a_s"]) for r in exp["e1"]["runs"]]
    rec = [float(r["recovery_s"]) for r in exp["e1"]["runs"]]
    print("  E1 last-hs %.1f-%.1f lag %.1f-%.1f recovery %.1f-%.1f"
          % (min(hs), max(hs), min(lag), max(lag), min(rec), max(rec)))
if exp["e4"].get("present"):
    tr = exp["e4"]["trials"]
    print("  E4 trials %d, ping-failing %d, baseline n %d" % (
        len(tr), sum(1 for r in tr if int(r.get("ping_fail_count", 0)) > 0),
        sum(1 for r in tr if r["offset"] == "baseline")))
    for off in ("baseline", "pre", "inflight", "post"):
        vv = sorted(float(r["duration_s"]) for r in tr if r["offset"] == off)
        ex = sum(1 for r in tr if r["offset"] == off and int(r.get("extra_retry", 0)) == 1)
        print("    %-8s n=%2d median=%.3f extra=%d" % (off, len(vv), S.percentile(vv, 0.5), ex))
if exp["e5"].get("present"):
    for variant in ("plain", "delayed", "delayed200"):
        rs = [r for r in exp["e5"]["trials"] if r["variant"] == variant]
        K = sum(int(r["final_is_old"]) for r in rs)
        lo, hi = S.wilson_interval(K, len(rs))
        print("  E5 %-9s k=%d/%d (%.1f%%) Wilson [%.2f, %.2f]%%"
              % (variant, K, len(rs), 100 * K / len(rs), 100 * lo, 100 * hi))

print()
print("checks passed: %d; known differences: %d; failures: %d"
      % (ok, len(known), len(fails)))
if known:
    print("Known differences (not failures; see notes/stats-report.md):")
    for item in known[:20]:
        print("  KNOWN", item)
    if len(known) > 20:
        print("  ... %d more known differences" % (len(known) - 20))
for item in fails[:25]:
    print("  FAIL", item)
strict = "--strict" in sys.argv[1:]
bad = bool(fails) or (strict and bool(known))
print("result:", "FAIL" if bad else "OK",
      "(--strict treats known differences as failures)" if strict else "")
sys.exit(1 if bad else 0)
