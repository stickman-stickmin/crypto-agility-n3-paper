#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Emit paper/generated/numbers.tex from the v4 simulation and experiment
artefacts.

Every proportion, hour figure, interval, count and mean quoted in the running
text or in a caption is a macro defined here.  The data layer lives in this
file so that the table generator (make_tables.py) and the figure generator
(paper/figures/make_figures.py) read exactly the same numbers.

Sources (all under repo/):
    data/scenario_a_runs.csv       one row per (arm, channel, beta, p, phase, run)
    data/scenario_a_cycles.csv     one row per cycle (source + epoch arms)
    data/scenario_b_runs.csv       one row per (configuration, run)
    data/sensitivity_v4_runs.csv   one row per (sensitivity setting, run)
    data/sim_v4_summary.json       metadata, config labels, checks
    experiments/results/summary.json  raw E1-E6 values (owned by exp)

Statistical rules (see data/stats.py):
  * the independent unit of Scenario A is the one-hour run (cluster);
  * rates are erased cycles / cycles with a run-level cluster bootstrap 95%
    percentile CI (2,000 resamples, seed 20261213);
  * a zero cell is reported as 0/N cycles and 0/R runs with the exact
    one-sided upper bound 1 - 0.05^(1/R) on the per-run probability of any
    erasure -- never as "unreachable";
  * Scenario B means carry a run-level bootstrap 95% CI; crash conversion is a
    ratio of totals with its own bootstrap CI and an explicit definition;
  * frozen = both daemons stopped, one_stopped = at least one stopped;
  * never-negotiated is a pair-level draw.

Missing input files raise SystemExit.  A missing field emits "??" and is
recorded in the warning list so the build fails loudly rather than silently
quoting a stale number.

Usage: python paper/tables/make_numbers.py [--check]
"""
import csv
import json
import math
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent          # paper/tables
PAPER = HERE.parent
REPO = PAPER.parent
DATA = REPO / "data"
EXP = REPO / "experiments" / "results" / "summary.json"
OUT_TEX = PAPER / "generated"

sys.path.insert(0, str(DATA))
import stats as S  # noqa: E402  (repo/data/stats.py)

A_RUNS = DATA / "scenario_a_runs.csv"
A_CYCLES = DATA / "scenario_a_cycles.csv"
B_RUNS = DATA / "scenario_b_runs.csv"
SENS_RUNS = DATA / "sensitivity_v4_runs.csv"
LAT_RUNS = DATA / "sensitivity_v4_latency.csv"
SUMMARY = DATA / "sim_v4_summary.json"

SEED = 20261213
NBOOT = 2000
CONF = 0.95
P_LEVELS_LOCAL = (0.0, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50)

WARNINGS = []


def warn(msg):
    if msg not in WARNINGS:
        WARNINGS.append(msg)
    return "??"


# ==========================================================================
# low-level helpers
# ==========================================================================
def read_rows(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()}
                for row in csv.DictReader(fh)]


def getv(row, *names, default=None):
    for name in names:
        if name in row:
            v = row[name]
            if v not in ("", "None", "nan", "NaN", "null", "n/a", "NA"):
                return v
    return default


def fnum(value, default=None):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return v


def fnum_required(row, *names):
    v = fnum(getv(row, *names))
    if v is None:
        raise KeyError("none of %r present/numeric in row keys %r"
                       % (names, sorted(row)[:8]))
    return v


def fint(value):
    """Thousands-separated integer for text mode."""
    return "{:,}".format(int(round(float(value))))


def fl(x, nd=2):
    return ("{:." + str(nd) + "f}").format(float(x))


def pct(x, nd=2):
    """x is a fraction; return a percent number without the % sign."""
    return ("{:." + str(nd) + "f}").format(100.0 * float(x))


def auto(x, nd=1):
    """Integer-looking values without decimals, otherwise fixed decimals."""
    x = float(x)
    if abs(x - round(x)) < 1e-9:
        return fint(x)
    return fl(x, nd)


def ci_bracket(lo, hi, nd=2, sep=", "):
    return "[{0}, {1}]".format(fl(lo, nd), fl(hi, nd))


def pct_ci(mean, lo, hi, nd=2):
    """'0.235 [0.179, 0.294]' -- percent numbers, no % signs."""
    return pct(mean, nd) + " [" + pct(lo, nd) + ", " + pct(hi, nd) + "]"


# ==========================================================================
# Scenario A
# ==========================================================================
def _norm_arm(v):
    s = (v or "").strip().lower()
    if s in ("src", "source", "stage", "staged", "source-derived",
             "source_faithful"):
        return "src"
    if s in ("epoch", "coarse", "coarse-epoch"):
        return "epoch"
    if s in ("perstage", "per_stage", "per-stage"):
        return "perstage"
    return s


def _norm_channel(v):
    s = (v or "").strip().lower()
    if s.startswith("burst"):
        return "burst"
    if s in ("", "ind", "independent", "iid", "bernoulli"):
        return "independent"
    return s


def _norm_phase(v):
    s = (v or "").strip().lower()
    if s in ("", "n/a", "na", "none", "null", "-"):
        return "none"
    if s.startswith("stat"):
        return "stationary"
    if s in ("up", "start_up", "start-up", "up_start", "startup"):
        return "up"
    return s


def _norm_p(v):
    p = fnum(v)
    if p is None:
        return None
    if p > 1.0:
        p /= 100.0
    return round(p, 6)


def _norm_beta(v):
    b = fnum(v)
    if b is None:
        return 0.0
    return round(b, 6)


class ScenarioA:
    """Normalised Scenario A rows with cell selection and cluster statistics."""

    def __init__(self):
        if not A_RUNS.exists() and not A_CYCLES.exists():
            raise SystemExit("missing %s and %s -- run data/sim_v4.py first"
                             % (A_RUNS.name, A_CYCLES.name))
        self.cycles = []
        if A_CYCLES.exists():
            for r in read_rows(A_CYCLES):
                self.cycles.append(self._cycle_row(r))
        self.runs = []
        if A_RUNS.exists():
            for r in read_rows(A_RUNS):
                self.runs.append(self._run_row(r))
        else:
            self.runs = self._runs_from_cycles()
        self._assert_consistency()

    # ---- row normalisation ------------------------------------------------
    def _cycle_row(self, r):
        arm = _norm_arm(getv(r, "arm", "source_arm", "model"))
        channel = _norm_channel(getv(r, "channel", "chan", "mode"))
        p = _norm_p(getv(r, "p", "loss", "loss_prob", "loss_pct"))
        beta = _norm_beta(getv(r, "beta", "burst", "burst_s",
                               "burst_mean_s", "mean_burst_s"))
        phase = _norm_phase(getv(r, "phase", "init", "init_phase",
                                 "start_phase"))
        if channel == "independent":
            beta = 0.0
            phase = "none"
        outcome = (getv(r, "outcome", "result", "status", default="") or "").lower()
        if outcome:
            erased = outcome.startswith("eras")
        else:
            erased = bool(int(fnum(getv(r, "erased", "is_erased",
                                         default="0")) or 0))
        w = fnum_required(r, "silent_window_s", "silent_window", "window_s",
                          "w_s", "silent_s")
        ah = fnum(getv(r, "att_hello", "att_init_hello", "att_inithello",
                       "att_hello_n", default="0")) or 0.0
        ar = fnum(getv(r, "att_resp", "att_resp_hello", "att_resphello",
                       "att_resp_n", default="0")) or 0.0
        ac = fnum(getv(r, "att_conf", "att_init_conf", "att_initconf",
                       "att_conf_n", default="0")) or 0.0
        ae = fnum(getv(r, "att_empty", "att_empty_data", "att_emptydata",
                       "att_empty_n", default="0")) or 0.0
        att = fnum(getv(r, "attempts", "attempts_total", "att_total",
                        "transmissions", "tx"))
        if att is None:
            att = ah + ar + ac + ae
        return {
            "arm": arm, "channel": channel, "beta": beta, "p": p,
            "phase": phase, "run": str(getv(r, "run", "run_id", "rep",
                                            "replicate", default="0")),
            "erased": erased, "window": w, "attempts": att,
            "ah": ah, "ar": ar, "ac": ac, "ae": ae,
        }

    def _run_row(self, r):
        arm = _norm_arm(getv(r, "arm", "source_arm", "model"))
        channel = _norm_channel(getv(r, "channel", "chan", "mode"))
        p = _norm_p(getv(r, "p", "loss", "loss_prob", "loss_pct"))
        beta = _norm_beta(getv(r, "beta", "burst", "burst_s",
                               "burst_mean_s", "mean_burst_s"))
        phase = _norm_phase(getv(r, "phase", "init", "init_phase",
                                 "start_phase"))
        if channel == "independent":
            beta = 0.0
            phase = "none"
        cycles = fnum(getv(r, "cycles", "n_cycles", "cycle_count"))
        erased = fnum(getv(r, "erased", "erased_cycles", "k_erased",
                           "n_erased"))
        anyv = getv(r, "any_erasure", "any_erased", "erased_run",
                    "has_erasure")
        if anyv is not None:
            any_e = int(round(float(anyv)))
        elif erased is not None:
            any_e = 1 if erased > 0 else 0
        else:
            any_e = None
        out = {
            "arm": arm, "channel": channel, "beta": beta, "p": p,
            "phase": phase,
            "run": str(getv(r, "run", "run_id", "rep", "replicate",
                            default="0")),
            "cycles": int(round(cycles)) if cycles is not None else None,
            "erased": int(round(erased)) if erased is not None else None,
            "any_erasure": any_e,
            "mean_window_s": fnum(getv(r, "mean_window_s", "window_mean_s",
                                       "mean_w_s")),
            "window_sum_s": fnum(getv(r, "window_sum_s", "window_total_s")),
            "min_window_s": fnum(getv(r, "min_window_s", "window_min_s")),
            "max_window_s": fnum(getv(r, "max_window_s", "window_max_s")),
            "p95_window_s": fnum(getv(r, "p95_window_s", "window_p95_s")),
            "zero_window_cycles": fnum(getv(r, "zero_window_cycles",
                                            "zero_windows")),
            "attempts": fnum(getv(r, "attempts", "attempts_total",
                                  "att_total", "mean_attempts")),
        }
        # per-run per-stage totals: the v4 runs CSV names the summed counts
        # att_hello/att_resp/att_conf/att_empty (the cycle CSV has per-cycle
        # means); accept either naming.
        for key, names in (
                ("ah_sum", ("att_hello_sum", "att_hello_total", "att_hello")),
                ("ar_sum", ("att_resp_sum", "att_resp_total", "att_resp")),
                ("ac_sum", ("att_conf_sum", "att_conf_total", "att_conf")),
                ("ae_sum", ("att_empty_sum", "att_empty_total", "att_empty"))):
            out[key] = fnum(getv(r, *names))
        # fill missing per-run counts from the cycle rows
        if out["cycles"] is None or out["erased"] is None or out["any_erasure"] is None:
            mine = [c for c in self.cycles
                    if (c["arm"], c["channel"], c["beta"], c["p"], c["phase"],
                        c["run"]) == (out["arm"], out["channel"], out["beta"],
                                      out["p"], out["phase"], out["run"])]
            if mine:
                out["cycles"] = len(mine)
                out["erased"] = sum(1 for c in mine if c["erased"])
                out["any_erasure"] = 1 if out["erased"] > 0 else 0
        return out

    def _runs_from_cycles(self):
        groups = {}
        for c in self.cycles:
            key = (c["arm"], c["channel"], c["beta"], c["p"], c["phase"],
                   c["run"])
            g = groups.setdefault(key, {"cycles": 0, "erased": 0})
            g["cycles"] += 1
            g["erased"] += 1 if c["erased"] else 0
        out = []
        for key, g in groups.items():
            out.append({"arm": key[0], "channel": key[1], "beta": key[2],
                        "p": key[3], "phase": key[4], "run": key[5],
                        "cycles": g["cycles"], "erased": g["erased"],
                        "any_erasure": 1 if g["erased"] else 0,
                        "mean_window_s": None, "window_sum_s": None,
                        "attempts": None,
                        "ah_sum": None, "ar_sum": None, "ac_sum": None,
                        "ae_sum": None})
        return out

    def _assert_consistency(self):
        # runs and cycles must agree on k and N when both exist
        if A_RUNS.exists() and A_CYCLES.exists() and self.runs and self.cycles:
            key = lambda d: (d["arm"], d["channel"], d["beta"], d["p"],
                             d["phase"])
            from collections import defaultdict
            rg = defaultdict(lambda: [0, 0, 0])
            for r in self.runs:
                rg[key(r)][0] += 1
                rg[key(r)][1] += r["cycles"] or 0
                rg[key(r)][2] += r["erased"] or 0
            cg = defaultdict(lambda: [0, 0])
            for c in self.cycles:
                cg[key(c)][0] += 1
                cg[key(c)][1] += 1 if c["erased"] else 0
            for k, (R, N, K) in rg.items():
                if k in cg:
                    Nc, Kc = cg[k]
                    if Nc != N:
                        warn("Scenario A cycles count mismatch %s: runs %d vs "
                             "cycles %d" % (k, N, Nc))
                    if Kc != K:
                        warn("Scenario A erased count mismatch %s: runs %d vs "
                             "cycles %d" % (k, K, Kc))

    # ---- selection --------------------------------------------------------
    def select(self, arm="src", channel="independent", p=None, beta=None,
               phase=None):
        def match(d):
            if d["arm"] != arm or d["channel"] != channel:
                return False
            if p is not None and abs(d["p"] - p) > 1e-6:
                return False
            if channel == "burst":
                if beta is not None and abs(d["beta"] - beta) > 1e-6:
                    return False
                if phase is not None and d["phase"] != phase:
                    return False
            return True
        runs = [r for r in self.runs if match(r)]
        cyc = [c for c in self.cycles if match(c)]
        return CellA(runs, cyc, arm=arm, channel=channel, p=p, beta=beta,
                     phase=phase)


class CellA:
    """One Scenario A cell: runs as clusters, cycles for window/attempt means."""

    def __init__(self, runs, cycles, arm, channel, p, beta, phase):
        self.runs = runs
        self.cycles = cycles
        self.arm = arm
        self.channel = channel
        self.p = p
        self.beta = beta
        self.phase = phase
        self.R = len(runs)
        self.N = sum(r["cycles"] for r in runs) if runs else len(cycles)
        self.k = sum(r["erased"] for r in runs) if runs else sum(
            1 for c in cycles if c["erased"])
        self.any_k = sum(1 for r in runs if (r["erased"] or 0) > 0)
        self.events = [r["erased"] or 0 for r in runs]
        self.sizes = [r["cycles"] or 0 for r in runs]
        self.rate = (self.k / self.N) if self.N else 0.0
        self.boot = S.cluster_bootstrap_ratio(self.events, self.sizes,
                                              nboot=NBOOT, seed=SEED)
        self.any = S.any_event_summary(self.events, self.sizes)
        self.deff = S.cluster_design_effect(self.events, self.sizes)
        self._window = None
        self._att = None

    def window(self):
        if self._window is not None:
            return self._window
        w = [c["window"] for c in self.cycles]
        if not w:
            # No per-cycle rows for this arm (epoch/perstage).  Use the
            # per-run sums for an exact per-cycle mean, and the per-run
            # extremes/zero counts where available; p95 of the pooled cycles
            # cannot be recovered from per-run p95s and is left None.
            wsum = [r for r in self.runs
                    if r.get("window_sum_s") is not None and r.get("cycles")]
            if wsum:
                tot_c = sum(r["cycles"] for r in wsum)
                mean = math.fsum(r["window_sum_s"] for r in wsum) / tot_c
                mins = [r["min_window_s"] for r in wsum
                        if r.get("min_window_s") is not None]
                maxs = [r["max_window_s"] for r in wsum
                        if r.get("max_window_s") is not None]
                zeros = [r["zero_window_cycles"] for r in wsum
                         if r.get("zero_window_cycles") is not None]
                zero = int(sum(zeros)) if len(zeros) == len(wsum) else None
                self._window = {
                    "n": tot_c, "mean": mean, "p95": None,
                    "max": max(maxs) if maxs else None,
                    "min": min(mins) if mins else None,
                    "zero": zero,
                    "zero_pct": (100.0 * zero / tot_c
                                 if zero is not None else None),
                    "ranks_only": True,
                }
                return self._window
            means = [r for r in self.runs
                     if r.get("mean_window_s") is not None]
            if not means:
                self._window = {"n": 0, "mean": None, "p95": None,
                                "max": None, "min": None, "zero": None,
                                "zero_pct": None}
                return self._window
            vals = [r["mean_window_s"] for r in means]
            self._window = {
                "n": 0, "mean": sum(vals) / len(vals),
                "p95": None, "max": None, "min": None, "zero": None,
                "zero_pct": None, "ranks_only": True,
            }
            return self._window
        asc = sorted(w)
        n = len(w)
        zero = sum(1 for x in asc if x <= 1e-9)
        self._window = {
            "n": n,
            "mean": math.fsum(w) / n,
            "p95": S.percentile(asc, 0.95),
            "max": asc[-1],
            "min": asc[0],
            "zero": zero,
            "zero_pct": 100.0 * zero / n,
        }
        return self._window

    def attempts(self):
        if self._att is not None:
            return self._att
        cyc = self.cycles
        if cyc:
            n = len(cyc)
            self._att = {
                "n": n,
                "total": math.fsum(c["attempts"] for c in cyc) / n,
                "hello": math.fsum(c["ah"] for c in cyc) / n,
                "resp": math.fsum(c["ar"] for c in cyc) / n,
                "conf": math.fsum(c["ac"] for c in cyc) / n,
                "empty": math.fsum(c["ae"] for c in cyc) / n,
            }
            return self._att
        # fallback: per-run rows.  In the runs CSV `attempts` and the
        # att_* columns are per-run SUMS; divide the totals by total cycles.
        vals = [r for r in self.runs if r.get("cycles")]
        if not vals:
            self._att = {"n": 0, "total": None, "hello": None, "resp": None,
                         "conf": None, "empty": None}
            return self._att
        tot_c = sum(r["cycles"] for r in vals)
        avail = [r for r in vals if r.get("attempts") is not None]
        total = (math.fsum(r["attempts"] for r in avail) / tot_c
                 if avail else None)
        def comp(key):
            if all(r.get(key) is not None for r in vals):
                return math.fsum(r[key] for r in vals) / tot_c
            return None
        hello, resp, conf, empty = (comp("ah_sum"), comp("ar_sum"),
                                    comp("ac_sum"), comp("ae_sum"))
        if total is None and None not in (hello, resp, conf, empty):
            total = hello + resp + conf + empty
        self._att = {
            "n": tot_c, "total": total,
            "hello": hello, "resp": resp, "conf": conf, "empty": empty,
        }
        return self._att

    # convenience for tables
    def summary(self):
        w = self.window()
        a = self.attempts()
        return {
            "R": self.R, "N": self.N, "k": self.k, "any_k": self.any_k,
            "rate": self.rate,
            "boot_lo": self.boot["lo"], "boot_hi": self.boot["hi"],
            "any_wilson_lo": self.any["wilson_lo"],
            "any_wilson_hi": self.any["wilson_hi"],
            "any_cp_lo": self.any["cp_lo"], "any_cp_hi": self.any["cp_hi"],
            "zero_upper_one_sided": self.any["zero_event_upper_one_sided"],
            "zero_upper_two_sided": self.any["zero_event_upper_two_sided"],
            "deff": self.deff,
            "win_mean": w["mean"], "win_p95": w["p95"], "win_max": w["max"],
            "win_min": w["min"], "zero_count": w["zero"],
            "zero_pct": w["zero_pct"],
            "att_mean": a["total"], "att_hello": a["hello"],
            "att_resp": a["resp"], "att_conf": a["conf"],
            "att_empty": a["empty"],
        }


# ==========================================================================
# Scenario B
# ==========================================================================
B_ORDER = [
    "baseline",
    "never-persistent-5pct", "never-persistent-25pct",
    "never-transient-5pct", "never-transient-25pct",
    "crash-ind-0.05/h", "crash-ind-0.20/h", "crash-ind-1.00/h",
    "crash-pair-0.05/h", "crash-pair-0.20/h", "crash-pair-1.00/h",
    "rpblocked-perm", "rpblocked-transient", "mixed",
]

B_METRIC_ALIASES = {
    "classic": ("classic_pq_unprotected_s", "classic_pq_s", "classic_s",
                "classic_forwarding_s"),
    "kappa": ("kappa_gt180_s", "kappa_over_180_s", "kappa_s"),
    "mismatch": ("mismatch_forwarding_s", "mismatch_s",
                 "psk_mismatch_forwarding_s", "mismatch_total_forwarding_s"),
    "mismatch_stuck": ("mismatch_stuck_forwarding_s",
                       "stuck_mismatch_forwarding_s",
                       "mismatch_persistent_forwarding_s"),
    "mismatch_erasure": ("mismatch_erasure_forwarding_s",
                         "erasure_mismatch_forwarding_s"),
    "mismatch_split": ("mismatch_split_forwarding_s",
                       "split_mismatch_forwarding_s"),
    "healthy": ("healthy_forwarding_s", "healthy_s"),
    "healthy_residual": ("healthy_residual_s", "healthy_residual"),
    "down": ("dataplane_down_s", "down_s", "dataplane_down"),
    "frozen": ("frozen_s", "both_stopped_s", "both_down_s"),
    "one_stopped": ("one_stopped_s", "dead_any_s", "stopped_any_s",
                    "any_stopped_s"),
    "osk_gt180": ("osk_age_gt180_s", "osk_age_over_180_s",
                  "osk_age_gt_180_s"),
    "silent": ("silent_s",),
    "max_osk_age": ("max_osk_age_s", "max_psk_age_s",
                    "max_single_psk_age_s", "max_agreed_osk_age_s"),
    "max_kappa": ("max_kappa_s", "max_composition_age_s"),
    "max_tk_age": ("max_transport_key_age_s", "max_keypair_age_s"),
    "tk_gt180": ("transport_key_age_gt_180_s",
                 "transport_key_age_gt_180"),
    "psk_writes": ("psk_writes", "n_psk_writes"),
    "kp_rep": ("wg_keypair_replacements", "keypair_replacements",
               "n_keypair_replacements"),
    "dp": ("decision_points", "distinct_decision_points",
           "n_decision_points"),
    "n_crashes": ("n_crashes", "crash_events", "n_crash_events"),
    "n_out": ("n_crashes_with_outage", "n_crash_outages",
              "crashes_with_outage"),
    "n_outage_intervals": ("n_outage_intervals", "outage_intervals"),
    "n_erase": ("n_erasures", "n_erasure_events", "erasures"),
    "n_erase_out": ("erasures_with_outage", "n_erasures_with_outage"),
    "never": ("never_mode", "never_negotiated", "never"),
    "recovery": ("recovery_s", "recovery"),
    "block_to_erase": ("block_to_erasure_s", "block_to_erase_s"),
    "erase_to_down": ("erasure_to_dataplane_down_s",
                      "erase_to_dataplane_down_s",
                      "erasure_to_down_s"),
    "block_to_down": ("block_to_dataplane_down_s", "block_to_down_s"),
    "write_fail": ("write_failures", "n_write_failures", "write_fail_count"),
    "write_reorder": ("write_reorders", "n_write_reorders",
                      "write_reorder_count"),
    "psk_write_failures": ("psk_write_failures", "write_failures"),
    "write_close_pairs": ("write_close_pairs", "n_write_close_pairs"),
    "reorder_pushes": ("reorder_pushes", "n_reorder_pushes"),
}


def _parse_config_key(name):
    """Best-effort classification of a v4-style config label."""
    s = (name or "").strip().lower()
    out = {"kind": "other", "mode": None, "rate": None, "q": None,
           "never_kind": None, "block": None}
    if s == "baseline" or s.startswith("base"):
        out["kind"] = "baseline"
        return out
    if "never" in s:
        out["kind"] = "never"
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:pct|%)", s)
        if m:
            out["q"] = float(m.group(1)) / 100.0
        if "trans" in s:
            out["never_kind"] = "transient"
        elif "persist" in s:
            out["never_kind"] = "persistent"
        return out
    if "crash" in s or "kill" in s:
        out["kind"] = "crash"
        if "pair" in s or "both" in s or "fleet" in s:
            out["mode"] = "paired"
        elif "ind" in s or "one" in s or "single" in s:
            out["mode"] = "independent"
        m = re.search(r"(\d+(?:\.\d+)?)\s*/\s*h", s)
        if m:
            out["rate"] = float(m.group(1))
        return out
    if "block" in s or "rpblocked" in s:
        out["kind"] = "block"
        out["block"] = "transient" if "trans" in s else "perm"
        return out
    if "mixed" in s:
        out["kind"] = "mixed"
        return out
    return out


class ScenarioB:
    def __init__(self):
        if not B_RUNS.exists():
            raise SystemExit("missing %s -- run data/sim_v4.py first"
                             % B_RUNS.name)
        self.summary = {}
        if SUMMARY.exists():
            try:
                self.summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
            except Exception as exc:  # pragma: no cover
                warn("cannot read %s: %s" % (SUMMARY.name, exc))
        meta_cfgs = {}
        for path in (("scenario_b", "configs"), ("scenario_b",),
                     ("configs",)):
            node = self.summary
            for key in path:
                node = node.get(key, {}) if isinstance(node, dict) else {}
            if isinstance(node, dict) and node and "baseline" in node:
                meta_cfgs = node
                break
        self.meta = meta_cfgs
        self.runs = []
        for r in read_rows(B_RUNS):
            kind = (getv(r, "kind", default="") or "").strip().lower()
            if kind and kind not in ("scenario_b", "main"):
                continue
            label = getv(r, "config", "scenario", "label", "name",
                         "configuration")
            if label is None:
                raise SystemExit("scenario_b_runs.csv has no config column")
            row = {"config": label,
                   "run": str(getv(r, "run", "run_id", "rep", default="0"))}
            for key, names in B_METRIC_ALIASES.items():
                row[key] = fnum(getv(r, *names))
            self.runs.append(row)
        self.by_config = {}
        for r in self.runs:
            self.by_config.setdefault(r["config"], []).append(r)
        self._stat_cache = {}
        # build classification for each config in the data
        self.info = {}
        for label, rs in self.by_config.items():
            info = _parse_config_key(label)
            meta = self.meta.get(label, {}) if isinstance(self.meta, dict) else {}
            if isinstance(meta, dict):
                if str(meta.get("crash_mode") or "").lower() in (
                        "paired", "independent"):
                    info["mode"] = meta["crash_mode"].lower()
                if meta.get("crash_rate") is not None:
                    info["rate"] = float(meta["crash_rate"])
                if meta.get("block_kind") in ("perm", "transient"):
                    info["block"] = meta["block_kind"]
                if meta.get("nominal_q_persistent") not in (None, 0, 0.0):
                    info["q"] = float(meta["nominal_q_persistent"])
                    info["never_kind"] = "persistent"
                    info["kind"] = "never"
                if meta.get("nominal_q_transient") not in (None, 0, 0.0):
                    info["q"] = float(meta["nominal_q_transient"])
                    info["never_kind"] = "transient"
                    info["kind"] = "never"
                if meta.get("q_persistent") not in (None, 0, 0.0):
                    info["q"] = float(meta["q_persistent"])
                    info["never_kind"] = "persistent"
                    info["kind"] = "never"
                if meta.get("q_transient") not in (None, 0, 0.0):
                    info["q"] = float(meta["q_transient"])
                    info["never_kind"] = "transient"
                    info["kind"] = "never"
            self.info[label] = info

    def order(self):
        """Configuration order: the paper's v4 list first, then any extras
        from the data, then metadata-only keys (never used for rows)."""
        order = []
        for k in B_ORDER:
            if k in self.by_config and k not in order:
                order.append(k)
        for k in self.by_config:
            if k not in order:
                order.append(k)
        if isinstance(self.meta, dict):
            for k in self.meta:
                if k in self.by_config and k not in order:
                    order.append(k)
        return order

    def find(self, kind=None, mode=None, rate=None, q=None,
             never_kind=None, block=None):
        for label in self.order():
            info = self.info[label]
            if kind is not None and info["kind"] != kind:
                continue
            if mode is not None and info["mode"] != mode:
                continue
            if rate is not None and (info["rate"] is None
                                     or abs(info["rate"] - rate) > 1e-9):
                continue
            if q is not None and (info["q"] is None
                                  or abs(info["q"] - q) > 1e-9):
                continue
            if never_kind is not None and info["never_kind"] != never_kind:
                continue
            if block is not None and info["block"] != block:
                continue
            return label
        return None

    def rows(self, label):
        return self.by_config.get(label, [])

    def values(self, label, key):
        return [r[key] for r in self.rows(label) if r.get(key) is not None]

    def stat(self, label, key):
        """Mean, 95% run-level bootstrap CI, n; None when no data."""
        ck = (label, key)
        if ck in self._stat_cache:
            return self._stat_cache[ck]
        vals = self.values(label, key)
        if not vals:
            self._stat_cache[ck] = None
            return None
        b = S.cluster_bootstrap_mean(vals, nboot=NBOOT, seed=SEED)
        out = {"mean": b["estimate"], "lo": b["lo"], "hi": b["hi"],
               "n": len(vals), "min": min(vals), "max": max(vals),
               "median": S.percentile(vals, 0.5)}
        self._stat_cache[ck] = out
        return out

    def all_equal(self, label, key):
        vals = self.values(label, key)
        return bool(vals) and max(vals) - min(vals) < 1e-9


# ==========================================================================
# Latency sensitivity (data/sensitivity_v4_latency.csv)
# ==========================================================================
def load_latency_cells():
    """Per-cell latency sensitivity rows, grouped by (L, channel, beta).

    File columns: latency_s, channel, beta, p, phase, run, cycles,
    erased_cycles, any_erasure, window_sum_s, mean_window_s, p95_window_s,
    max_window_s, zero_window_cycles, att_hello, att_resp, att_conf,
    att_empty, attempts, ...
    Returns a list of dicts with cluster-bootstrap rate CI and mean W/attempts.
    """
    if not LAT_RUNS.exists():
        return []
    rows = read_rows(LAT_RUNS)
    groups = {}
    for r in rows:
        L = fnum(getv(r, "latency_s", "latency", "L"))
        ch = _norm_channel(getv(r, "channel", "chan", "mode"))
        beta = _norm_beta(getv(r, "beta", "burst", "burst_s"))
        p = _norm_p(getv(r, "p", "loss"))
        phase = _norm_phase(getv(r, "phase", "init"))
        if ch == "independent":
            beta = 0.0
            phase = "none"
        run = str(getv(r, "run", "run_id", default="0"))
        cycles = int(round(fnum(getv(r, "cycles", "n_cycles"), 0) or 0))
        erased = int(round(fnum(getv(r, "erased_cycles", "erased",
                                      "k_erased"), 0) or 0))
        g = groups.setdefault((L, ch, beta, p, phase), {})
        runrow = g.setdefault(run, {"cycles": cycles, "erased": erased,
                                    "wsum": 0.0, "wsum_ok": True,
                                    "att": 0.0, "att_ok": True})
        runrow["cycles"] = cycles
        runrow["erased"] = erased
        ws = fnum(getv(r, "window_sum_s", "window_total_s"))
        if ws is None:
            meanw = fnum(getv(r, "mean_window_s"))
            ws = meanw * cycles if (meanw is not None and cycles) else None
        if ws is None:
            runrow["wsum_ok"] = False
        else:
            runrow["wsum"] = ws
        at = fnum(getv(r, "attempts", "attempts_total", "att_total"))
        if at is None:
            comps = [fnum(getv(r, k)) for k in ("att_hello", "att_resp",
                                                "att_conf", "att_empty")]
            at = sum(c for c in comps if c is not None)
        if at is None:
            runrow["att_ok"] = False
        else:
            runrow["att"] = at

    out = []
    for (L, ch, beta, p, phase), runs in groups.items():
        keys = sorted(runs, key=lambda x: (len(x), x))
        events = [runs[k]["erased"] for k in keys]
        sizes = [runs[k]["cycles"] for k in keys]
        R = len(keys)
        N = sum(sizes)
        k = sum(events)
        if N <= 0:
            continue
        boot = S.cluster_bootstrap_ratio(events, sizes, nboot=NBOOT, seed=SEED)
        anyv = S.any_event_summary(events, sizes)
        wsum_ok = all(runs[key]["wsum_ok"] for key in keys)
        att_ok = all(runs[key]["att_ok"] for key in keys)
        wmean = (math.fsum(runs[key]["wsum"] for key in keys) / N
                 if wsum_ok else None)
        amean = (math.fsum(runs[key]["att"] for key in keys) / N
                 if att_ok else None)
        out.append({
            "L": L, "channel": ch, "beta": beta, "p": p, "R": R, "N": N,
            "k": k, "any_k": anyv["k_runs"], "rate": k / N,
            "boot_lo": boot["lo"], "boot_hi": boot["hi"],
            "zero_upper": anyv["zero_event_upper_one_sided"],
            "win_mean": wmean, "att_mean": amean,
        })
    out.sort(key=lambda d: (d["L"], d["channel"], d["beta"]))
    return out


def sens_summary():
    """Group sensitivity_v4_runs.csv by (kind, setting, config) and return
    simple means / totals for the write-fault and reorder macros."""
    if not SENS_RUNS.exists():
        return {}
    groups = {}
    for r in read_rows(SENS_RUNS):
        key = (getv(r, "kind", default=""), getv(r, "setting", default=""),
               getv(r, "config", default=""))
        groups.setdefault(key, []).append(r)
    out = {}
    for key, rs in groups.items():
        def meanv(*names):
            vals = []
            for r in rs:
                v = fnum(getv(r, *names))
                if v is not None:
                    vals.append(v)
            return math.fsum(vals) / len(vals) if vals else None

        def sumv(*names):
            vals = []
            for r in rs:
                v = fnum(getv(r, *names))
                if v is not None:
                    vals.append(v)
            return math.fsum(vals) if vals else None

        def maxv(*names):
            vals = []
            for r in rs:
                v = fnum(getv(r, *names))
                if v is not None:
                    vals.append(v)
            return max(vals) if vals else None

        out[key] = {
            "n": len(rs),
            "down": meanv("dataplane_down_s"),
            "stuck": meanv("mismatch_stuck_forwarding_s"),
            "mismatch": meanv("mismatch_forwarding_s"),
            "max_kappa": maxv("max_kappa_s"),
            "fail": meanv("psk_write_failures", "write_failures"),
            "reorders": meanv("write_reorders"),
            "close": meanv("write_close_pairs"),
            "pushes": meanv("reorder_pushes"),
            "sum_reorders": sumv("write_reorders"),
            "sum_pushes": sumv("reorder_pushes"),
            "sum_close": sumv("write_close_pairs"),
        }
    return out


# ==========================================================================
# formatting helpers for the Scenario B macros
# ==========================================================================
def _b_stat(b, key):
    """Return (mean, lo, hi, n) or None."""
    if b is None:
        return None
    return b


# ==========================================================================
# Sensitivity and experiments are loaded lazily; see build_macros().
# ==========================================================================
def load_exp():
    if not EXP.exists():
        return None
    try:
        return json.loads(EXP.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover
        warn("cannot read experiments summary: %s" % exc)
        return None


def _exp_runs(exp, name):
    node = exp.get(name, {}) if isinstance(exp, dict) else {}
    if isinstance(node, dict):
        runs = node.get("runs")
        if isinstance(runs, list):
            return runs
    return []


def _vals(runs, *names):
    out = []
    for r in runs:
        for n in names:
            if n in r and r[n] not in (None, "", "nan", "NaN"):
                v = fnum(r[n])
                if v is not None:
                    out.append(v)
                break
    return out


def _minmaxmean(vals, nd=1):
    if not vals:
        return None, None, None
    return min(vals), max(vals), math.fsum(vals) / len(vals)


def _exp_log_bytes(runs):
    """Combined daemon log bytes across the listed ends and runs."""
    total = 0.0
    found = False
    for r in runs:
        for key in ("log_bytes", "log_bytes_a", "log_bytes_b",
                    "log_bytes_total"):
            if key in r and r[key] not in (None, ""):
                v = fnum(r[key])
                if v is not None:
                    if key == "log_bytes":
                        total += v
                        found = True
                    else:
                        total += v
                        found = True
                    break
    return total if found else None


def _exp_last_hs(runs):
    """'after the last successful WG handshake' values from E2/E3 runs."""
    for names in (("last_hs_to_down_s",),
                  ("last_hs_to_down_a_s",),
                  ("last_hs_to_down_b_s",)):
        vals = _vals(runs, *names)
        if vals:
            return vals
    return []


# ==========================================================================
# Macro construction
# ==========================================================================
def build_macros():
    """Return an ordered dict {macro_name_without_backslash: value_string}."""
    vals = {}
    A = ScenarioA()
    B = ScenarioB()
    exp = load_exp()

    # ---------------- constants / design
    src30 = A.select("src", "independent", p=0.30)
    burst30_10 = A.select("src", "burst", p=0.30, beta=10.0,
                          phase="stationary")
    base_label = B.find(kind="baseline")
    runs_a = src30.R
    runs_burst = burst30_10.R
    runs_b = len(B.rows(base_label)) if base_label else 0
    runs_e = src30.any  # noqa: F841  (kept for clarity)
    vals["numRunsA"] = fint(runs_a) if runs_a else "??"
    vals["numRunsBurst"] = fint(runs_burst) if runs_burst else "??"
    vals["numRunsB"] = fint(runs_b) if runs_b else "??"
    win_cap = 60.0
    vals["numWinCap"] = auto(win_cap, 0)

    # ---------------- Scenario A: independent scan, source arm
    s30 = src30.summary()
    vals["numThirtyCycles"] = fint(s30["N"])
    vals["numThirtyErased"] = fint(s30["k"])
    vals["numThirtyRunsWith"] = fint(s30["any_k"])
    # zero cells of the independent scan (p=0,5,10,...): dedicated macros so
    # the table footnote never mixes a zero-cell bound with the p=30 cell
    zero_cells = []
    for p in P_LEVELS_LOCAL:
        c = A.select("src", "independent", p=p)
        if c.R and c.k == 0:
            zero_cells.append((p, c.summary()))
    if zero_cells:
        zc = zero_cells[0][1]
        zR, zN = zc["R"], zc["N"]
        z_up_frac = S.zero_event_upper(zR)
        z_up = 100.0 * z_up_frac
        z_naive_frac = S.wilson_interval(0, zN)[1]
        z_naive = 100.0 * z_naive_frac
        cyc_per_run = zN / zR
        # Same-unit conversions under an independence approximation.
        cyc_equiv_pct = 100.0 * (1.0 - (1.0 - z_up_frac) ** (1.0 / cyc_per_run))
        wilson_run_pct = 100.0 * (1.0 - (1.0 - z_naive_frac) ** cyc_per_run)
        vals["numZeroRuns"] = fint(zR)
        vals["numZeroCycles"] = fint(zN)
        vals["numZeroRunUpperPct"] = fl(z_up, 2)
        vals["numZeroNaiveCycleUpperPct"] = fl(z_naive, 3)
        vals["numZeroCycleEquivPct"] = fl(cyc_equiv_pct, 3)
        vals["numZeroWilsonRunEquivPct"] = fl(wilson_run_pct, 2)
        vals["numZeroWilsonRatio"] = fl(wilson_run_pct / z_up, 2)
    else:
        for key in ("numZeroRuns", "numZeroCycles", "numZeroRunUpperPct",
                    "numZeroNaiveCycleUpperPct", "numZeroCycleEquivPct",
                    "numZeroWilsonRunEquivPct", "numZeroWilsonRatio"):
            vals[key] = "n/a"
    if s30["k"] == 0:
        vals["numThirtyRunUpperPct"] = vals["numZeroRunUpperPct"]
    else:
        # p=30 is not a zero cell in v5: report the one-sided CP upper bound
        # on the per-run probability of any erasure given the observed count.
        up = 100.0 * S.clopper_pearson_upper(s30["any_k"], s30["R"])
        vals["numThirtyRunUpperPct"] = fl(up, 2)
        vals["numThirtyRunUpperTwoSidedPct"] = fl(
            100.0 * S.clopper_pearson_interval(s30["any_k"], s30["R"])[1], 2)
    w = src30.window()
    a = src30.attempts()
    vals["numThirtyWinMean"] = fl(w["mean"], 2) if w["mean"] is not None else "??"
    vals["numThirtyWinTail"] = fl(w["p95"], 1) if w["p95"] is not None else "??"
    vals["numThirtyWinMax"] = fl(w["max"], 1) if w["max"] is not None else "??"
    vals["numThirtyZeroWinPct"] = fl(w["zero_pct"], 1) if w["zero_pct"] is not None else "??"
    # observed maxima at the high-loss cells (W is not structurally capped at
    # 60 s with split session creation; see the statistical notes in data/stats.py)
    for tag, p, ch, beta in (("Forty", 0.40, "independent", None),
                             ("Fifty", 0.50, "independent", None)):
        c = A.select("src", ch, p=p, beta=beta,
                     phase="stationary" if beta else None)
        ww = c.window() if c.R else None
        vals["num%sWinMax" % tag] = (
            fl(ww["max"], 1) if ww and ww.get("max") is not None else "??")
    for tag, p in (("Forty", 0.40), ("Fifty", 0.50)):
        c = A.select("src", "burst", p=p, beta=10.0, phase="stationary")
        ww = c.window() if c.R else None
        vals["numBurst%sWinMax" % tag] = (
            fl(ww["max"], 1) if ww and ww.get("max") is not None else "??")
    vals["numThirtyAttMean"] = fl(a["total"], 2) if a["total"] is not None else "??"
    for key, mkey in (("numThirtyAttHello", "hello"),
                      ("numThirtyAttResp", "resp"),
                      ("numThirtyAttConf", "conf"),
                      ("numThirtyAttEmpty", "empty")):
        vals[key] = fl(a[mkey], 2) if a[mkey] is not None else "??"

    # W floor: minimum stale window at p=0 (3L with L=0.5 s), from the data
    p0 = A.select("src", "independent", p=0.0)
    w0 = p0.window() if p0.R else None
    vals["numWinFloor"] = (fl(w0["min"], 1)
                           if w0 and w0.get("min") is not None else "??")
    if p0.R:
        a0 = p0.attempts()
        vals["numPZeroAttMean"] = (fl(a0["total"], 2)
                                   if a0["total"] is not None else "??")
        vals["numPZeroAttPerMsg"] = (fl(a0["total"] / 4.0, 2)
                                     if a0["total"] is not None else "??")
        for key, mkey in (("numPZeroAttHello", "hello"),
                          ("numPZeroAttResp", "resp"),
                          ("numPZeroAttConf", "conf"),
                          ("numPZeroAttEmpty", "empty")):
            vals[key] = fl(a0[mkey], 2) if a0[mkey] is not None else "??"
        vals["numPZeroWinMean"] = (fl(w0["mean"], 2)
                                   if w0 and w0["mean"] is not None else "??")
        vals["numPZeroWinMin"] = (fl(w0["min"], 1)
                                  if w0 and w0["min"] is not None else "??")

    for tag, p in (("Forty", 0.40), ("Fifty", 0.50)):
        c = A.select("src", "independent", p=p)
        cs = c.summary() if c.R else None
        if cs is None:
            vals["num%sCycles" % tag] = "??"
            vals["num%sErased" % tag] = "??"
        else:
            vals["num%sCycles" % tag] = fint(cs["N"])
            vals["num%sErased" % tag] = fint(cs["k"])

    # ---------------- Scenario A: burst scan (stationary, p=30% for macros)
    for tag, beta in (("Five", 5.0), ("Ten", 10.0), ("Twenty", 20.0),
                      ("Forty", 40.0), ("Eighty", 80.0)):
        c = A.select("src", "burst", p=0.30, beta=beta, phase="stationary")
        if not c.R:
            vals["numBurst%sErased" % tag] = "??"
            vals["numBurst%sCycles" % tag] = "??"
            continue
        cs = c.summary()
        vals["numBurst%sErased" % tag] = fint(cs["k"])
        vals["numBurst%sCycles" % tag] = fint(cs["N"])
        if tag == "Eighty":
            vals["numBurstEightyRatePct"] = pct(cs["rate"], 2)
            vals["numBurstEightyAttMean"] = fl(cs["att_mean"], 2)
            vals["numBurstEightyAttHello"] = fl(cs["att_hello"], 2)
            vals["numBurstEightyAttResp"] = fl(cs["att_resp"], 2)
            vals["numBurstEightyAttConf"] = fl(cs["att_conf"], 2)
            vals["numBurstEightyAttEmpty"] = fl(cs["att_empty"], 2)
            # model-side suppression of the second initiator in this cell
            sup = []
            for rr in read_rows(A_RUNS):
                if (_norm_arm(getv(rr, "arm")) == "src"
                        and _norm_channel(getv(rr, "channel")) == "burst"
                        and abs(_norm_beta(getv(rr, "beta")) - 80.0) < 1e-6
                        and abs(_norm_p(getv(rr, "p")) - 0.30) < 1e-6
                        and _norm_phase(getv(rr, "phase")) == "stationary"):
                    v = fnum(getv(rr, "suppressed_initiation", "suppressed"))
                    if v is not None:
                        sup.append(int(round(v)))
            if sup:
                vals["numBurstEightySuppressedMean"] = fl(
                    sum(sup) / len(sup), 2)
                vals["numBurstEightySuppressedRuns"] = fint(
                    sum(1 for x in sup if x > 0))
                vals["numBurstEightySuppressedN"] = fint(len(sup))
            else:
                for k in ("numBurstEightySuppressedMean",
                          "numBurstEightySuppressedRuns",
                          "numBurstEightySuppressedN"):
                    vals[k] = "??"
    vals["numBurstTenUpS"] = fl(10.0 * (1.0 - 0.30) / 0.30, 1)
    vals["numBurstTenCycleS"] = fl(10.0 / 0.30, 1)
    b10 = burst30_10.summary() if burst30_10.R else None
    if b10:
        vals["numBurstTenAttHello"] = fl(b10["att_hello"], 2) if b10["att_hello"] is not None else "??"
        vals["numBurstTenAttResp"] = fl(b10["att_resp"], 2) if b10["att_resp"] is not None else "??"
        vals["numBurstTenAttConf"] = fl(b10["att_conf"], 2) if b10["att_conf"] is not None else "??"
        vals["numBurstTenAttEmpty"] = fl(b10["att_empty"], 2) if b10["att_empty"] is not None else "??"
        vals["numBurstTenWinMean"] = fl(b10["win_mean"], 2) if b10["win_mean"] is not None else "??"
    else:
        for key in ("numBurstTenAttHello", "numBurstTenAttResp",
                    "numBurstTenAttConf", "numBurstTenAttEmpty",
                    "numBurstTenWinMean"):
            vals[key] = "??"

    # ---------------- Scenario A: initial phase at p=30%, beta=10 and 80
    for tag, beta in (("Ten", 10.0), ("Eighty", 80.0)):
        for phase, ptag in (("stationary", "Stationary"), ("up", "Up")):
            c = A.select("src", "burst", p=0.30, beta=beta, phase=phase)
            if not c.R:
                vals["numPhase%s%sErased" % (tag, ptag)] = "??"
                continue
            cs = c.summary()
            vals["numPhase%s%sErased" % (tag, ptag)] = "%s/%s" % (
                fint(cs["k"]), fint(cs["N"]))

    # ---------------- Scenario A: epoch comparison
    for tag, p in (("Thirty", 0.30), ("Fifty", 0.50)):
        c = A.select("epoch", "independent", p=p)
        if not c.R:
            vals["numEpoch%sErased" % tag] = "??"
            vals["numEpoch%sCycles" % tag] = "??"
            vals["numEpoch%sRatePct" % tag] = "??"
            continue
        cs = c.summary()
        vals["numEpoch%sErased" % tag] = fint(cs["k"])
        vals["numEpoch%sCycles" % tag] = fint(cs["N"])
        vals["numEpoch%sRatePct" % tag] = pct(
            cs["rate"], 3 if cs["rate"] < 0.01 else 2)

    # ---------------- Scenario A: perstage (old v3) reading
    for tag, p in (("Thirty", 0.30), ("Fifty", 0.50)):
        c = A.select("perstage", "independent", p=p)
        if not c.R:
            vals["numPerstage%sErased" % tag] = "??"
            vals["numPerstage%sCycles" % tag] = "??"
            vals["numPerstage%sRatePct" % tag] = "??"
            continue
        cs = c.summary()
        vals["numPerstage%sErased" % tag] = fint(cs["k"])
        vals["numPerstage%sCycles" % tag] = fint(cs["N"])
        vals["numPerstage%sRatePct" % tag] = pct(
            cs["rate"], 3 if cs["rate"] < 0.01 else 2)

    # derived ratio macros (replaces hand-typed multiples in the prose)
    try:
        src30 = A.select("src", "independent", p=0.30).summary()
        src50 = A.select("src", "independent", p=0.50).summary()
        ps50 = A.select("perstage", "independent", p=0.50).summary()
        ep30 = A.select("epoch", "independent", p=0.30).summary()
        ep50 = A.select("epoch", "independent", p=0.50).summary()
        vals["numPerstageFactorFifty"] = fl(src50["rate"] / ps50["rate"], 0)
        vals["numEpochFactorThirty"] = fl(ep30["rate"] / src30["rate"], 0)
        vals["numEpochFactorFifty"] = fl(ep50["rate"] / src50["rate"], 0)
    except Exception as exc:
        warn("derived ratio macros unavailable: %s" % exc)
        for key in ("numPerstageFactorFifty", "numEpochFactorThirty",
                    "numEpochFactorFifty"):
            vals[key] = "??"

    # ---------------- Scenario B: baseline
    def need(x):
        return x if x is not None else None

    if base_label:
        b = B.rows(base_label)
        for key, names in (
                ("numBaseDecisionPoints", ("dp",)),
                ("numBasePskWrites", ("psk_writes",)),
                ("numBaseKpReplacements", ("kp_rep",))):
            metric = names[0]
            vv = B.values(base_label, metric)
            if not vv:
                vals[key] = "??"
            elif B.all_equal(base_label, metric):
                vals[key] = fint(vv[0])
            else:
                vals[key] = fint(math.fsum(vv) / len(vv))
        mk = B.values(base_label, "max_kappa")
        if not mk:
            mk = B.values(base_label, "max_osk_age")
            if mk:
                warn("baseline: max_kappa_s absent; numBaseMaxKappaMin uses "
                     "max OSK age")
        vals["numBaseMaxKappaMin"] = fl(max(mk) / 60.0, 1) if mk else "??"
        mo = B.values(base_label, "max_osk_age")
        vals["numBaseMaxOskAgeMin"] = fl(max(mo) / 60.0, 1) if mo else "??"
        sm = B.stat(base_label, "mismatch_stuck")
        tm = B.stat(base_label, "mismatch")
        vals["numBaseMismatchStuckHours"] = (
            fl(sm["mean"] / 3600.0, 2) if sm else "??")
        vals["numBaseMismatchTotalHours"] = (
            fl(tm["mean"] / 3600.0, 2) if tm else "??")
    else:
        for key in ("numBaseDecisionPoints", "numBasePskWrites",
                    "numBaseKpReplacements", "numBaseMaxKappaMin"):
            vals[key] = "??"

    # ---------------- Scenario B: never-negotiated arms
    def never_label(q, kind):
        return B.find(kind="never", q=q, never_kind=kind)

    for q, qtag in ((0.05, "Five"), (0.25, "TwentyFive")):
        for kind, ktag in (("persistent", "P"), ("transient", "T")):
            label = never_label(q, kind)
            if not label:
                vals["numRealNever%s%s" % (ktag, qtag)] = "??"
                vals["numNeverHours%s%s" % (ktag, qtag)] = "??"
                continue
            rs = B.rows(label)
            never_rows = [r for r in rs if (r.get("never") or 0) > 0]
            real = 100.0 * len(never_rows) / len(rs) if rs else 0.0
            vals["numRealNever%s%s" % (ktag, qtag)] = fl(real, 1)
            vals["numNever%s%sN" % (ktag, qtag)] = fint(len(never_rows))
            vals["numNever%s%sCnt" % (ktag, qtag)] = "%s/%s" % (
                fint(len(never_rows)), fint(len(rs)))
            st = B.stat(label, "classic")
            vals["numNeverHours%s%s" % (ktag, qtag)] = (
                fl(st["mean"] / 3600.0, 2) if st else "??")
            if kind == "transient":
                rec = [r["recovery"] for r in never_rows
                       if (r.get("recovery") or -1) >= 0]
                if rec:
                    vals["numRecMedian%s%s" % (ktag, qtag)] = fl(
                        S.percentile(rec, 0.5), 1)
                    vals["numRecMax%s%s" % (ktag, qtag)] = fl(max(rec), 1)
                else:
                    vals["numRecMedian%s%s" % (ktag, qtag)] = "??"
                    vals["numRecMax%s%s" % (ktag, qtag)] = "??"

    # ---------------- Scenario B: independent crash arms
    def crash_label(mode, rate):
        return B.find(kind="crash", mode=mode, rate=rate)

    for rate, tag in ((0.05, "Five"), (0.20, "Twenty"), (1.00, "One")):
        label = crash_label("independent", rate)
        if not label:
            for key in ("numIndDown%s" % tag, "numIndMm%s" % tag):
                vals[key] = "??"
            continue
        sd = B.stat(label, "down")
        sm = B.stat(label, "mismatch_stuck")
        smt = B.stat(label, "mismatch")
        vals["numIndDown%s" % tag] = fl(sd["mean"] / 3600.0, 2) if sd else "??"
        vals["numIndMm%s" % tag] = fl(sm["mean"] / 3600.0, 2) if sm else "??"
        vals["numIndMmTotal%s" % tag] = (
            fl(smt["mean"] / 3600.0, 2) if smt else "??")
        if tag == "One":
            sc = B.stat(label, "n_crashes")
            so = B.stat(label, "n_out")
            vals["numIndCrashesOne"] = fl(sc["mean"], 1) if sc else "??"
            vals["numIndOutagesOne"] = fl(so["mean"], 1) if so else "??"
            vals["numIndCrashesNominalOne"] = auto(2.0 * 24.0 * rate, 1)
            rs = B.rows(label)
            num = sum(r["n_out"] or 0 for r in rs)
            den = sum(r["n_crashes"] or 0 for r in rs)
            if den > 0:
                conv = num / den
                vals["numIndConvOnePct"] = fl(100.0 * conv, 0)
                # bootstrap CI for the ratio of totals (extra macro)
                boot = _bootstrap_ratio_rows(rs, "n_out", "n_crashes")
                if boot:
                    vals["numIndConvOneLo"] = fl(100.0 * boot[0], 0)
                    vals["numIndConvOneHi"] = fl(100.0 * boot[1], 0)
            else:
                vals["numIndConvOnePct"] = "??"
                warn("independent crash 1/h: no crashes in n_crashes column; "
                     "conversion undefined")
            sf = B.stat(label, "frozen")
            so2 = B.stat(label, "one_stopped")
            vals["numIndFrozenOne"] = fl(sf["mean"] / 3600.0, 2) if sf else "??"
            vals["numIndOneStoppedOne"] = (
                fl(so2["mean"] / 3600.0, 2) if so2 else "??")
            sk = B.stat(label, "kappa")
            if sk:
                vals["numIndKappaOne"] = fl(sk["mean"] / 3600.0, 2)

    # ---------------- Scenario B: paired crash arms
    for rate, tag in ((0.05, "Five"), (0.20, "Twenty"), (1.00, "One")):
        label = crash_label("paired", rate)
        if not label:
            for key in ("numPairDown%s" % tag, "numPairMm%s" % tag,
                        "numPairKappa%s" % tag, "numPairFrozen%s" % tag):
                vals[key] = "??"
            continue
        sd = B.stat(label, "down")
        sm = B.stat(label, "mismatch_stuck")
        smt = B.stat(label, "mismatch")
        sk = B.stat(label, "kappa")
        sf = B.stat(label, "frozen")
        vals["numPairDown%s" % tag] = fl(sd["mean"] / 3600.0, 2) if sd else "??"
        vals["numPairMm%s" % tag] = fl(sm["mean"] / 3600.0, 2) if sm else "??"
        vals["numPairMmTotal%s" % tag] = (
            fl(smt["mean"] / 3600.0, 2) if smt else "??")
        vals["numPairKappa%s" % tag] = fl(sk["mean"] / 3600.0, 2) if sk else "??"
        vals["numPairFrozen%s" % tag] = fl(sf["mean"] / 3600.0, 2) if sf else "??"
        if tag == "One":
            so = B.stat(label, "one_stopped")
            vals["numPairOneStoppedOne"] = (
                fl(so["mean"] / 3600.0, 2) if so else "??")
            mk = B.values(label, "max_kappa")
            if not mk:
                mk = B.values(label, "max_osk_age")
                if mk:
                    warn("paired 1/h: max_kappa_s absent; numPairMaxAgeOne "
                         "uses max OSK age")
            vals["numPairMaxAgeOne"] = fl(max(mk) / 60.0, 1) if mk else "??"
            mo = B.values(label, "max_osk_age")
            vals["numPairMaxOskAgeOne"] = fl(max(mo) / 60.0, 1) if mo else "??"
            vals["numPairCrashesNominalOne"] = auto(24.0 * rate, 1)
            # paired-arm outages are rare but real: a crash during the ~L
            # split-write window leaves a stuck mismatch, so a WG rekey can
            # fail while both daemons are stopped.
            prs = B.rows(label)
            vals["numPairOutageRunsOne"] = fint(
                sum(1 for r in prs if (r.get("n_out") or 0) > 0))
            vals["numPairStuckRunsOne"] = fint(
                sum(1 for r in prs if (r.get("mismatch_stuck") or 0) > 0))
            dvals = [r["down"] for r in prs if r.get("down") is not None]
            svals = [r["mismatch_stuck"] for r in prs
                     if r.get("mismatch_stuck") is not None]
            vals["numPairMaxDownOneS"] = (
                auto(max(dvals), 0) if dvals else "??")
            vals["numPairMaxDownOneMin"] = (
                fl(max(dvals) / 60.0, 1) if dvals else "??")
            vals["numPairMaxStuckOneS"] = (
                auto(max(svals), 0) if svals else "??")
            # how many pair crashes land on the ~L split-write window
            pc_total = sum(r["n_crashes"] or 0 for r in prs)
            pc_out = sum(r["n_out"] or 0 for r in prs)
            vals["numPairCrashWindowTotal"] = fint(pc_total)
            vals["numPairCrashWindowN"] = fint(pc_out)
            vals["numPairCrashWindowPct"] = (
                fl(100.0 * pc_out / pc_total, 2) if pc_total else "??")

    # ---------------- Scenario B: blocked control port
    blk_perm = B.find(kind="block", block="perm")
    blk_tran = B.find(kind="block", block="transient")
    if blk_perm:
        rs = B.rows(blk_perm)
        b2e = [r["block_to_erase"] for r in rs
               if (r.get("block_to_erase") or -1) >= 0]
        e2d = [r["erase_to_down"] for r in rs
               if (r.get("erase_to_down") or -1) >= 0]
        sd = B.stat(blk_perm, "down")
        vals["numBlockToErase"] = auto(math.fsum(b2e) / len(b2e), 0) if b2e else "??"
        vals["numEraseToDown"] = fl(math.fsum(e2d) / len(e2d), 1) if e2d else "??"
        vals["numBlockPermDownHours"] = fl(sd["mean"] / 3600.0, 2) if sd else "??"
    else:
        for key in ("numBlockToErase", "numEraseToDown", "numBlockPermDownHours"):
            vals[key] = "??"
    if blk_tran:
        rs = B.rows(blk_tran)
        sd = B.stat(blk_tran, "down")
        b2d = [r["block_to_down"] for r in rs
               if (r.get("block_to_down") or -1) >= 0]
        vals["numTransDownHours"] = fl(sd["mean"] / 3600.0, 2) if sd else "??"
        vals["numTransBlockToDownMean"] = (
            auto(math.fsum(b2d) / len(b2d), 0) if b2d else "??")
        vals["numTransBlockToDownMax"] = auto(max(b2d), 0) if b2d else "??"
    else:
        for key in ("numTransDownHours", "numTransBlockToDownMean",
                    "numTransBlockToDownMax"):
            vals[key] = "??"

    # ---------------- write-fault / reorder sensitivity macros
    sens = sens_summary()

    def _sv(kind, setting, config, field, scale=1.0, nd=2):
        g = sens.get((kind, setting, config))
        if not g or g.get(field) is None:
            return "??"
        return fl(g[field] * scale, nd)

    vals["numWriteFailBaseDown"] = _sv("write_fault", "D=0,f=0.01", "baseline",
                                       "down", 1 / 3600.0, 2)
    vals["numWriteFailBaseStuck"] = _sv("write_fault", "D=0,f=0.01",
                                        "baseline", "stuck", 1 / 3600.0, 2)
    vals["numWriteFailBaseFailedWrites"] = _sv(
        "write_fault", "D=0,f=0.01", "baseline", "fail", 1.0, 1)
    vals["numWriteFailBaseMaxKappa"] = _sv(
        "write_fault", "D=0,f=0.01", "baseline", "max_kappa", 1.0, 1)
    vals["numWriteFailCrashDown"] = _sv("write_fault", "D=0,f=0.01",
                                        "crash-ind-0.20/h", "down",
                                        1 / 3600.0, 2)
    vals["numWriteFailCrashStuck"] = _sv("write_fault", "D=0,f=0.01",
                                         "crash-ind-0.20/h", "stuck",
                                         1 / 3600.0, 2)
    vals["numWriteFailCrashFailedWrites"] = _sv(
        "write_fault", "D=0,f=0.01", "crash-ind-0.20/h", "fail", 1.0, 1)
    vals["numWriteDelayBaseDown"] = _sv("write_fault", "D=0.5,f=0",
                                        "baseline", "down", 1 / 3600.0, 2)
    vals["numWriteDelayBaseStuck"] = _sv("write_fault", "D=0.5,f=0",
                                         "baseline", "stuck", 1 / 3600.0, 2)
    vals["numWriteDelayCrashDown"] = _sv("write_fault", "D=0.5,f=0",
                                         "crash-ind-0.20/h", "down",
                                         1 / 3600.0, 2)
    vals["numWriteDelayCrashStuck"] = _sv("write_fault", "D=0.5,f=0",
                                          "crash-ind-0.20/h", "stuck",
                                          1 / 3600.0, 2)
    vals["numWriteDefaultCrashDown"] = _sv("write_fault", "D=0,f=0",
                                           "crash-ind-0.20/h", "down",
                                           1 / 3600.0, 2)
    vals["numWriteDefaultCrashStuck"] = _sv("write_fault", "D=0,f=0",
                                            "crash-ind-0.20/h", "stuck",
                                            1 / 3600.0, 2)
    # close pairs per run at the crash configuration, and the forced-reorder
    # arm (D=0.5, f=0, reorder rule): report what was observed, not a guess
    vals["numWriteClosePairsCrash"] = _sv("write_fault", "D=0,f=0",
                                          "crash-ind-0.20/h", "close", 1.0, 2)
    vals["numWriteClosePairsIndOne"] = _sv("downtime_sigma", "sigma=0.8",
                                           "crash-ind-1.00/h", "close", 1.0, 2)
    g_re = sens.get(("write_fault", "reorder", "crash-ind-0.20/h"))
    if g_re:
        vals["numReorderForcedN"] = fint(g_re["n"])
        vals["numReorderForcedReorders"] = (
            fint(g_re["sum_reorders"])
            if g_re.get("sum_reorders") is not None else "??")
        vals["numReorderForcedPushes"] = (
            fint(g_re["sum_pushes"])
            if g_re.get("sum_pushes") is not None else "??")
        vals["numReorderForcedClosePairs"] = (
            fint(g_re["sum_close"])
            if g_re.get("sum_close") is not None else "??")
    g_df = sens.get(("write_fault", "D=0.5,f=0.01", "crash-ind-0.20/h"))
    if g_df:
        vals["numReorderDelayFailReorders"] = (
            fint(g_df["sum_reorders"])
            if g_df.get("sum_reorders") is not None else "??")

    # ---------------- latency sensitivity (independent and burst beta=10)
    lat_cells = load_latency_cells()
    lat_names = {0.0: "Zero", 0.25: "Quarter", 0.5: "Half", 1.0: "One"}
    if lat_cells:
        def lat_find(L, channel, beta=0.0):
            for c in lat_cells:
                if (abs(c["L"] - L) < 1e-9 and c["channel"] == channel
                        and abs(c["beta"] - beta) < 1e-9):
                    return c
            return None
        for L, name in lat_names.items():
            c = lat_find(L, "independent")
            if c:
                vals["numLatency%sErased" % name] = "%s/%s" % (
                    fint(c["k"]), fint(c["N"]))
                vals["numLatency%sWinMean" % name] = (
                    fl(c["win_mean"], 2) if c["win_mean"] is not None else "??")
                vals["numLatency%sAttMean" % name] = (
                    fl(c["att_mean"], 2) if c["att_mean"] is not None else "??")
                vals["numLatency%sRatePct" % name] = pct(c["rate"], 3)
        for L, name in ((0.5, "Half"), (1.0, "One")):
            c = lat_find(L, "burst", 10.0)
            if c:
                vals["numLatencyBurst%sErased" % name] = "%s/%s" % (
                    fint(c["k"]), fint(c["N"]))
                vals["numLatencyBurst%sWinMean" % name] = (
                    fl(c["win_mean"], 2) if c["win_mean"] is not None else "??")
                vals["numLatencyBurst%sRatePct" % name] = pct(c["rate"], 3)

    # ---------------- experiments
    if exp is None:
        for key in EXP_MACRO_NAMES:
            vals[key] = "??"
        warn("experiments/results/summary.json not found; experiment macros "
             "are ??")
    else:
        vals.update(_experiment_macros(exp))

    # ---------------- E7 (experiments/results/e7/summary.json)
    e7p = REPO / "experiments" / "results" / "e7" / "summary.json"
    e7_defaults = [
        "numESevenCleanRuns", "numESevenCleanPkts", "numESevenCleanEach",
        "numESevenCleanSecondMin", "numESevenCleanSecondMax",
        "numESevenCleanSecondLong", "numESevenCleanSecondByB",
        "numESevenCleanInterval", "numESevenCleanIntervalMin",
        "numESevenCleanIntervalMax", "numESevenTargetedRuns",
        "numESevenTargetedTotal", "numESevenTargetedRecovered",
        "numESevenTargetedExchangesPerSide",
        "numESevenHelloRetry", "numESevenHelloRetryMin", "numESevenHelloRetryMax",
        "numESevenRespRetry", "numESevenRespRetryMin", "numESevenRespRetryMax",
        "numESevenConfRetry", "numESevenConfRetryMin", "numESevenConfRetryMax",
        "numESevenEmptyAck", "numESevenEmptyAckMin", "numESevenEmptyAckMax",
        "numESevenEmptyRetry", "numESevenEmptyRetryMin", "numESevenEmptyRetryMax",
        "numESevenInstances", "numESevenLongCycles", "numESevenLongClosedCycles",
        "numESevenOpenTailCycles", "numESevenOpenTailErased",
        "numESevenLongErased", "numESevenLongEraseEvents",
        "numESevenLongRatePct", "numESevenLongRateLo", "numESevenLongRateHi",
        "numESevenPerInstRateMinPct", "numESevenPerInstRateMaxPct",
        "numESevenLongAttemptsPerCycle", "numESevenLoadMax",
        "numESevenStealTicks", "numESevenLongMinutes",
        "numESevenLongAttHello", "numESevenLongAttResp",
        "numESevenLongAttConf", "numESevenLongAttEmpty",
        "numESevenMergeGap", "numESevenPseudoRemoved", "numESevenPseudoMax",
        "numESevenRawCycles", "numESevenRawRatePct",
        "numESevenBothDirCycles", "numESevenAonlyCycles",
        "numESevenBonlyCycles", "numESevenNoHelloCycles",
        "numESevenSingleDirCycles", "numESevenErasedBothDir",
        "numESevenErasedSingleDir", "numESevenDaemonErrors",
        "numESevenErrExpectedRespConf", "numESevenErrRespConfNoSession",
        "numESevenErrRespHelloNoSession", "numESevenClusterDistinct",
        "numESevenPerInstList",
    ]
    for _k in e7_defaults:
        vals.setdefault(_k, "??")
    try:
        e7 = json.loads(e7p.read_text(encoding="utf-8"))
        cl = e7.get("clean", {})
        tg = e7.get("targeted", {})
        lg = e7.get("long", {})
        if cl.get("n_runs"):
            vals["numESevenCleanRuns"] = fint(cl["n_runs"])
        if cl.get("first_packets_min") is not None:
            vals["numESevenCleanPkts"] = fint(cl["first_packets_min"])
        cnts = cl.get("first_counts") or {}
        if cnts:
            vals["numESevenCleanEach"] = fint(max(cnts.values()))
        if cl.get("second_packets_min") is not None:
            vals["numESevenCleanSecondMin"] = fint(cl["second_packets_min"])
            vals["numESevenCleanSecondMax"] = fint(cl["second_packets_max"])
            vals["numESevenCleanSecondLong"] = fint(cl.get("n_second_longer", 0))
            vals["numESevenCleanSecondByB"] = "B" if cl.get("all_second_by_b") else "mixed"
        if cl.get("cycle_interval_s") is not None:
            vals["numESevenCleanInterval"] = fl(cl["cycle_interval_s"], 2)
            vals["numESevenCleanIntervalMin"] = fl(cl["cycle_interval_min_s"], 2)
            vals["numESevenCleanIntervalMax"] = fl(cl["cycle_interval_max_s"], 2)
        # targeted repeats
        n_runs = [tg[k].get("n_runs", 0) for k in tg if tg[k].get("n_runs")]
        if n_runs:
            vals["numESevenTargetedRuns"] = fint(max(n_runs))
            vals["numESevenTargetedTotal"] = fint(sum(n_runs))
            vals["numESevenTargetedRecovered"] = fint(
                sum(tg[k].get("n_recovered", 0) for k in tg))
        gap_map = (
            ("InitHello", "next_inithello_gap_s", "numESevenHelloRetry"),
            ("RespHello", "next_resphello_gap_s", "numESevenRespRetry"),
            ("InitConf", "next_initconf_gap_s", "numESevenConfRetry"),
            ("EmptyData", "next_emptydata_gap_s", "numESevenEmptyAck"),
            ("EmptyData", "next_initconf_gap_s", "numESevenEmptyRetry"),
        )
        for msg, gkey, macro in gap_map:
            g = (tg.get(msg, {}).get("gaps") or {}).get(gkey)
            if g:
                vals[macro] = fl(g["mean"], 2)
                vals[macro + "Min"] = fl(g["min"], 2)
                vals[macro + "Max"] = fl(g["max"], 2)
        if tg and all(tg[k].get("all_recovered") for k in tg):
            vals["numESevenTargetedExchangesPerSide"] = "1"
        if lg.get("n_instances"):
            vals["numESevenInstances"] = fint(lg["n_instances"])
            vals["numESevenOpenTailCycles"] = fint(lg.get("open_tail_cycles", 0))
            vals["numESevenOpenTailErased"] = fint(lg.get("erased_open_tail_cycles", 0))
            vals["numESevenLongMinutes"] = fl(
                lg.get("total_run_seconds", 0.0) / lg["n_instances"] / 60.0, 1)
        if lg.get("cycles"):
            vals["numESevenLongCycles"] = fint(lg["cycles"])
            vals["numESevenLongClosedCycles"] = fint(lg.get("closed_cycles", 0))
            vals["numESevenLongErased"] = fint(lg["erased_cycles"])
            vals["numESevenLongEraseEvents"] = fint(lg["erasure_events"])
            vals["numESevenLongRatePct"] = fl(
                100.0 * lg["erased_cycles"] / lg["cycles"], 2)
            lo, hi = lg.get("rate_cluster_ci95_pct", [0, 0])
            vals["numESevenLongRateLo"] = fl(lo, 2)
            vals["numESevenLongRateHi"] = fl(hi, 2)
            vals["numESevenPerInstRateMinPct"] = fl(
                lg.get("per_instance_rate_min_pct", 0.0), 2)
            vals["numESevenPerInstRateMaxPct"] = fl(
                lg.get("per_instance_rate_max_pct", 0.0), 2)
            if lg.get("attempts_per_cycle_pooled") is not None:
                vals["numESevenLongAttemptsPerCycle"] = fl(
                    lg["attempts_per_cycle_pooled"], 2)
            abt = lg.get("attempts_by_type_per_cycle_pooled") or {}
            for mkey, macro in (("InitHello", "numESevenLongAttHello"),
                                ("RespHello", "numESevenLongAttResp"),
                                ("InitConf", "numESevenLongAttConf"),
                                ("EmptyData", "numESevenLongAttEmpty")):
                if mkey in abt:
                    vals[macro] = fl(abt[mkey], 2)
            if lg.get("merge_gap_s") is not None:
                vals["numESevenMergeGap"] = fl(lg["merge_gap_s"], 0)
            vals["numESevenPseudoRemoved"] = fint(
                lg.get("merged_duplicate_completions", 0))
            vals["numESevenPseudoMax"] = fl(
                lg.get("pseudo_cycle_max_s", 0.0), 2)
            if lg.get("raw_cycles"):
                vals["numESevenRawCycles"] = fint(lg["raw_cycles"])
                vals["numESevenRawRatePct"] = fl(
                    lg.get("raw_rate_pct", 0.0), 2)
            dirs = lg.get("cycles_by_inithello_dirs") or {}
            if dirs:
                vals["numESevenBothDirCycles"] = fint(dirs.get("both", 0))
                vals["numESevenAonlyCycles"] = fint(dirs.get("a_only", 0))
                vals["numESevenBonlyCycles"] = fint(dirs.get("b_only", 0))
                vals["numESevenNoHelloCycles"] = fint(dirs.get("none", 0))
                vals["numESevenSingleDirCycles"] = fint(
                    dirs.get("a_only", 0) + dirs.get("b_only", 0))
            edirs = lg.get("erased_cycles_by_inithello_dirs") or {}
            if edirs:
                vals["numESevenErasedBothDir"] = fint(edirs.get("both", 0))
                vals["numESevenErasedSingleDir"] = fint(
                    edirs.get("a_only", 0) + edirs.get("b_only", 0))
            errs = lg.get("daemon_errors") or {}
            if errs:
                vals["numESevenDaemonErrors"] = fint(errs.get("total", 0))
                vals["numESevenErrExpectedRespConf"] = fint(
                    errs.get("expected_respconf_got_resphello", 0))
                vals["numESevenErrRespConfNoSession"] = fint(
                    errs.get("respconf_nonexistent", 0))
                vals["numESevenErrRespHelloNoSession"] = fint(
                    errs.get("resphello_nonexistent", 0))
            if lg.get("rate_cluster_distinct_values"):
                vals["numESevenClusterDistinct"] = fint(
                    lg["rate_cluster_distinct_values"])
            pi = lg.get("per_instance") or []
            if pi:
                vals["numESevenPerInstList"] = ", ".join(
                    "%d/%d" % (x["erased_cycles"], x["cycles"]) for x in pi)
            ls = lg.get("load_summary") or {}
            if ls:
                vals["numESevenLoadMax"] = fl(ls.get("load1_max", 0.0), 2)
                vals["numESevenStealTicks"] = fint(
                    ls.get("steal_delta_ticks_total", 0))
    except Exception as exc:
        warn("E7 summary unavailable: %s" % exc)

    # ---------------- single-initiator model control
    sip = DATA / "single_initiator_summary.json"
    si_defaults = [
        "numSingleInitBurstRuns", "numSingleInitBurstCycles",
        "numSingleInitBurstErased", "numSingleInitBurstRatePct",
        "numSingleInitBurstRateLo", "numSingleInitBurstRateHi",
        "numSingleInitBurstAtt", "numSingleInitPZeroRuns",
        "numSingleInitPZeroCycles", "numSingleInitPZeroPeriod",
        "numSingleInitPZeroRetire", "numSingleInitPZeroDie",
        "numSingleInitBurstWindowMax", "numSingleInitBurstWindowMean",
    ]
    for _k in si_defaults:
        vals.setdefault(_k, "??")
    try:
        si = json.loads(sip.read_text(encoding="utf-8"))
        b = si["burst_80_30_stationary"]
        z = si["p0_independent"]
        vals["numSingleInitBurstRuns"] = fint(b["n_runs"])
        vals["numSingleInitBurstCycles"] = fint(b["n_cycles"])
        vals["numSingleInitBurstErased"] = fint(b["n_erased_cycles"])
        vals["numSingleInitBurstRatePct"] = fl(b["rate_pct"], 2)
        vals["numSingleInitBurstRateLo"] = fl(b["cluster_bootstrap_ci95_pct"][0], 2)
        vals["numSingleInitBurstRateHi"] = fl(b["cluster_bootstrap_ci95_pct"][1], 2)
        vals["numSingleInitBurstAtt"] = fl(b["attempts_per_cycle"], 2)
        vals["numSingleInitBurstWindowMax"] = fl(b["window_max_s"], 1)
        vals["numSingleInitBurstWindowMean"] = fl(b["window_mean_s"], 2)
        vals["numSingleInitPZeroRuns"] = fint(z["n_runs"])
        vals["numSingleInitPZeroCycles"] = fint(z["n_cycles"])
        vals["numSingleInitPZeroPeriod"] = fl(z["period_mean_after_first_s"], 1)
        vals["numSingleInitPZeroRetire"] = fl(
            z["retire_offset_mean_after_first_s"], 1)
        vals["numSingleInitPZeroDie"] = fl(z["die_offset_mean_after_first_s"], 1)
    except Exception as exc:
        warn("single-initiator summary unavailable: %s" % exc)

    # ---------------- E8 (experiments/results/e8/summary.json)
    e8p = REPO / "experiments" / "results" / "e8" / "summary.json"
    e8_defaults = [
        "numEEightBlockSeconds", "numEEightBlockEndAgeS", "numEEightBlockPingPolls",
        "numEEightBlockedHello",
        "numEEightPostSeconds", "numEEightTimeToFirstChange",
        "numEEightTimeToShared", "numEEightMismatchSeconds",
        "numEEightMismatchEpisodes", "numEEightLongestMismatch",
        "numEEightNewShared", "numEEightLogBytesBlock",
        "numEEightObserveSeconds", "numEEightOldAgeEnd", "numEEightPingPollsB",
        "numEEightInitHelloAttemptsB", "numEEightLogBytesB",
        "numEEightPostPackets",
    ]
    for _k in e8_defaults:
        vals.setdefault(_k, "??")
    try:
        e8 = json.loads(e8p.read_text(encoding="utf-8"))
        ea = e8.get("a", {})
        eb = e8.get("b", {})
        if ea.get("present"):
            vals["numEEightBlockSeconds"] = fl(ea.get("block_seconds", 0.0), 1)
            vals["numEEightBlockEndAgeS"] = fl(
                ea.get("old_psk_age_at_block_end_s", 0.0), 1)
            vals["numEEightBlockPingPolls"] = fint(ea.get("ping_polls_blocked", 0))
            vals["numEEightBlockedHello"] = fint(ea.get("blocked_packets", 0))
            vals["numEEightPostSeconds"] = fl(ea.get("post_seconds", 0.0), 1)
            if ea.get("time_to_first_change_s") is not None:
                vals["numEEightTimeToFirstChange"] = fl(
                    ea["time_to_first_change_s"], 2)
            if ea.get("time_to_first_shared_new_s") is not None:
                vals["numEEightTimeToShared"] = fl(
                    ea["time_to_first_shared_new_s"], 2)
            if ea.get("mismatch_seconds_after_release") is not None:
                vals["numEEightMismatchSeconds"] = fl(
                    ea["mismatch_seconds_after_release"], 2)
            vals["numEEightMismatchEpisodes"] = fint(
                ea.get("mismatch_episodes", 0))
            vals["numEEightLongestMismatch"] = fl(
                ea.get("longest_mismatch_episode_s", 0.0), 2)
            vals["numEEightNewShared"] = fint(
                ea.get("new_shared_osk_values", 0))
            lb = ea.get("log_bytes_block") or [0, 0]
            vals["numEEightLogBytesBlock"] = fint(max(lb) if lb else 0)
            vals["numEEightPostPackets"] = fint(ea.get("post_release_packets", 0))
        if eb.get("present"):
            vals["numEEightObserveSeconds"] = fl(eb.get("observe_seconds", 0.0), 1)
            vals["numEEightOldAgeEnd"] = fl(eb.get("old_psk_age_at_end_s", 0.0), 1)
            vals["numEEightPingPollsB"] = fint(eb.get("ping_polls", 0))
            vals["numEEightInitHelloAttemptsB"] = fint(
                eb.get("post_inithello_a2b", 0))
            lb = eb.get("log_bytes_end") or [0, 0]
            vals["numEEightLogBytesB"] = fint(lb[0] if lb else 0)
    except Exception as exc:
        warn("E8 summary unavailable: %s" % exc)

    # ---------------- E9 (experiments/results/e9/summary.json)
    e9p = REPO / "experiments" / "results" / "e9" / "summary.json"
    e9_defaults = [
        "numENineInterval", "numENineStopGrace", "numENineRestartGrace",
        "numENineMismatchGrace", "numENineObserveS",
        "numENineBothDelay", "numENineBothAge", "numENineBothAgeRefmon",
        "numENineBothHsAge", "numENineBothPolls", "numENineBothOk",
        "numENineBothLogs",
        "numENineSessDelay", "numENineSessAge", "numENineSessAgeRefmon",
        "numENineSessHsAge", "numENineSessPolls", "numENineSessOk",
        "numENineSessLogs", "numENineSessHello",
        "numENineFailExit", "numENineFailDelay", "numENineFailLogA",
        "numENineBaselineRuns", "numENineBaselineRecords",
        "numENineFailObsS", "numENineFalseSessCount",
        "numENineFalseSessDelay", "numENineFalseSessAge",
        "numENinePrecursorLead",
    ]
    for _k in e9_defaults:
        vals.setdefault(_k, "??")
    try:
        e9 = json.loads(e9p.read_text(encoding="utf-8"))
        m9 = e9.get("meta", {})
        b9 = e9.get("both_stop", {})
        s9 = e9.get("sessionless", {})
        w9 = e9.get("writefail", {})
        if m9.get("interval_s") is not None:
            vals["numENineInterval"] = fl(m9["interval_s"], 1)
            vals["numENineStopGrace"] = fl(m9.get("stop_grace_s", 0.0), 1)
            vals["numENineRestartGrace"] = fl(m9.get("restart_grace_s", 0.0), 1)
            vals["numENineMismatchGrace"] = fl(m9.get("mismatch_grace_s", 0.0), 1)
        if b9.get("present"):
            vals["numENineObserveS"] = fl(b9.get("observe_seconds", 0.0), 1)
            vals["numENineBothDelay"] = fl(b9.get("alert_delay_s", 0.0), 1)
            vals["numENineBothAge"] = fl(
                b9.get("old_shared_age_writes_end_s",
                       b9.get("old_psk_age_end_s", 0.0)), 1)
            vals["numENineBothAgeRefmon"] = fl(
                b9.get("old_shared_age_refmon_end_s", 0.0), 1)
            vals["numENineBothHsAge"] = fl(
                b9.get("old_hs_age_end_s", 0.0), 1)
            vals["numENinePrecursorLead"] = fl(
                b9.get("precursor_lead_s", 0.0), 0)
            vals["numENineBothPolls"] = fint(b9.get("ping_polls", 0))
            vals["numENineBothOk"] = fint(b9.get("ping_ok_both", 0))
            lb = b9.get("daemon_log_bytes") or [0, 0]
            vals["numENineBothLogs"] = fint(max(lb) if lb else 0)
        if s9.get("present"):
            vals["numENineSessDelay"] = fl(s9.get("alert_delay_s", 0.0), 1)
            vals["numENineSessAge"] = fl(
                s9.get("old_shared_age_writes_end_s",
                       s9.get("old_psk_age_end_s", 0.0)), 1)
            vals["numENineSessAgeRefmon"] = fl(
                s9.get("old_shared_age_refmon_end_s", 0.0), 1)
            vals["numENineSessHsAge"] = fl(
                s9.get("old_hs_age_end_s", 0.0), 1)
            vals["numENineSessPolls"] = fint(s9.get("ping_polls", 0))
            vals["numENineSessOk"] = fint(s9.get("ping_ok_both", 0))
            lb = s9.get("daemon_log_bytes") or [0, 0]
            vals["numENineSessLogs"] = fint(max(lb) if lb else 0)
            vals["numENineSessHello"] = fint(s9.get("post_inithello_a2b", 0))
        if w9.get("present"):
            vals["numENineFailExit"] = fint(w9.get("fail_exit_code", 0))
            vals["numENineFailDelay"] = fl(w9.get("alert_delay_from_write_s", 0.0), 2)
            lb = w9.get("daemon_log_bytes") or [0, 0]
            vals["numENineFailLogA"] = fint(lb[0] if lb else 0)
            vals["numENineFailObsS"] = fl(
                w9.get("run_seconds", 0.0), 1)
            vals["numENineFalseSessCount"] = fint(
                w9.get("n_sessionless_alerts", 0))
            vals["numENineFalseSessDelay"] = fl(
                w9.get("sessionless_alert_delay_s", 0.0), 1)
            vals["numENineFalseSessAge"] = fl(
                w9.get("old_shared_age_at_sessionless_alert_s", 0.0), 1)
        ok_runs = sum(1 for d in (b9, s9, w9)
                      if d.get("present") and d.get("baseline_writes_ok"))
        vals["numENineBaselineRuns"] = fint(ok_runs)
        vals["numENineBaselineRecords"] = fint(2 * ok_runs)
    except Exception as exc:
        warn("E9 summary unavailable: %s" % exc)

    # ---------------- extra caption/diagnostic macros (letters only)
    vals.setdefault("numWinFloor", "1.5")
    return vals


def _bootstrap_ratio_rows(rows, num_key, den_key, nboot=NBOOT, seed=SEED):
    """Percentile bootstrap CI for sum(num)/sum(den) over runs."""
    nums = [r.get(num_key) or 0.0 for r in rows]
    dens = [r.get(den_key) or 0.0 for r in rows]
    if not rows or sum(dens) <= 0:
        return None
    import random
    rng = random.Random(seed)
    R = len(rows)
    out = []
    for _ in range(nboot):
        idx = [rng.randrange(R) for _ in range(R)]
        n = math.fsum(nums[j] for j in idx)
        d = math.fsum(dens[j] for j in idx)
        if d > 0:
            out.append(n / d)
    if not out:
        return None
    out.sort()
    return (S.percentile(out, 0.025), S.percentile(out, 0.975))


EXP_MACRO_NAMES = [
    "numEOneRuns", "numEOneOutageMin", "numEOneOutageMax", "numEOneOutageMean",
    "numEOneLastHsMin", "numEOneLastHsMax", "numEOneWriteLagMin",
    "numEOneWriteLagMax", "numEOneRecoveryMin", "numEOneRecoveryMax",
    "numETwoRuns", "numETwoEraseMin", "numETwoEraseMax", "numETwoEraseMean",
    "numETwoWindowMin", "numETwoWindowMax", "numETwoWindowMean",
    "numETwoTotalMin", "numETwoTotalMax", "numETwoTotalMean",
    "numETwoLastHsMin", "numETwoLastHsMax", "numETwoLastHsMean",
    "numETwoLogBytes",
    "numEThreeRuns", "numEThreeEraseMin", "numEThreeEraseMax",
    "numEThreeEraseMean", "numEThreeWindowMin", "numEThreeWindowMax",
    "numEThreeTotalMin", "numEThreeTotalMax",
    "numEThreeHandshakeMin", "numEThreeHandshakeMax",
    "numEThreeRecoveryMin", "numEThreeRecoveryMax", "numEThreeLogBytes",
    "numEFourBaseMed", "numEFourPreMed", "numEFourWinMed", "numEFourPostMed",
    "numEFourWinGap", "numEFourWinN", "numEFourPreN", "numEFourPostN",
    "numEFourExtraWin", "numEFourExtraPre", "numEFourExtraPost",
    "numEFourBaseN", "numEFourTrials", "numEFourPingFail",
    "numEFourBasePingFail", "numEFourComplete", "numEFourTimeout",
    "numEFourHsDisagree",
    "numEFivePlainN", "numEFivePlainK", "numEFivePlainPct",
    "numEFivePlainLo", "numEFivePlainHi",
    "numEFivePlainBlockMin", "numEFivePlainBlockMax",
    "numEFiveDelayedN", "numEFiveDelayedK", "numEFiveDelayedPct",
    "numEFiveDelayedLo", "numEFiveDelayedHi",
    "numEFiveDelayedTwoHundredN", "numEFiveDelayedTwoHundredK",
    "numEFiveDelayedTwoHundredPct",
    "numESixObserveS", "numESixOskAgeS", "numESixLogBytes", "numESixRuns",
]


def _experiment_macros(exp):
    out = {k: "??" for k in EXP_MACRO_NAMES}

    # ---- E1
    e1_runs = _exp_runs(exp, "e1")
    vals = _vals(e1_runs, "outage_s")
    if not vals and isinstance(exp.get("e1"), dict):
        agg = exp["e1"].get("outage_s")
        if isinstance(agg, dict):
            vals = [fnum(x) for x in agg.get("values", []) if fnum(x) is not None]
    if vals:
        lo, hi, mean = _minmaxmean(vals)
        out["numEOneRuns"] = fint(len(vals))
        out["numEOneOutageMin"] = fl(lo, 1)
        out["numEOneOutageMax"] = fl(hi, 1)
        out["numEOneOutageMean"] = fl(mean, 1)
    if e1_runs:
        hs = _vals(e1_runs, "last_hs_age_a_s", "last_hs_age_b_s")
        if hs:
            lo, hi, _ = _minmaxmean(hs)
            out["numEOneLastHsMin"] = fl(lo, 1)
            out["numEOneLastHsMax"] = fl(hi, 1)
        lag = _vals(e1_runs, "t0_minus_hs_a_s", "t0_minus_hs_b_s")
        if lag:
            lo, hi, _ = _minmaxmean(lag)
            out["numEOneWriteLagMin"] = fl(lo, 1)
            out["numEOneWriteLagMax"] = fl(hi, 1)
        rec = _vals(e1_runs, "recovery_s")
        if rec:
            lo, hi, _ = _minmaxmean(rec)
            out["numEOneRecoveryMin"] = fl(lo, 1)
            out["numEOneRecoveryMax"] = fl(hi, 1)

    # ---- E2
    e2_runs = _exp_runs(exp, "e2")
    if e2_runs:
        out["numETwoRuns"] = fint(len(e2_runs))
        for prefix, names, nd in (
                ("numETwoErase", ("kill_to_erase_s",), 1),
                ("numETwoWindow", ("erase_to_down_s",), 1),
                ("numETwoTotal", ("kill_to_down_s",), 1)):
            vv = _vals(e2_runs, *names)
            if vv:
                lo, hi, mean = _minmaxmean(vv)
                out[prefix + "Min"] = fl(lo, nd)
                out[prefix + "Max"] = fl(hi, nd)
                out[prefix + "Mean"] = fl(mean, nd)
        hs = _exp_last_hs(e2_runs)
        if hs:
            lo, hi, mean = _minmaxmean(hs)
            out["numETwoLastHsMin"] = fl(lo, 1)
            out["numETwoLastHsMax"] = fl(hi, 1)
            out["numETwoLastHsMean"] = fl(mean, 1)
        lb = _exp_log_bytes(e2_runs)
        if lb is not None:
            out["numETwoLogBytes"] = fint(lb)

    # ---- E3
    e3_runs = _exp_runs(exp, "e3")
    if e3_runs:
        out["numEThreeRuns"] = fint(len(e3_runs))
        for prefix, names, nd in (
                ("numEThreeErase", ("block_to_erase_s",), 1),
                ("numEThreeWindow", ("erase_to_down_s",), 1),
                ("numEThreeTotal", ("block_to_down_s",), 1)):
            vv = _vals(e3_runs, *names)
            if vv:
                lo, hi, mean = _minmaxmean(vv)
                out[prefix + "Min"] = fl(lo, nd)
                out[prefix + "Max"] = fl(hi, nd)
                if prefix + "Mean" in out:
                    out[prefix + "Mean"] = fl(mean, nd)
        # contract has no E3 total mean; emit only min/max
        hs = _vals(e3_runs, "last_hs_to_down_s", "last_hs_to_down_a_s",
                   "last_hs_to_down_b_s")
        if hs:
            lo, hi, _ = _minmaxmean(hs)
            out["numEThreeHandshakeMin"] = fl(lo, 1)
            out["numEThreeHandshakeMax"] = fl(hi, 1)
        rec = _vals(e3_runs, "recovery_s")
        if rec:
            lo, hi, _ = _minmaxmean(rec)
            out["numEThreeRecoveryMin"] = fl(lo, 1)
            out["numEThreeRecoveryMax"] = fl(hi, 1)
        lb = _exp_log_bytes(e3_runs)
        if lb is not None:
            out["numEThreeLogBytes"] = fint(lb)

    # ---- E4
    e4 = exp.get("e4", {}) if isinstance(exp, dict) else {}
    trials = e4.get("trials") if isinstance(e4, dict) else None
    if isinstance(trials, list) and trials:
        def off_name(r):
            s = str(getv(r, "offset", "offset_label", "condition",
                         default="")).strip().lower()
            if s in ("baseline", "base", "none", "no_write", "nowrite"):
                return "base"
            if s.startswith("pre"):
                return "pre"
            if s in ("inflight", "in_flight", "in-flight", "win", "window",
                     "race"):
                return "win"
            if s.startswith("post"):
                return "post"
            return s

        groups = {"base": [], "pre": [], "win": [], "post": []}
        for r in trials:
            g = groups.get(off_name(r))
            if g is not None:
                g.append(r)
        raw_med = {}
        for key, gname in (("Base", "base"), ("Pre", "pre"),
                           ("Win", "win"), ("Post", "post")):
            rs = groups[gname]
            vv = _vals(rs, "duration_s")
            if not vv:
                continue
            med = S.percentile(vv, 0.5)
            raw_med[key] = med
            out["numEFour%sMed" % key] = fl(med, 2)
            out["numEFour%sN" % key] = fint(len(vv))
            extra = 0
            has_flag = any("extra_retry" in r for r in rs)
            if has_flag:
                extra = sum(1 for r in rs
                            if int(fnum(getv(r, "extra_retry", default="0"))
                                   or 0) == 1)
            else:
                base_vals = _vals(groups["base"], "duration_s")
                base_med = S.percentile(base_vals, 0.5) if base_vals else 0.0
                extra = sum(1 for v in vv if v > base_med + 2.0)
                warn("E4 extra_retry flag absent; derived as duration > "
                     "baseline median + 2 s")
            out["numEFourExtra%s" % key] = fint(extra)
        # gap: prefer the summary's exact medians; else raw computed medians
        gap = e4.get("gap_inflight_minus_baseline_s")
        if gap is None and "Win" in raw_med and "Base" in raw_med:
            gap = raw_med["Win"] - raw_med["Base"]
        if gap is not None:
            out["numEFourWinGap"] = fl(gap, 2)
        # counts reported by analyze_results.py (parsed from the same trials)
        out["numEFourTrials"] = fint(len(trials))
        by_off = e4.get("by_offset", {}) if isinstance(e4, dict) else {}
        base_meta = by_off.get("baseline", {}) if isinstance(by_off, dict) else {}
        base_n = base_meta.get("n")
        if base_n is None:
            base_n = len(groups["base"]) or None
        if base_n is not None:
            out["numEFourBaseN"] = fint(base_n)

        def _trial_ping_fail(rs):
            n = 0
            for r in rs:
                if "ping_fail_count" in r:
                    try:
                        if int(float(r["ping_fail_count"])) > 0:
                            n += 1
                    except (TypeError, ValueError):
                        pass
                elif int(fnum(getv(r, "ping_ok_a2b", default="1")) or 1) == 0 \
                        or int(fnum(getv(r, "ping_ok_b2a", default="1")) or 1) == 0:
                    n += 1
            return n

        ping = e4.get("ping_failing_trials")
        if ping is None:
            ping = _trial_ping_fail(trials)
        out["numEFourPingFail"] = fint(ping)
        pfo = e4.get("ping_failing_by_offset", {})
        bp = pfo.get("baseline") if isinstance(pfo, dict) else None
        if bp is None:
            bp = _trial_ping_fail(groups["base"])
        out["numEFourBasePingFail"] = fint(bp)
        to = e4.get("timeouts")
        if to is not None:
            out["numEFourTimeout"] = fint(to)
            out["numEFourComplete"] = fint(len(trials) - int(to))
        hsd = e4.get("hs_disagree_trials")
        if hsd is not None:
            out["numEFourHsDisagree"] = fint(hsd)
    elif isinstance(e4, dict) and e4.get("by_direction_offset"):
        warn("E4 trials absent; by_direction_offset aggregate present but "
             "medians/extra counts not recomputed")

    # ---- E5
    e5 = exp.get("e5", {}) if isinstance(exp, dict) else {}
    e5_trials = e5.get("trials") if isinstance(e5, dict) else None
    if isinstance(e5_trials, list) and e5_trials:
        def variant_of(r):
            s = str(getv(r, "variant", "arm", "setting", default="")).strip().lower()
            return s
        variants = {}
        for r in e5_trials:
            variants.setdefault(variant_of(r), []).append(r)
        plain_key = None
        for k in variants:
            if "plain" in k and "delay" not in k:
                plain_key = k
                break
        delayed_key = None
        for cand in ("delayed050", "delayed_050", "delayed50", "delayed_50",
                     "delayed50ms", "delay050", "delay50"):
            if cand in variants:
                delayed_key = cand
                break
        if delayed_key is None:
            ds = [k for k in variants if "delay" in k and "200" not in k]
            if ds:
                delayed_key = sorted(ds)[0]
        delayed200_key = None
        for cand in ("delayed200", "delayed_200", "delayed200ms",
                     "delayed200", "delay200"):
            if cand in variants:
                delayed200_key = cand
                break
        if delayed200_key is None:
            ds = [k for k in variants if "delay" in k and "200" in k]
            if ds:
                delayed200_key = sorted(ds)[0]
        for key, vkey, prefix in (("plain", plain_key, "numEFivePlain"),
                                  ("delayed", delayed_key, "numEFiveDelayed"),
                                  ("delayed200", delayed200_key,
                                   "numEFiveDelayedTwoHundred")):
            if vkey is None:
                continue
            rs = variants[vkey]
            flags = [int(fnum(getv(r, "final_is_old", default="0")) or 0)
                     for r in rs]
            N = len(rs)
            K = sum(1 for f in flags if f == 1)
            if N == 0:
                continue
            lo, hi = S.wilson_interval(K, N, CONF)
            out[prefix + "N"] = fint(N)
            out[prefix + "K"] = fint(K)
            out[prefix + "Pct"] = pct(K / N, 1)
            out[prefix + "Lo"] = pct(lo, 2)
            out[prefix + "Hi"] = pct(hi, 2)
            if prefix == "numEFivePlain":
                # per-block heterogeneity (4 blocks of 100 in the plan)
                block_key = None
                for c in ("block", "block_index", "block_id"):
                    if rs and c in rs[0]:
                        block_key = c
                        break
                blocks = {}
                if block_key is not None:
                    for r, f in zip(rs, flags):
                        b = str(getv(r, block_key))
                        blocks.setdefault(b, [0, 0])
                        blocks[b][0] += f
                        blocks[b][1] += 1
                elif N and N % 4 == 0:
                    size = N // 4
                    for bi in range(4):
                        chunk = flags[bi * size:(bi + 1) * size]
                        blocks[str(bi)] = [sum(chunk), len(chunk)]
                    warn("E5 trials have no block column; per-block counts "
                         "derived from four contiguous equal chunks")
                if blocks:
                    ks = [v[0] for v in blocks.values()]
                    out["numEFivePlainBlockMin"] = fint(min(ks))
                    out["numEFivePlainBlockMax"] = fint(max(ks))
    elif isinstance(e5, dict) and e5.get("by_variant"):
        warn("E5 trials absent; by_variant aggregate present but not "
             "independently recomputed")

    # ---- E6
    e6_runs = _exp_runs(exp, "e6")
    if e6_runs:
        out["numESixRuns"] = fint(len(e6_runs))
        obs = _vals(e6_runs, "observe_s", "observation_s", "observe_window_s",
                    "observed_s")
        if not obs and isinstance(exp.get("e6"), dict):
            for k in ("observe_s", "observation_s", "observe_window_s"):
                v = fnum(exp["e6"].get(k))
                if v is not None:
                    obs = [v]
                    break
        if obs:
            out["numESixObserveS"] = auto(min(obs), 1)
        osk = _vals(e6_runs, "osk_age_end_s", "osk_age_s", "osk_age_at_end_s")
        if osk:
            out["numESixOskAgeS"] = auto(min(osk), 1)
        osk_hi = _vals(e6_runs, "osk_age_at_end_hi_s", "osk_age_hi_s")
        if osk_hi:
            out["numESixOskAgeHi"] = auto(min(osk_hi), 1)
        rk = _vals(e6_runs, "wg_rekeys_after_kill")
        if rk:
            out["numESixRekeyCount"] = fint(sum(rk))
        polls = _vals(e6_runs, "ping_polls")
        if polls:
            out["numESixPolls"] = fint(sum(polls))
        plost = _vals(e6_runs, "pings_lost")
        if plost:
            out["numESixPingsLost"] = fint(sum(plost))
        lb = _exp_log_bytes(e6_runs)
        if lb is not None:
            out["numESixLogBytes"] = fint(lb)
    return out


# ==========================================================================
# main
# ==========================================================================
def main():
    vals = build_macros()
    OUT_TEX.mkdir(parents=True, exist_ok=True)
    lines = [
        "% =====================================================================",
        "% GENERATED FILE -- do not edit.",
        "% Emitted by paper/tables/make_numbers.py from data/scenario_a_*.csv,",
        "% data/scenario_b_runs.csv, data/sim_v4_summary.json and",
        "% experiments/results/summary.json.  Every proportion, interval, hour",
        "% figure and count quoted in the text or in a caption is a macro",
        "% defined here; a value that could not be read is emitted as ??.",
        "% =====================================================================",
    ]
    for key in sorted(vals):
        lines.append("\\newcommand{\\%s}{%s}" % (key, vals[key]))
    (OUT_TEX / "numbers.tex").write_text("\n".join(lines) + "\n",
                                        encoding="utf-8", newline="\n")
    print("wrote: generated/numbers.tex (%d macros)" % len(vals))
    if WARNINGS:
        print("WARNINGS (%d):" % len(WARNINGS))
        for w in WARNINGS:
            print("  - " + w)
    else:
        print("no warnings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
