#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Emit `generated/numbers.tex` and `tables/tab_sens.tex` from the artefacts.

WHY THIS EXISTS
    Review v2, S5.4: two table row labels carried "29%" and "27%" as literal
    strings while the paper claimed that no number in it was typed by hand, and
    S5.1: the fig. 1(b) caption stated the direction of a proportion by hand and
    got it backwards.  Both are properties of the *build*, not of the prose, so
    the fix is a generator: every proportion and hour figure that appears in the
    running text or in a caption is a macro defined here from the CSVs and the
    summary JSON, and the loss-sensitivity float is emitted the same way.

WHAT IS *NOT* AUTOMATED
    Counts of source lines, protocol constants (120/130/180 s) and citations.
    Those are read from the pinned tree and checked in Table IV; they are not
    simulation outputs.

Usage: python make_numbers.py
"""
import csv
import json
import math
import pathlib
import statistics

HERE = pathlib.Path(__file__).resolve().parent          # paper/tables
PAPER = HERE.parent                                      # paper
REPO = PAPER.parent                                      # repo root
DATA = REPO / "data"
OUT_TEX = PAPER / "generated"

SCEN_A = DATA / "refresh_v2.csv"
SCEN_A_EXT = DATA / "sensitivity_v2" / "refresh_v2_ext.csv"
SCEN_B = DATA / "downgrade_v2.csv"

Z = 1.96


# ----------------------------------------------------------------- helpers
def wilson(k, n, z=Z):
    if n == 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    s = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c - s) / d, (c + s) / d


def rows(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def pct(x, nd=1):
    return ("%." + str(nd) + "f") % (100.0 * x)


def num(x, nd=0):
    return ("{:,.%df}" % nd).format(x)


def cell(rs, msgs, loss):
    return [r for r in rs if int(r["msgs"]) == msgs
            and abs(float(r["loss"]) - loss) < 1e-9]


def win_stats(rs):
    w = sorted(float(r["silent_window_s"]) for r in rs)
    n = len(w)
    return {
        "n": n,
        "mean": statistics.fmean(w),
        "p95": w[int(0.95 * n)] if n else 0.0,
        "max": max(w) if w else 0.0,
        "zero": sum(1 for x in w if x == 0.0),
        "nonzero": sum(1 for x in w if x != 0.0),
    }


def erased(rs):
    return [r for r in rs if r["outcome"] == "erased"]


def c_eff(k, n, q):
    """Effective attempt capacity: solve q**C = k/n for C."""
    if k == 0 or q >= 1.0:
        return None
    return math.log(k / n) / math.log(q)


def scenario_b(rs, scenario):
    return [r for r in rs if r["scenario"] == scenario]


def mean_of(rs, key):
    vals = [float(r[key]) for r in rs
            if r[key] not in ("", "nan", "None") and float(r[key]) >= 0]
    return statistics.fmean(vals) if vals else 0.0


def median_of(rs, key):
    vals = [float(r[key]) for r in rs
            if r[key] not in ("", "nan", "None") and float(r[key]) >= 0]
    return statistics.median(vals) if vals else 0.0


def max_of(rs, key):
    vals = [float(r[key]) for r in rs
            if r[key] not in ("", "nan", "None")]
    return max(vals) if vals else 0.0


# -------------------------------------------------------------------- main
def main():
    a = rows(SCEN_A)
    ext = rows(SCEN_A_EXT) if SCEN_A_EXT.exists() else []
    b = rows(SCEN_B)
    summary = json.loads((DATA / "sim_v2_summary.json")
                         .read_text(encoding="utf-8"))
    cfgs = summary["scenario_b"]["configs"]

    a3 = cell(a + ext, 3, 0.30)
    a2 = cell(a + ext, 2, 0.30)
    w3 = win_stats(a3)
    w2 = win_stats(a2)
    e3 = len(erased(a3))
    e2 = len(erased(a2))
    q3 = 1 - 0.7 ** 3
    q2 = 1 - 0.7 ** 2

    # ---- sensitivity grid: both arms, all loss levels, one table row each
    levels = sorted({float(r["loss"]) for r in a + ext})
    sens_rows = []
    c_eff_3, c_eff_2 = [], []
    for loss in levels:
        for msgs in (3, 2):
            rs = cell(a + ext, msgs, loss)
            if not rs:
                continue
            w = win_stats(rs)
            k = len(erased(rs))
            n = len(rs)
            q = 1 - (1 - loss) ** msgs
            ce = c_eff(k, n, q)
            if ce is not None and k >= 25:
                (c_eff_3 if msgs == 3 else c_eff_2).append(ce)
            if msgs == 3:
                lo, hi = wilson(k, n)
                sens_rows.append({
                    "loss": loss, "n": n, "mean": w["mean"],
                    "p95": w["p95"], "max": w["max"],
                    "k3": k, "r3": k / n, "lo": lo, "hi": hi,
                    "k2": len(erased(cell(a + ext, 2, loss))),
                    "n2": len(cell(a + ext, 2, loss)),
                    "ce": ce,
                })

    c3 = statistics.fmean(c_eff_3) if c_eff_3 else float("nan")
    c2 = statistics.fmean(c_eff_2) if c_eff_2 else float("nan")

    # ---- scenario B figures used in the running text
    np5 = cfgs["never-persistent-5pct"]["realized_never_negotiated_fraction"]
    np25 = cfgs["never-persistent-25pct"]["realized_never_negotiated_fraction"]
    nt5 = cfgs["never-transient-5pct"]["realized_never_negotiated_fraction"]
    nt25 = cfgs["never-transient-25pct"]["realized_never_negotiated_fraction"]
    mx = cfgs["mixed"]["realized_never_negotiated_fraction"]

    nt5_rows = [r for r in scenario_b(b, "never-transient-5pct")
                if r["mode"] == "never_negotiated"]
    nt25_rows = [r for r in scenario_b(b, "never-transient-25pct")
                 if r["mode"] == "never_negotiated"]

    base = scenario_b(b, "baseline")
    crash1 = scenario_b(b, "crash-1.00/h")
    blk = scenario_b(b, "rpblocked-perm")
    blkt = scenario_b(b, "rpblocked-transient")

    vals = {
        # fig. 1(b) caption: direction of the 30 %-loss proportion
        "ZeroWinPct": pct(w3["zero"] / w3["n"], 1),
        "NonzeroWinPct": pct(w3["nonzero"] / w3["n"], 1),
        "ZeroWinCount": num(w3["zero"]),
        "NonzeroWinCount": num(w3["nonzero"]),
        "WinDenom": num(w3["n"]),
        # effective attempt capacity, from the rate itself
        "CEffThree": "%.1f" % c3,
        "CEffTwo": "%.1f" % c2,
        # scenario A
        "EraseThree": "%d/%s" % (e3, num(w3["n"])),
        "EraseRateThree": pct(e3 / w3["n"], 3),
        "EraseTwo": "%d/%s" % (e2, num(w2["n"])),
        "EraseRateTwo": pct(e2 / w2["n"], 3),
        "WinMean": "%.2f" % w3["mean"],
        "WinTailPct": "%.1f" % w3["p95"],
        # scenario B: realised fleet fractions
        "RealNeverPFive": pct(np5, 1),
        "RealNeverPTwentyFive": pct(np25, 1),
        "RealNeverTFive": pct(nt5, 1),
        "RealNeverTTwentyFive": pct(nt25, 1),
        "RealNeverMixed": pct(mx, 1),
        # transient-never arm, split by fleet fraction (review v2, S5.6 item 11)
        "RecMedianPFive": "%.1f" % median_of(nt5_rows, "recovery_s"),
        "RecMaxPFive": "%.1f" % max_of(nt5_rows, "recovery_s"),
        "RecMedianPTwentyFive": "%.1f" % median_of(nt25_rows, "recovery_s"),
        "RecMaxPTwentyFive": "%.1f" % max_of(nt25_rows, "recovery_s"),
        "TransUnprotPFive": "%.3f" % (mean_of(nt5_rows, "silent_classic_s")
                                      * len(nt5_rows) / 3600.0 / 400.0),
        "TransUnprotPTwentyFive": "%.3f"
        % (mean_of(nt25_rows, "silent_classic_s") * len(nt25_rows)
           / 3600.0 / 400.0),
        # blocked control port
        "BlockToErase": "%.0f" % mean_of(blk, "block_to_erasure_s"),
        "EraseToDown": "%.1f" % mean_of(blk, "erasure_to_dataplane_down_s"),
        "PermDownHours": "%.2f" % (mean_of(blk, "dataplane_down_s") / 3600.0),
        "TransDownHours": "%.2f"
        % (mean_of(blkt, "dataplane_down_s") / 3600.0),
        "TransBlockToDown": "%.0f" % mean_of(blkt, "block_to_dataplane_down_s"),
        "TransBlockToDownMax": "%.0f" % max_of(blkt, "block_to_dataplane_down_s"),
        # observability opportunity
        "DecisionPoints": num(mean_of(base, "distinct_decision_points")),
        "PskWrites": num(mean_of(base, "psk_writes")),
        "KpReplacements": num(mean_of(base, "wg_keypair_replacements")),
        "FrozenAtOne": num(mean_of(crash1, "composition_age_gt_180_frozen_s")),
        "KappaAtOne": num(mean_of(crash1, "composition_age_gt_180_s")),
        # sensitivity arm, outside the reported grid
        "SensForty": pct(len(erased(cell(ext, 3, 0.40)))
                         / len(cell(ext, 3, 0.40)), 1),
        "SensFifty": pct(len(erased(cell(ext, 3, 0.50)))
                         / len(cell(ext, 3, 0.50)), 1),
        "SensFortyWin": "%.1f" % win_stats(cell(ext, 3, 0.40))["mean"],
        "SensFiftyWin": "%.1f" % win_stats(cell(ext, 3, 0.50))["mean"],
    }

    OUT_TEX.mkdir(parents=True, exist_ok=True)
    lines = [
        "% =====================================================================",
        "% GENERATED FILE -- do not edit.",
        "% Emitted by paper/tables/make_numbers.py from data/*.csv and",
        "% data/sim_v2_summary.json.  Every proportion and hour figure quoted",
        "% in the running text or in a caption is a macro defined here, so that",
        "% no such number is typed by hand (review v2, S5.1 and S5.4).",
        "% =====================================================================",
    ]
    for k, v in vals.items():
        lines.append("\\newcommand{\\num%s}{%s}" % (k, v))
    (OUT_TEX / "numbers.tex").write_text("\n".join(lines) + "\n",
                                        encoding="utf-8", newline="\n")

    # ---- loss-sensitivity float (review v2, S3.5: no sensitivity analysis)
    head = r"""\begin{table*}[t]
\caption{The only parameter that enters the model as a continuous variable is
the per-message loss probability $p$; this table is its scan, and it is the
sensitivity analysis the earlier version of this paper did not report. Columns
3--5 are the silent window under the three-message model; columns 6--7 the
erasure count and its Wilson $95\%$ interval for the same arm; column 8 the
two-message arm of the earlier analysis; the last column is
$\ln(\text{rate})/\ln(q)$, i.e.\ the
effective number of attempts the window admits, where $q=1-(1-p)^{m}$ is the
per-attempt failure probability. That quantity stays near $11$ across two
decades of rate and both arms, which is the analytic content of the caption of
Fig.~\ref{fig:refresh}: the rate moves because $q$ moves, not because the
schedule changes with loss. Rows at $40\%$ and $50\%$ come from
\code{data/sim\_v2\_sensitivity.py} (same model, same seeds, extended grid);
they are outside the range the paper's claims are stated for and are included
to show the shape, not to support a claim at those levels. Every cell is
emitted from \code{data/refresh\_v2.csv} and
\code{data/sensitivity\_v2/refresh\_v2\_ext.csv} by
\code{tables/make\_numbers.py}.}
\label{tab:sens}
\centering
\footnotesize
\begin{tabular}{@{}rrrrrrrrr@{}}
\toprule
$p$ & cycles & mean $W$ & $p_{95}$ & max $W$ &
erased (3 msg) & rate $[95\%]$ & erased (2 msg) & attempts $C$ \\
\midrule
"""
    body = []
    for r in sens_rows:
        if r["k3"] == 0:
            rate = "$[0, %.3f]$" % (100 * r["hi"])
        else:
            rate = "$[%.3f, %.3f]$" % (100 * r["lo"], 100 * r["hi"])
        body.append(
            "%d\\%% & %s & %.2f & %.2f & %.2f & $%d/%s$ & %s & $%d/%s$ & %s \\\\"
            % (int(round(r["loss"] * 100)), num(r["n"]), r["mean"], r["p95"],
               r["max"], r["k3"], num(r["n"]), rate,
               r["k2"], num(r["n2"]),
               "%.1f" % r["ce"] if r["ce"] else "---"))
    tail = r"""\bottomrule
\end{tabular}
\end{table*}
"""
    (HERE / "tab_sens.tex").write_text(head + "\n".join(body) + "\n" + tail,
                                       encoding="utf-8", newline="\n")

    print("wrote: generated/numbers.tex (%d macros)" % len(vals))
    print("wrote: tables/tab_sens.tex (%d rows)" % len(sens_rows))
    for k in ("ZeroWinPct", "NonzeroWinPct", "CEffThree", "CEffTwo",
              "SensForty", "SensFifty", "RecMedianPFive", "RecMaxPFive",
              "RecMedianPTwentyFive", "RecMaxPTwentyFive", "TransUnprotPFive",
              "TransUnprotPTwentyFive"):
        print("  %-22s %s" % (k, vals[k]))


if __name__ == "__main__":
    main()
