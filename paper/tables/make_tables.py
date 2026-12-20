#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the data-driven table floats of the paper.

Outputs (all in paper/tables/):
    tab_sens.tex         Scenario A, independent-loss scan (source arm)
    tab_burst.tex        Scenario A, burst-length scan, phase, per-stage attempts
    tab_sim.tex          Scenario B, 14 configurations, 24 h budget with CIs
    tab_sensitivity.tex  downtime sigma and write-pipeline sensitivity
    tab_experiments.tex  E1-E6 summary (Measured filled from macros)

Every data cell is emitted from data/scenario_a_runs.csv,
data/scenario_a_cycles.csv, data/scenario_b_runs.csv,
data/sensitivity_v4_runs.csv, data/sim_v4_summary.json and
experiments/results/summary.json.  The reading and statistics code is shared
with make_numbers.py (same data layer; run-level cluster bootstrap, exact
zero-cell bounds).  Numbers in captions are macros from generated/numbers.tex
where a value is a data result; source constants (120/180/60 s) are typed.

Usage: python paper/tables/make_tables.py
"""
import math
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_numbers as M  # noqa: E402
from make_numbers import (fint, fl, pct, fnum, getv, read_rows,  # noqa: E402
                          ScenarioA, ScenarioB, load_exp, WARNINGS)

OUT = HERE

BURST_BETAS = (5.0, 10.0, 20.0, 40.0, 80.0)
P_LEVELS = (0.0, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50)


def _rate_nd(rate):
    return 3 if rate < 0.01 else 2


def rate_cell(cs, dagger="0.000$^{\\dagger}$"):
    """Erasure-rate cell: percent number with cluster-bootstrap CI, or a
    dagger for a zero cell (the run-level upper bound is in the footnote)."""
    if cs["k"] == 0:
        return dagger
    nd = _rate_nd(cs["rate"])
    return M.pct_ci(cs["rate"], cs["boot_lo"], cs["boot_hi"], nd)


def runs_cell(cs):
    return "%s/%s" % (fint(cs["any_k"]), fint(cs["R"]))


def _cell_or_die(A, **kw):
    c = A.select(**kw)
    if not c.R:
        raise SystemExit("missing Scenario A cell %r" % (kw,))
    return c.summary()


def _zero_bound_pct(R):
    return 100.0 * M.S.zero_event_upper(R)


# ==========================================================================
# tab_sens
# ==========================================================================
def tab_sens(A):
    rows = []
    zeros = []
    for p in P_LEVELS:
        cs = _cell_or_die(A, arm="src", channel="independent", p=p)
        if cs["k"] == 0:
            zeros.append((p, cs))
        rows.append(
            "%s & %s & %s & %s & %s & %s & %s & %s & %s \\\\"
            % (("%g" % (100 * p)), fint(cs["N"]), fint(cs["k"]),
               runs_cell(cs), rate_cell(cs), fl(cs["win_mean"], 2),
               fl(cs["win_p95"], 1), fl(cs["win_max"], 1),
               fl(cs["att_mean"], 2)))

    foot = ""
    if zeros:
        R = zeros[0][1]["R"]
        Ns = {cs["N"] for _, cs in zeros}
        same_design = (all(cs["R"] == R for _, cs in zeros)
                       and len(Ns) == 1)
        if same_design:
            foot = (
                "\\par\\vspace{2pt}\n"
                "\\begin{minipage}{\\linewidth}\\scriptsize\n"
                "$^{\\dagger}$Zero cells ($p=0,5,10\\%$): 0 erased cycles in "
                "\\numZeroRuns\\ runs (\\numZeroCycles\\ cycles each). The "
                "exact one-sided 95\\% upper bound on the per-run probability "
                "of any erasure is $1-0.05^{1/R}=$ \\numZeroRunUpperPct\\% "
                "($R=1{,}000$). A two-sided cycle-level Wilson limit "
                "(\\numZeroNaiveCycleUpperPct\\%) is not a run-level "
                "statement: folded to a run under independence it is "
                "\\numZeroWilsonRunEquivPct\\% (about "
                "\\numZeroWilsonRatio$\\times$ the exact run-level bound, "
                "slightly conservative); the exact bound corresponds to about "
                "\\numZeroCycleEquivPct\\% per cycle.\n"
                "\\end{minipage}\n")
        else:
            foot = (
                "\\par\\vspace{2pt}\n"
                "\\begin{minipage}{\\linewidth}\\scriptsize\n"
                "$^{\\dagger}$Zero cell: 0 erased cycles in $R$ runs; the exact "
                "one-sided 95\\% upper bound on the per-run probability of any "
                "erasure is $1-0.05^{1/R}$.\n"
                "\\end{minipage}\n")

    head = r"""% GENERATED FILE -- do not edit.  Emitted by paper/tables/make_tables.py.
\begin{table*}[!tp]
\caption{Scenario~A, source-derived arm: \numRunsA{} one-hour runs per cell;
erased cycles, runs with an erasure, rate [run-level cluster bootstrap $95\%$
CI], mean/$p_{95}$/max $W$ per cycle, mean transmissions (``att.''). $W$: earliest
retirement to next completion or first erasure; floor \numWinFloor\,s, nominal
ceiling \numWinCap\,s $=\Trej-\Treq$; observed max \numFortyWinMax\,s up to $p=40\%$,
\numFiftyWinMax\,s at $p=50\%$. At $p=0$: \numPZeroAttMean{} transmissions
($L=0.5$\,s exceeds the first retry delay). Pointwise within-model intervals;
data \code{scenario\_a\_*.csv}.}
\label{tab:sens}
\centering
\footnotesize
\setlength{\tabcolsep}{4pt}
\renewcommand{\arraystretch}{0.93}
\begin{tabular}{@{}rrrrrrrrr@{}}
\toprule
$p$ (\%) & cycles & erased & runs & rate (\%) [95\% CI] & mean $W$ (s) & $p_{95}$ (s) & max $W$ (s) & att. \\
\midrule
"""
    tail = "\n\\bottomrule\n\\end{tabular}\n" + foot + "\\end{table*}\n"
    return head + "\n".join(rows) + tail


# ==========================================================================
# tab_burst
# ==========================================================================
def tab_burst(A):
    # ---- main beta scan at p = 10, 20, 30 (stationary)
    body = []
    zero_cells = []
    for beta in BURST_BETAS:
        cells = []
        for p in (0.10, 0.20, 0.30):
            cs = _cell_or_die(A, arm="src", channel="burst", p=p, beta=beta,
                              phase="stationary")
            if cs["k"] == 0:
                zero_cells.append(cs)
            cells.append(cs)
        parts = ["%g" % beta]
        for cs in cells:
            parts.append("%s/%s" % (fint(cs["k"]), fint(cs["N"])))
            parts.append(runs_cell(cs))
            parts.append(rate_cell(cs))
        body.append(" & ".join(parts) + " \\\\")

    zero_note = ""
    if zero_cells:
        R0 = zero_cells[0]["R"]
        zb = _zero_bound_pct(R0)
        if all(c["R"] == R0 for c in zero_cells):
            zero_note = (
                "$^{\\dagger}$Zero cell: 0 erased cycles in %s runs; exact "
                "one-sided 95\\% upper bound on the per-run probability of "
                "any erasure $1-0.05^{1/R}=%s\\%%$ ($R=%s$). "
                % (fint(R0), fl(zb, 2), fint(R0)))
        else:
            zero_note = ("$^{\\dagger}$Zero cell: 0 erased cycles; exact one-sided "
                         "95\\% upper bound on the per-run probability is "
                         "$1-0.05^{1/R}$. ")

    head = r"""% GENERATED FILE -- do not edit.  Emitted by paper/tables/make_tables.py.
\begin{table*}[!tp]
\caption{Scenario~A, bursty channel: $\beta$ scanned at $10$, $20$ and $30\%$
loss; \numRunsBurst{} one-hour runs per cell, stationary phase. Entry:
erased/cycles, runs with an erasure, rate [cluster bootstrap $95\%$ CI]. At
$p=30\%$, $\beta=10$\,s: mean down $10$\,s, mean up \numBurstTenUpS\,s, mean cycle
\numBurstTenCycleS\,s. Phase and per-stage attempts are in the text; pointwise within-model
intervals; data \code{scenario\_a\_*.csv}.}
\label{tab:burst}
\centering
\footnotesize
\setlength{\tabcolsep}{3pt}
\renewcommand{\arraystretch}{0.93}
\begin{tabular}{@{}r|ccc|ccc|ccc@{}}
\toprule
 & \multicolumn{3}{c}{$p=10\%$} & \multicolumn{3}{c}{$p=20\%$} & \multicolumn{3}{c}{$p=30\%$} \\
\cmidrule(lr){2-4}\cmidrule(lr){5-7}\cmidrule(lr){8-10}
$\beta$ (s) & erased/cycles & runs & rate (\%) [95\% CI] & erased/cycles & runs & rate (\%) [95\% CI] & erased/cycles & runs & rate (\%) [95\% CI] \\
\midrule
"""
    tail = "\n\\bottomrule\n\\end{tabular}\n"
    foot = ""
    if zero_note:
        foot = ("\n\\par\\vspace{2pt}\n"
                "\\begin{minipage}{\\linewidth}\\scriptsize\n"
                + zero_note + "\n\\end{minipage}\n")
    return head + "\n".join(body) + tail + foot + "\\end{table*}\n"


# ==========================================================================
# tab_delta
# ==========================================================================
def tab_delta(A):
    rows = []
    zero_cells = []
    for p in (0.30, 0.50):
        for arm, name in (("src", "source-derived"),
                          ("perstage", "perstage"),
                          ("epoch", "epoch")):
            cs = _cell_or_die(A, arm=arm, channel="independent", p=p)
            if cs["k"] == 0:
                zero_cells.append(cs)
            rows.append(
                "%s & %s & %s & %s & %s & %s & %s \\\\"
                % (("%g" % (100 * p)), name, fint(cs["N"]), fint(cs["k"]),
                   runs_cell(cs), rate_cell(cs), fl(cs["win_mean"], 2)))
    foot = ""
    if zero_cells:
        R = zero_cells[0]["R"]
        foot = (
            "\n\\par\\vspace{2pt}\n"
            "\\begin{minipage}{\\linewidth}\\scriptsize\n"
            "$^{\\dagger}$Zero cell: 0 erased cycles in "
            f"{fint(R)} runs; exact one-sided 95\\% upper bound on the "
            "per-run probability of any erasure $1-0.05^{1/R}=$ "
            "\\numZeroRunUpperPct\\% "
            f"($R={fint(R)}$). The two-sided cycle-level Wilson limit "
            "(\\numZeroNaiveCycleUpperPct\\%) is not a run-level statement; "
            "folded to a run under independence it is "
            "\\numZeroWilsonRunEquivPct\\% (about "
            "\\numZeroWilsonRatio$\\times$ the exact bound, slightly "
            "conservative).\n"
            "\\end{minipage}\n")
    head = r"""% GENERATED FILE -- do not edit.  Emitted by paper/tables/make_tables.py.
\begin{table*}[!tp]
\caption{Three retransmission readings at $30\%$ and $50\%$ independent loss
(\numRunsA{} one-hour runs per cell): source-derived (two-stage), perstage
(the earlier v3 reading, responder retransmits \code{RespHello} on a timer),
and epoch (one attempt = three messages, joint success $(1-p)^3$, monotone
index). Rate: erased/cycles with run-level cluster bootstrap $95\%$ interval;
mean $W$ over cycles (ratio of per-run window sums for perstage/epoch).
$^{\dagger}$0 erased cycles in $R$ runs: exact one-sided 95\% run-level upper
bound \numZeroRunUpperPct\% ($R=1{,}000$); the cycle-level Wilson limit
(\numZeroNaiveCycleUpperPct\%) is not a run-level statement (folded to a run
under independence it is \numZeroWilsonRunEquivPct\%, about
\numZeroWilsonRatio$\times$ the exact bound). Pointwise
within-model intervals. Data: \code{data/scenario\_a\_*.csv}.}
\label{tab:delta}
\centering
\footnotesize
\setlength{\tabcolsep}{3.5pt}
\begin{tabular}{@{}rlrrrrr@{}}
\toprule
$p$ (\%) & arm & cycles & erased & runs & rate (\%) [95\% CI] & mean $W$ (s) \\
\midrule
"""
    return head + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}\n" + foot + "\\end{table*}\n"


# ==========================================================================
# tab_sim
# ==========================================================================
def _sim_group(info):
    kind = info.get("kind")
    if kind == "baseline":
        return 0
    if kind == "never":
        return 1
    if kind == "crash":
        return 2 if info.get("mode") == "independent" else 3
    if kind == "block":
        return 4
    return 5


def _sim_label(label, info):
    kind = info.get("kind")
    if kind == "baseline":
        return "baseline"
    if kind == "never":
        q = info.get("q")
        qs = ("%g\\%%" % (100 * q)) if q is not None else "?"
        return "never negotiated, $q=%s$, %s" % (
            qs, info.get("never_kind") or "?")
    if kind == "crash":
        rate = info.get("rate")
        rs = ("%.2f" % rate) if rate is not None else "?"
        if info.get("mode") == "independent":
            return "crash, one peer, $%s$\\,h$^{-1}$" % rs
        return "crash, both peers, $%s$\\,h$^{-1}$" % rs
    if kind == "block":
        return ("control port blocked, permanent"
                if info.get("block") == "perm"
                else "control port blocked, transient")
    if kind == "mixed":
        return "mixed"
    return label


def _cim(stat, scale=1.0 / 3600.0, nd=2):
    if stat is None:
        return "--"
    return "\\cim{%s}{%s}{%s}" % (fl(stat["mean"] * scale, nd),
                                  fl(stat["lo"] * scale, nd),
                                  fl(stat["hi"] * scale, nd))


def tab_sim(B):
    rows = []
    last_group = None
    order = B.order()
    for label in order:
        info = B.info[label]
        grp = _sim_group(info)
        if last_group is not None and grp != last_group:
            rows.append("\\midrule")
        last_group = grp
        cells = []
        for key in ("classic", "kappa", "mismatch_stuck", "down", "frozen",
                    "one_stopped", "osk_gt180"):
            cells.append(_cim(B.stat(label, key)))
        rows.append("%s & %s \\\\" % (_sim_label(label, info),
                                      " & ".join(cells)))

    head = r"""% GENERATED FILE -- do not edit.  Emitted by paper/tables/make_tables.py.
\providecommand{\cim}[3]{#1\,{\scriptsize[#2,\, #3]}}
\begin{table*}[!tp]
\caption{Scenario~B: \numRunsB{} runs of $24$\,h per configuration; hours per
$24$\,h, mean [run-level bootstrap $95\%$ CI]; \emph{conditional scenario
outputs} (5\% loss; crash rates per peer or per pair per hour; log-normal
downtime median $300$\,s, $\sigma=0.8$, shared by the pair; pair-level never
draws). ``both/$\ge1$ stopped'': no/at least one daemon evaluating deadlines
(equal in the both-peers arm); ``OSK$>180$'': forwarding on an \OSK{} older
than $180$\,s; ``mismatch'': stuck disagreement (normal $\approx0.5$\,s
split-write transient, \numBaseMismatchTotalHours\,h/24\,h at baseline, folded
into ``healthy''). No data-plane key exceeds $180$\,s (replay invariant);
``never'' hours $=$ realised fraction $\times24$\,h. Data:
\code{scenario\_b\_runs.csv}.}
\label{tab:sim}
\centering
\footnotesize
\setlength{\tabcolsep}{2.0pt}
\renewcommand{\arraystretch}{0.93}
\begin{tabular}{@{}lrrrrrrr@{}}
\toprule
configuration & no PQ & $\kappa>180$ & mismatch & down & both stopped & $\ge 1$ stopped & OSK$>180$ \\
\midrule
"""
    tail = "\n\\bottomrule\n\\end{tabular}\n\\end{table*}\n"
    return head + "\n".join(rows) + tail


# ==========================================================================
# tab_sensitivity
# ==========================================================================
def _sens_groups():
    """Load sensitivity_v4_runs.csv and group runs by (kind, setting, config).

    Returns a list of (info_dict, metrics_dict, n_runs).  Metrics are means
    with run-level bootstrap 95% intervals."""
    if not M.SENS_RUNS.exists():
        raise SystemExit("missing %s -- run data/sim_v4.py first"
                         % M.SENS_RUNS.name)
    rows = read_rows(M.SENS_RUNS)
    if not rows:
        raise SystemExit("empty %s" % M.SENS_RUNS.name)
    cols = set(rows[0].keys())
    factor_candidates = ("kind", "setting", "config", "scenario", "arm",
                         "label", "condition", "variant", "case", "group")
    factor_cols = [c for c in factor_candidates if c in cols]
    keys = list(factor_cols)
    if not keys:
        raise SystemExit("sensitivity_v4_runs.csv has no setting/config column")
    groups = {}
    for r in rows:
        k = tuple(r.get(c, "") for c in keys)
        groups.setdefault(k, []).append(r)

    def mean_ci(rs, aliases):
        vals = []
        for r in rs:
            v = fnum(getv(r, *aliases))
            if v is not None:
                vals.append(v)
        if not vals:
            return None
        b = M.S.cluster_bootstrap_mean(vals, nboot=M.NBOOT, seed=M.SEED)
        return {"mean": b["estimate"], "lo": b["lo"], "hi": b["hi"],
                "n": len(vals)}

    metric_defs = (
        ("down", M.B_METRIC_ALIASES["down"]),
        ("mismatch_stuck", M.B_METRIC_ALIASES["mismatch_stuck"]),
        ("kappa", M.B_METRIC_ALIASES["kappa"]),
        ("osk_gt180", M.B_METRIC_ALIASES["osk_gt180"]),
        ("frozen", M.B_METRIC_ALIASES["frozen"]),
        ("one_stopped", M.B_METRIC_ALIASES["one_stopped"]),
        ("write_fail", M.B_METRIC_ALIASES["psk_write_failures"]),
        ("write_reorder", M.B_METRIC_ALIASES["write_reorder"]),
        ("psk_writes", M.B_METRIC_ALIASES["psk_writes"]),
    )
    out = []
    for k, rs in groups.items():
        info = dict(zip(keys, k))
        metrics = {}
        for name, aliases in metric_defs:
            metrics[name] = mean_ci(rs, aliases)
        out.append((info, metrics, len(rs)))
    return out


def tab_sensitivity():
    groups = _sens_groups()
    lat = M.load_latency_cells()

    def hours_cell(m):
        if m is None:
            return "--"
        return "\\cim{%s}{%s}{%s}" % (fl(m["mean"] / 3600.0, 2),
                                      fl(m["lo"] / 3600.0, 2),
                                      fl(m["hi"] / 3600.0, 2))

    def count_cell(m, nd=2):
        if m is None:
            return "--"
        return "\\cim{%s}{%s}{%s}" % (fl(m["mean"], nd), fl(m["lo"], nd),
                                      fl(m["hi"], nd))

    def cfg_short(name):
        info = M._parse_config_key(name)
        if info["kind"] == "baseline":
            return "baseline"
        if info["kind"] == "crash":
            mode = "one peer" if info["mode"] == "independent" else "both peers"
            return "%s, %.2f/h" % (mode, info["rate"] or 0.0)
        return name

    sigma = [g for g in groups
             if (g[0].get("kind", "").startswith("downtime")
                 or g[0].get("setting", "").startswith("sigma"))]
    write = [g for g in groups if g not in sigma]

    def sigma_order(g):
        info = g[0]
        cfg = info.get("config", "")
        setting = info.get("setting", "")
        try:
            sv = float(setting.split("=")[1])
        except Exception:
            sv = 0.0
        return (0 if "ind" in cfg else 1 if "pair" in cfg else 2, sv)

    def write_order(g):
        info = g[0]
        cfg = info.get("config", "")
        order = {"D=0,f=0": 0, "D=0.5,f=0": 1, "D=0,f=0.01": 2,
                 "D=0.5,f=0.01": 3, "reorder": 4}
        return (0 if cfg == "baseline" else 1,
                order.get(info.get("setting", ""), 9))

    sigma = sorted(sigma, key=sigma_order)
    write = sorted(write, key=write_order)
    keep_write = {
        ("crash-ind-0.20/h", "D=0,f=0"),
        ("crash-ind-0.20/h", "D=0,f=0.01"),
        ("crash-ind-0.20/h", "D=0.5,f=0.01"),
        ("crash-ind-0.20/h", "reorder"),
    }
    write = [g for g in write
             if (g[0].get("config", ""), g[0].get("setting", ""))
             in keep_write]
    # latency sensitivity is described in the prose; no latency rows in the
    # table (page budget)
    lat = []

    tabs = []
    if sigma:
        rows = []
        for info, m, _n in sigma:
            rows.append("%s, %s & %s & %s & %s & %s & %s & %s \\\\"
                        % (cfg_short(info.get("config", "")),
                           info.get("setting", ""),
                           hours_cell(m["down"]),
                           hours_cell(m["mismatch_stuck"]),
                           hours_cell(m["kappa"]),
                           hours_cell(m["osk_gt180"]),
                           hours_cell(m["frozen"]),
                           hours_cell(m["one_stopped"])))
        tabs.append(
            "\\begin{tabular}{@{}lrrrrrr@{}}\n"
            "\\toprule\n"
            "\\multicolumn{7}{@{}l}{\\emph{Downtime shape (log-normal, median "
            "$300$\\,s) at the highest crash rate}}\\\\\n"
            "setting & down & stuck mismatch & $\\kappa>180$ & "
            "OSK$>180$ & both stopped & $\\ge 1$ stopped \\\\\n"
            "\\midrule\n" + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}")

    if write:
        rows = []
        for info, m, _n in write:
            rows.append("%s, %s & %s & %s & %s & %s & %s & %s \\\\"
                        % (cfg_short(info.get("config", "")),
                           info.get("setting", ""),
                           hours_cell(m["down"]),
                           hours_cell(m["mismatch_stuck"]),
                           hours_cell(m["kappa"]),
                           hours_cell(m["osk_gt180"]),
                           count_cell(m["write_fail"]),
                           count_cell(m["write_reorder"])))
        tabs.append(
            "\\begin{tabular}{@{}lrrrrrr@{}}\n"
            "\\toprule\n"
            "\\multicolumn{7}{@{}l}{\\emph{Write pipeline: delay $D$ (s) and "
            "per-write failure probability $f$}}\\\\\n"
            "setting & down & stuck mismatch & $\\kappa>180$ & "
            "OSK$>180$ & write fail. & reorders \\\\\n"
            "\\midrule\n" + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}")

    if lat:
        rows = []
        zero_lat = []
        for c in lat:
            if c["k"] == 0:
                zero_lat.append(c)
                rate_s = "0.000$^{\\dagger}$"
            else:
                rate_s = M.pct_ci(c["rate"], c["boot_lo"], c["boot_hi"],
                                  3 if c["rate"] < 0.01 else 2)
            ch_s = ("independent" if c["channel"] == "independent"
                    else "burst, $\\beta=%g$\\,s" % c["beta"])
            rows.append("%g & %s & %s & %s & %s & %s & %s & %s \\\\"
                        % (c["L"], ch_s, fint(c["N"]), fint(c["k"]),
                           "%s/%s" % (fint(c["any_k"]), fint(c["R"])),
                           rate_s,
                           fl(c["win_mean"], 2)
                           if c["win_mean"] is not None else "--",
                           fl(c["att_mean"], 2)
                           if c["att_mean"] is not None else "--"))
        lat_foot = ""
        if zero_lat:
            R0 = zero_lat[0]["R"]
            lat_foot = (
                "\n\\par\\vspace{2pt}\n"
                "\\begin{minipage}{\\linewidth}\\scriptsize\n"
                "$^{\\dagger}$Zero cell: 0 erased cycles in %s runs; exact "
                "one-sided 95\\% upper bound on the per-run probability of any "
                "erasure $1-0.05^{1/R}=%s\\%%$ ($R=%s$).\n"
                "\\end{minipage}\n" % (fint(R0), fl(_zero_bound_pct(R0), 2),
                                      fint(R0)))
        tabs.append(
            "\\begin{tabular}{@{}lrrrrrrr@{}}\n"
            "\\toprule\n"
            "\\multicolumn{8}{@{}l}{\\emph{One-way latency $L$ at $p=30\\%$, "
            "source arm}}\\\\\n"
            "$L$ (s) & channel & cycles & erased & runs & rate (\\%) [95\\% CI] "
            "& mean $W$ (s) & att. \\\\\n"
            "\\midrule\n" + "\n".join(rows)
            + "\n\\bottomrule\n\\end{tabular}" + lat_foot)

    body = "\n\\smallskip\n".join(tabs)

    head = r"""% GENERATED FILE -- do not edit.  Emitted by paper/tables/make_tables.py.
\providecommand{\cim}[3]{#1\,{\scriptsize[#2,\, #3]}}
\begin{table*}[!tp]
\caption{Sensitivity: downtime $\sigma$ at $1.00$\,h$^{-1}$ (one and both
peers); write pipeline at one-peer $0.20$\,h$^{-1}$ (baseline values in text).
Mean [run-level bootstrap $95\%$ CI]: hours per $24$\,h; write failures and
reorders per run. Conditional scenario outputs, not measured distributions.
Data: \code{data/sensitivity\_v4\_runs.csv}.}
\label{tab:sensitivity}
\centering
\footnotesize
\setlength{\tabcolsep}{3pt}
\renewcommand{\arraystretch}{0.93}
"""
    tail = "\n\\end{table*}\n"
    return head + body + tail


# ==========================================================================
# tab_experiments
# ==========================================================================
def tab_experiments(exp):
    rows = r"""E1: PSK write on one side & Outage at the keypair deadline, not at the write. \emph{Falsifier}: traffic stops at the write. & Outage \numEOneOutageMin--\numEOneOutageMax\,s after write over \numEOneRuns\ runs; last hs \numEOneLastHsMin--\numEOneLastHsMax\,s old; recovery \numEOneRecoveryMin--\numEOneRecoveryMax\,s \\
E2: one daemon killed & Survivor erases; tunnel stops at the installed keypair's rejection deadline (within two keypairs); default logs empty. \emph{Falsifier}: no erasure, outage at erasure, nonzero logs. & Erase \numETwoEraseMin--\numETwoEraseMax\,s; down \numETwoWindowMin--\numETwoWindowMax\,s later (total \numETwoTotalMin--\numETwoTotalMax\,s); last hs \numETwoLastHsMin--\numETwoLastHsMax\,s; \numETwoLogBytes{} B logs \\
E3: control port blocked on ingress & Same shape with both daemons alive; recovery after unblocking. \emph{Falsifier}: outage before erasure, no recovery, nonzero logs. & Erase \numEThreeEraseMin--\numEThreeEraseMax\,s; down \numEThreeTotalMin--\numEThreeTotalMax\,s after block; last hs \numEThreeHandshakeMin--\numEThreeHandshakeMax\,s; recovery \numEThreeRecoveryMin--\numEThreeRecoveryMax\,s; \numEThreeLogBytes{} B logs \\
E4: write racing an in-flight handshake & Only an in-flight write costs one rekey timeout. \emph{Falsifier}: extra retry pre/post, none in flight, or a stuck tunnel. & \numEFourComplete/\numEFourTrials{} complete, \numEFourTimeout{} timeouts; in-flight \numEFourWinMed\,s vs baseline \numEFourBaseMed\,s ($+$\numEFourWinGap\,s); extra retry \numEFourExtraWin/\numEFourWinN{} (pre \numEFourExtraPre/\numEFourPreN, post \numEFourExtraPost/\numEFourPostN); \numEFourPingFail/\numEFourTrials{} ping fails incl.\ \numEFourBasePingFail{} baseline \\
E5: back-to-back \code{wg set} & Request order does not determine the installed value. \emph{Falsifier}: newer write always wins in plain trials. & Older won \numEFivePlainK/\numEFivePlainN{} plain (\numEFivePlainPct\%, 95\% CI \numEFivePlainLo--\numEFivePlainHi), \numEFiveDelayedK/\numEFiveDelayedN{} at 50\,ms, \numEFiveDelayedTwoHundredK/\numEFiveDelayedTwoHundredN{} at 200\,ms \\
E6: both daemons stopped & Tunnel forwards, PSKs unchanged, \OSK{} age $>180$\,s, logs empty. \emph{Falsifier}: down, PSK change, or nonzero logs. & Forwarded \numESixObserveS\,s; PSKs equal and unchanged; \OSK{} \numESixOskAgeS--\numESixOskAgeHi\,s old; \numESixRekeyCount{} rekeys; \numESixLogBytes{} B logs (one run) \\
E7: real binary under logged loss & Two-stage retransmission and erasure on the real binary (Table~\ref{tab:loss}); concurrent initiation under loss is outside the model. \emph{Falsifier}: wrong retransmitted type, spontaneous \code{RespHello}, second \OSK{} write after duplicate \code{InitConf}, or a loss path outside the source machine. & Clean (\numESevenCleanRuns): \numESevenCleanPkts{} transmissions first handshake, second \numESevenCleanSecondMin--\numESevenCleanSecondMax, B completions \numESevenCleanInterval\,s apart; targeted (\numESevenTargetedRuns/type, \numESevenTargetedRecovered/\numESevenTargetedTotal{} recovered): InitHello +\numESevenHelloRetryMin--\numESevenHelloRetryMax\,s, RespHello +\numESevenRespRetryMin--\numESevenRespRetryMax\,s, InitConf +\numESevenConfRetryMin--\numESevenConfRetryMax\,s, EmptyData ack +\numESevenEmptyAckMin--\numESevenEmptyAckMax\,s / retry +\numESevenEmptyRetryMin--\numESevenEmptyRetryMax\,s; long (\numESevenInstances{} serial): raw \numESevenRawCycles{} boundaries merge to \numESevenLongCycles{} cycles; \numESevenLongErased{} erased (\numESevenLongRatePct\%, four-instance cluster interval \numESevenLongRateLo--\numESevenLongRateHi\%), \numESevenLongEraseEvents{} events; \numESevenErasedBothDir/\numESevenBothDirCycles{} erased in dual-initiation cycles, \numESevenErasedSingleDir/\numESevenSingleDirCycles{} in single-direction; \numESevenDaemonErrors{} protocol-error log lines \\
E8: restart and sessionless state & Restarted daemons keep old \OSK{} with no erasure timer, tunnel forwards, logs empty; release converges. \emph{Falsifier}: erasure before a post-restart handshake, tunnel down, nonzero logs. & Both restarted, blocked \numEEightBlockSeconds\,s: \numEEightBlockPingPolls{} polls, old \OSK{} age $>$\numEEightBlockEndAgeS\,s, 0\,B logs; release: shared new \OSK{} after \numEEightTimeToShared\,s; single restart: \numEEightObserveSeconds\,s, age $>$\numEEightOldAgeEnd\,s, \numEEightInitHelloAttemptsB{} InitHello, 0\,B \\
E9: reference monitor and write patch & Monitor flags the precursor silent states after one grace period plus detection latency; patch records write outcome, including failure. \emph{Falsifier}: an unalerted window, a silent failed write, or a false alarm. & Both stopped: BOTH\_STOPPED +\numENineBothDelay\,s (\numENineBothOk/\numENineBothPolls{} polls, old \OSK{} age \numENineBothAge\,s, 0\,B logs); single restart: SESSIONLESS +\numENineSessDelay\,s (\numENineSessOk/\numENineSessPolls{} polls, age \numENineSessAge\,s, 0\,B); failed \code{wg set}: exit \numENineFailExit, WRITE\_FAILED +\numENineFailDelay\,s; baseline records exit 0; \emph{false alarm}: SESSIONLESS +\numENineFalseSessDelay\,s in writefail while $\kappa\approx\numENineFalseSessAge\,$s (A's handshake completed, its write failed) \\"""
    head = r"""% GENERATED FILE -- do not edit.  Emitted by paper/tables/make_tables.py.
\begin{table*}[!tp]
\caption{E1--E9 on one host (namespaces, veth, \WG{} 6.8, \RP{} v0.2.3; E9 uses
a write-log patch of v0.2.3). Measured = macros from the committed summaries;
ranges are per-run min--max ($n>1$); not a deployment distribution. E5 is a
per-trial Wilson interval and a kernel micro-benchmark; E7--E9 use a userspace
relay.}
\label{tab:experiments}
\centering
\footnotesize
\setlength{\tabcolsep}{2.5pt}
\renewcommand{\arraystretch}{0.93}
\begin{tabular}{@{}>{\raggedright\arraybackslash}p{2.35cm}>{\raggedright\arraybackslash}p{5.9cm}>{\raggedright\arraybackslash}p{9.25cm}@{}}
\toprule
Experiment & Prediction (falsifier) & Measured \\
\midrule
"""
    tail = "\n\\bottomrule\n\\end{tabular}\n\\end{table*}\n"
    return head + rows + tail


# ==========================================================================
# main
# ==========================================================================
def main():
    A = ScenarioA()
    B = ScenarioB()
    exp = load_exp()
    outputs = {
        "tab_sens.tex": tab_sens(A),
        "tab_burst.tex": tab_burst(A),
        "tab_sim.tex": tab_sim(B),
        "tab_experiments.tex": tab_experiments(exp),
    }
    if M.SENS_RUNS.exists():
        outputs["tab_sensitivity.tex"] = tab_sensitivity()
    else:
        print("WARNING: %s missing; tab_sensitivity.tex not written"
              % M.SENS_RUNS.name)
    for name, text in outputs.items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
        print("wrote: tables/%s" % name)
    if WARNINGS:
        print("WARNINGS:")
        for w in WARNINGS:
            print("  - " + w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
