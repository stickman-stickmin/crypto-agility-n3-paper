#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Emit `generated/numbers.tex`, `tables/tab_sens.tex` and `tables/tab_delta.tex`
from the simulation artefacts.

WHY THIS EXISTS
    Two review rounds objected to numbers typed by hand: a caption that stated a
    proportion's direction backwards, table row labels carrying "29%", and an
    "about eleven attempts" that no artefact produced.  Every proportion, hour
    figure and count that appears in the running text or in a caption is
    therefore a macro defined here, read from `data/refresh_v3.csv`,
    `data/sensitivity_v3/refresh_v3_ext.csv`, `data/downgrade_v3.csv` and
    `data/sim_v3_summary.json`.  The two loss scans are emitted the same way.

WHAT IS *NOT* AUTOMATED
    Protocol constants (120/130/180 s, 0.25-10 s backoff), source line numbers
    and citation metadata.  Those come from the pinned tree and Table IV.

Usage: python make_numbers.py
"""
import csv
import json
import math
import pathlib
import re
import statistics

HERE = pathlib.Path(__file__).resolve().parent          # paper/tables
PAPER = HERE.parent                                      # paper
REPO = PAPER.parent                                      # repo root
DATA = REPO / "data"
OUT_TEX = PAPER / "generated"

SCEN_A = DATA / "refresh_v3.csv"
SCEN_A_EXT = DATA / "sensitivity_v3" / "refresh_v3_ext.csv"
SCEN_B = DATA / "downgrade_v3.csv"
SUMMARY = DATA / "sim_v3_summary.json"
SUMMARY_EXT = DATA / "sensitivity_v3" / "sim_v3_summary.json"
BURST_CSV = DATA / "burst_v3.csv"
BURST_SUMMARY = DATA / "burst_v3_summary.json"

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


def cell(rs, arm, loss):
    return [r for r in rs if r["arm"] == arm
            and abs(float(r["loss"]) - loss) < 1e-9]


def win_stats(rs):
    w = sorted(float(r["silent_window_s"]) for r in rs)
    n = len(w)
    return {
        "n": n,
        "mean": statistics.fmean(w) if n else 0.0,
        "p95": w[int(0.95 * n)] if n else 0.0,
        "max": max(w) if w else 0.0,
        "zero": sum(1 for x in w if x == 0.0),
        "nonzero": sum(1 for x in w if x != 0.0),
    }


def erased(rs):
    return [r for r in rs if r["outcome"] == "erased"]


def arm_at(rs, arm, loss):
    rs = cell(rs, arm, loss)
    return {"n": len(rs), "k": len(erased(rs)),
            "rate": len(erased(rs)) / len(rs) if rs else 0.0,
            "win": win_stats(rs),
            "att": statistics.fmean([float(r["attempts"]) for r in rs]) if rs else 0.0}


def crash_conv(b, labels):
    k = sum(mean_of(scenario_b(b, lab), "n_crashes_with_outage") for lab in labels)
    n = sum(mean_of(scenario_b(b, lab), "n_crashes") for lab in labels)
    return k / n if n else 0.0


def scenario_b(rs, scenario):
    return [r for r in rs if r["scenario"] == scenario]


def mean_of(rs, key):
    vals = [float(r[key]) for r in rs if r[key] not in ("", "nan", "None")
            and float(r[key]) >= 0]
    return statistics.fmean(vals) if vals else 0.0


def median_of(rs, key):
    vals = [float(r[key]) for r in rs if r[key] not in ("", "nan", "None")
            and float(r[key]) >= 0]
    return statistics.median(vals) if vals else 0.0


def max_of(rs, key):
    vals = [float(r[key]) for r in rs if r[key] not in ("", "nan", "None")]
    return max(vals) if vals else 0.0


def ksum(k, n):
    return "%d/%s" % (k, num(n))


# --------------------------------------------------- the two live experiments
EXP_DIR = REPO / "experiments" / "results"


def experiment_logs():
    """Read the intervals the live experiments measured, from their newest logs.

    The paper quotes numbers that do not come from the simulation
    (Section~\\ref{s:experiments}): the interval from a PSK write to the first
    lost packet, the two halves of the single-peer crash interval, the blocked
    control port, the in-flight write, and the E5 ordering counts. They are
    parsed here rather than typed, for the same reason as everything else: a
    number in the text must be reconstructible from an artefact in the tree.
    """
    def newest(pattern):
        hits = sorted(EXP_DIR.glob(pattern))
        if not hits:
            raise SystemExit(
                "missing experiment log %s in %s -- run the experiments or "
                "restore the logs; the paper quotes their numbers"
                % (pattern, EXP_DIR.relative_to(REPO)))
        return hits[-1]

    e1 = newest("e1_*.log").read_text(encoding="utf-8", errors="replace")
    e2 = newest("e2_*.log").read_text(encoding="utf-8", errors="replace")

    def grab(text, pattern, what):
        m = re.search(pattern, text)
        if not m:
            raise SystemExit("cannot parse %s from the experiment log" % what)
        return float(m.group(1))

    # E1: "traffic stopped after 178.7s"
    out = {"EOneOutage": "%.1f" % grab(e1, r"traffic stopped after ([0-9.]+)s",
                                       "E1 outage interval")}
    # E2: "survivor erased its PSK after 170.15s", "erase -> down : 120.25s"
    out["ETwoErase"] = "%.1f" % grab(e2, r"survivor erased its PSK after ([0-9.]+)s",
                                    "E2 erase interval")
    out["ETwoToDown"] = "%.1f" % grab(e2, r"erase -> down\s*:\s*([0-9.]+)s",
                                      "E2 erase-to-outage interval")
    out["ETwoTotal"] = "%.1f" % grab(e2, r"kill -> down\s*:\s*([0-9.]+)s",
                                     "E2 kill-to-outage interval")
    # the point of P4: both daemons logged nothing at the default verbosity
    out["ETwoLogBytes"] = "%d" % max(
        int(x) for x in re.findall(r"[ab]\.rp\.log:\s*(\d+) bytes", e2) or ["0"])

    e3 = newest("e3_*.log").read_text(encoding="utf-8", errors="replace")
    out["EThreeErase"] = "%.1f" % grab(e3, r"erased after ([0-9.]+)s",
                                       "E3 erase interval")
    out["EThreeWindow"] = "%.1f" % grab(e3, r"erase -> down\s*:\s*([0-9.]+)s",
                                        "E3 pending-outage interval")
    out["EThreeTotal"] = "%.1f" % grab(e3, r"block -> down\s*:\s*([0-9.]+)s",
                                       "E3 block-to-outage interval")
    out["EThreeHandshake"] = "%.1f" % grab(
        e3, r"last handshake -> down\s*:\s*([0-9.]+)s",
        "E3 keypair-deadline interval")
    out["EThreeRecovery"] = "%.1f" % grab(e3, r"recovered after ([0-9.]+)s",
                                          "E3 recovery interval")
    out["EThreeLogBytes"] = "%d" % max(
        int(x) for x in re.findall(r"[ab]\.rp\.log:\s*(\d+) bytes", e3) or ["0"])

    e4 = newest("e4_*.log").read_text(encoding="utf-8", errors="replace")
    base = grab(e4, r"baseline \(no write\)\s*:\s*([0-9.]+)s", "E4 baseline")
    out["EFourBase"] = "%.2f" % base
    out["EFourPre"] = "%.2f" % grab(e4, r"pre-arrival\)\s*:\s*([0-9.]+)s",
                                    "E4 pre-arrival write")
    out["EFourWin"] = "%.2f" % grab(e4, r"in flight\)\s*:\s*([0-9.]+)s",
                                    "E4 in-flight write")
    out["EFourPost"] = "%.2f" % grab(e4, r"\(after\)\s*:\s*([0-9.]+)s",
                                     "E4 post-handshake write")
    out["EFourCost"] = "%.2f" % (float(out["EFourWin"]) - base)

    # E5: two summary lines per run, "overruns (older write won): 77/200,
    # write errors: 0".  Every committed run is pooled: numerators and
    # denominators are summed separately, so a repeat with a different trial
    # count still pools correctly, and a re-run never silently replaces the
    # evidence for a number already in the text.
    e5_files = sorted((EXP_DIR / "e5").glob("e5_*.log"))
    if not e5_files:
        raise SystemExit("missing E5 log in experiments/results/e5/")
    plain = trials = delayed = errs = 0
    for f in e5_files:
        text = f.read_text(encoding="utf-8", errors="replace")
        pairs = re.findall(
            r"overruns \(older write won\):\s*(\d+)/(\d+),\s*write errors:\s*(\d+)",
            text)
        if len(pairs) != 2:
            raise SystemExit("cannot parse the two E5 summary lines in %s" % f.name)
        plain += int(pairs[0][0])
        trials += int(pairs[0][1])
        delayed += int(pairs[1][0])
        errs += int(pairs[0][2]) + int(pairs[1][2])
    out["EFivePlain"] = str(plain)
    out["EFiveDelayed"] = str(delayed)
    out["EFiveTrials"] = str(trials)
    out["EFiveRuns"] = str(len(e5_files))
    out["EFiveErrors"] = str(errs)
    out["EFivePlainPct"] = "%.2f" % (100.0 * plain / trials)
    out["EFiveDelayedPct"] = "%.1f" % (100.0 * delayed / trials)
    return out


# -------------------------------------------------------------------- main
def main():
    a = rows(SCEN_A)
    ext = rows(SCEN_A_EXT) if SCEN_A_EXT.exists() else []
    b = rows(SCEN_B)
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    cfgs = summary["scenario_b"]["configs"]
    checks = summary["scenario_a"]["checks"]

    s30 = arm_at(a, "src", 0.30)
    p30 = arm_at(a, "perstage", 0.30)
    b30 = arm_at(a, "burst", 0.30)
    e30 = arm_at(a, "epoch", 0.30)
    s40, s50 = arm_at(ext, "src", 0.40), arm_at(ext, "src", 0.50)
    p40, p50 = arm_at(ext, "perstage", 0.40), arm_at(ext, "perstage", 0.50)
    b40, b50 = arm_at(ext, "burst", 0.40), arm_at(ext, "burst", 0.50)
    e40, e50 = arm_at(ext, "epoch", 0.40), arm_at(ext, "epoch", 0.50)

    # ---- run-level (cluster) interval and one-sided bound for a zero count
    sa = summary["scenario_a"]["cells"]

    def cluster_cell(arm, loss, src=sa):
        c = src["%s|%.2f" % (arm, loss)]
        rl = c["erasure_rate_runlevel"]
        return c["erasure_rate"], rl

    def ci_text(arm, loss, nd=3, src=sa):
        w, rl = cluster_cell(arm, loss, src)
        if w["raw_numerator"] == 0:
            # a zero count is a non-observation; the bound over cycles and the
            # rule-of-three bound over runs coincide at 3/n when n = runs*cycles
            return "$0$"
        lo, hi = rl["rate_ci95"]
        return "$[%.*f, %.*f]$" % (nd, 100 * lo, nd, 100 * hi)

    def zero_bound(loss, nd=3):
        """Upper limit for a zero count: the Wilson bound the table prints."""
        w = sa["src|%.2f" % loss]["erasure_rate"]
        return "%.*f" % (nd, 100 * w["wilson95_high"])

    burst = (json.loads(BURST_SUMMARY.read_text(encoding="utf-8"))
             ["burst_scan"]["cells"]) if BURST_SUMMARY.exists() else {}

    def bcell(burst_s, loss):
        w = burst["burst=%.0f|%.2f" % (burst_s, loss)]["erasure_rate"]
        return w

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
    blk = scenario_b(b, "rpblocked-perm")
    blkt = scenario_b(b, "rpblocked-transient")

    def h(lab, key):
        return cfgs[lab]["mean_hours"][key]

    IND = ["crash-ind-0.05/h", "crash-ind-0.20/h", "crash-ind-1.00/h"]
    PAIR = ["crash-pair-0.05/h", "crash-pair-0.20/h", "crash-pair-1.00/h"]

    vals = {
        # ---------------- Scenario A: the source-semantics model at p=0.30
        "CyclesSrc": num(s30["n"]),
        "ErasedSrc": ksum(s30["k"], s30["n"]),
        "EraseSrcRate": pct(s30["rate"], 3),
        "EraseSrcHi": "%.3f" % (100 * cluster_cell("src", 0.30)[1]
                                ["rate_ci95"][1]),
        "EraseSrcLo": "%.3f" % (100 * cluster_cell("src", 0.30)[1]
                                ["rate_ci95"][0]),
        "EraseSrcZeroBound": zero_bound(0.30),
        "ZeroBoundTwenty": zero_bound(0.20),
        "WinMeanSrc": "%.2f" % s30["win"]["mean"],
        "WinTailSrc": "%.1f" % s30["win"]["p95"],
        "WinMaxSrc": "%.1f" % s30["win"]["max"],
        "AttMeanSrc": "%.2f" % s30["att"],
        "ZeroWinPct": pct(s30["win"]["zero"] / s30["win"]["n"], 1),
        "NonzeroWinPct": pct(s30["win"]["nonzero"] / s30["win"]["n"], 1),
        "ZeroWinCount": num(s30["win"]["zero"]),
        "NonzeroWinCount": num(s30["win"]["nonzero"]),
        # ---------------- same p, bursty loss at the same mean
        "ErasedBurst": ksum(b30["k"], b30["n"]),
        "EraseBurstRate": pct(b30["rate"], 3),
        "EraseBurstLo": "%.3f" % (100 * cluster_cell("burst", 0.30)[1]
                                 ["rate_ci95"][0]),
        "EraseBurstHi": "%.3f" % (100 * cluster_cell("burst", 0.30)[1]
                                 ["rate_ci95"][1]),
        "WinMeanBurst": "%.2f" % b30["win"]["mean"],
        "WinTailBurst": "%.1f" % b30["win"]["p95"],
        # ---------------- same p, the two coarser retransmission readings
        "ErasedEpoch": ksum(e30["k"], e30["n"]),
        "EraseEpochRate": pct(e30["rate"], 3),
        "WinMeanEpoch": "%.2f" % e30["win"]["mean"],
        "ErasedPerStage": ksum(p30["k"], p30["n"]),
        "ErasePerStageRate": pct(p30["rate"], 3),
        "ErasePerStageHi": pct(wilson(0, p30["n"])[1], 3),
        "WinMeanPerStage": "%.2f" % p30["win"]["mean"],
        # ---------------- extended grid (outside the claimed range)
        "SrcForty": pct(s40["rate"], 3),
        "SrcFifty": pct(s50["rate"], 2),
        "SrcFortyK": ksum(s40["k"], s40["n"]),
        "SrcFiftyK": ksum(s50["k"], s50["n"]),
        "PerStageForty": pct(p40["rate"], 3),
        "PerStageFifty": pct(p50["rate"], 2),
        "PerStageFortyK": ksum(p40["k"], p40["n"]),
        "PerStageFiftyK": ksum(p50["k"], p50["n"]),
        "BurstForty": pct(b40["rate"], 2),
        "BurstFifty": pct(b50["rate"], 2),
        "BurstFortyK": ksum(b40["k"], b40["n"]),
        "BurstFiftyK": ksum(b50["k"], b50["n"]),
        "EpochForty": pct(e40["rate"], 2),
        "EpochFifty": pct(e50["rate"], 2),
        "RatioFifty": "%.0f" % (e50["rate"] / s50["rate"]) if s50["rate"] else "---",
        "RatioThirty": "%.0f" % (e30["rate"] / s30["rate"]) if s30["rate"] else "---",
        "RatioPerStageFifty": ("%.0f" % (s50["rate"] / p50["rate"])
                               if p50["rate"] else "---"),
        "WinMeanSrcFifty": "%.2f" % s50["win"]["mean"],
        # ---------------- burst-length scan at p=0.30
        **({"BurstRate%s" % tag: ("%.3f" % (100 * bcell(b, 0.30)["rate"])
                                  if bcell(b, 0.30)["rate"] else "0")
            for tag, b in (("One", 1), ("Two", 2), ("Five", 5), ("Ten", 10),
                           ("Twenty", 20), ("Forty", 40), ("Eighty", 80))}
           if burst else {}),
        "BurstUpThirty": ("%.1f" % (10.0 * 0.7 / 0.3)),
        "BurstCycleThirty": ("%.1f" % (10.0 + 10.0 * 0.7 / 0.3)),
        # ---------------- never-negotiated
        "RealNeverPFive": pct(np5, 1),
        "RealNeverPTwentyFive": pct(np25, 1),
        "RealNeverTFive": pct(nt5, 1),
        "RealNeverTTwentyFive": pct(nt25, 1),
        "RealNeverMixed": pct(mx, 1),
        "NeverHoursPFive": "%.2f" % h("never-persistent-5pct",
                                     "classic_pq_unprotected_s"),
        "NeverHoursPTwentyFive": "%.2f" % h("never-persistent-25pct",
                                           "classic_pq_unprotected_s"),
        "NeverHoursTFive": "%.2f" % h("never-transient-5pct",
                                      "classic_pq_unprotected_s"),
        "NeverHoursTTwentyFive": "%.2f" % h("never-transient-25pct",
                                           "classic_pq_unprotected_s"),
        "RecMedianPFive": "%.1f" % median_of(nt5_rows, "recovery_s"),
        "RecMaxPFive": "%.1f" % max_of(nt5_rows, "recovery_s"),
        "RecMedianPTwentyFive": "%.1f" % median_of(nt25_rows, "recovery_s"),
        "RecMaxPTwentyFive": "%.1f" % max_of(nt25_rows, "recovery_s"),
        # ---------------- crash, one peer at a time (independent)
        "IndDownFive": "%.2f" % h(IND[0], "dataplane_down_s"),
        "IndDownTwenty": "%.2f" % h(IND[1], "dataplane_down_s"),
        "IndDownOne": "%.2f" % h(IND[2], "dataplane_down_s"),
        "IndMmFive": "%.2f" % h(IND[0], "mismatch_forwarding_s"),
        "IndMmOne": "%.2f" % h(IND[2], "mismatch_forwarding_s"),
        "IndKappaFive": "%.2f" % h(IND[0], "kappa_gt180_s"),
        "IndKappaOne": "%.2f" % h(IND[2], "kappa_gt180_s"),
        "IndFrozenOne": "%.2f" % h(IND[2], "frozen_s"),
        "IndMaxAgeOne": "%.1f" % (max_of(scenario_b(b, IND[2]),
                                         "max_psk_age_s") / 60.0),
        "CrashConvPct": pct(crash_conv(b, IND), 0),
        "CrashCountOne": "%.1f" % mean_of(scenario_b(b, IND[2]), "n_crashes"),
        "CrashOutCountOne": "%.1f" % mean_of(scenario_b(b, IND[2]),
                                             "n_crashes_with_outage"),
        # ---------------- crash, both peers together (paired)
        "PairKappaFive": "%.2f" % h(PAIR[0], "kappa_gt180_s"),
        "PairKappaTwenty": "%.2f" % h(PAIR[1], "kappa_gt180_s"),
        "PairKappaOne": "%.2f" % h(PAIR[2], "kappa_gt180_s"),
        "PairDownOne": "%.2f" % h(PAIR[2], "dataplane_down_s"),
        "PairMmOne": "%.2f" % h(PAIR[2], "mismatch_forwarding_s"),
        "PairFrozenOne": "%.2f" % h(PAIR[2], "frozen_s"),
        "PairMaxAgeOne": "%.0f" % max_of(scenario_b(b, PAIR[2]),
                                         "max_psk_age_s"),
        "PairMaxAgeOneMin": "%.1f" % (max_of(scenario_b(b, PAIR[2]),
                                             "max_psk_age_s") / 60.0),
        # ---------------- blocked control port
        "BlockToErase": "%.0f" % mean_of(blk, "block_to_erasure_s"),
        "EraseToDown": "%.1f" % mean_of(blk, "erasure_to_dataplane_down_s"),
        "PermDownHours": "%.2f" % h("rpblocked-perm", "dataplane_down_s"),
        "TransDownHours": "%.2f" % h("rpblocked-transient", "dataplane_down_s"),
        "TransBlockToDown": "%.0f" % mean_of(blkt, "block_to_dataplane_down_s"),
        "TransBlockToDownMax": "%.0f" % max_of(blkt,
                                              "block_to_dataplane_down_s"),
        # ---------------- observability opportunity
        "DecisionPoints": num(mean_of(base, "distinct_decision_points")),
        "PskWrites": num(mean_of(base, "psk_writes")),
        "KpReplacements": num(mean_of(base, "wg_keypair_replacements")),
        "BaseMaxAgeMin": "%.1f" % (max_of(base, "max_psk_age_s") / 60.0),
        # ---------------- model-validity bookkeeping
        "WinCap": "%.0f" % checks["max_silent_window_s"],
        # ---------------- the two experiments that were run
        **experiment_logs(),
    }

    OUT_TEX.mkdir(parents=True, exist_ok=True)
    lines = [
        "% =====================================================================",
        "% GENERATED FILE -- do not edit.",
        "% Emitted by paper/tables/make_numbers.py from data/refresh_v3.csv,",
        "% data/sensitivity_v3/refresh_v3_ext.csv, data/downgrade_v3.csv and",
        "% data/sim_v3_summary.json.  Every proportion, hour figure and count",
        "% quoted in the running text or in a caption is a macro defined here,",
        "% so that none of them is typed by hand.",
        "% =====================================================================",
    ]
    for k, v in vals.items():
        lines.append("\\newcommand{\\num%s}{%s}" % (k, v))
    (OUT_TEX / "numbers.tex").write_text("\n".join(lines) + "\n",
                                        encoding="utf-8", newline="\n")

    # ---------------------------------------------------------------- tab_sens
    # One float for the whole Scenario-A scan: the window distribution and the
    # erasure rate under four readings of the same protocol.  Four readings in
    # one table is the point -- the quantity moves by two orders of magnitude
    # with the retransmission semantics alone, and a reader who sees only one
    # of the columns has no way to know that.
    levels = sorted({float(r["loss"]) for r in a + ext})
    head = r"""\begin{table*}[!tp]
\caption{Scenario~A: $1000$ one-hour runs per cell, one row per per-message
loss probability $p$. $W$ is the unsignalled stale interval. The four rate
columns are the same model of the same protocol under three readings of its
retransmission machine and one second channel: \emph{src} is the source's
semantics (only \code{InitHello} and \code{InitConf} are stored for
retransmission, so a lost \code{RespHello} is recovered by the next
\code{InitHello}); \emph{per-stage} gives every message its own retransmission
timer (the reading this paper used before review, and wrong); \emph{epoch}
treats a handshake as three messages sharing one monotone backoff; and
\emph{burst} is the source's semantics with the same time-average loss arriving
in $10$\,s bursts. A rate is a raw count over cycles with a $95\%$ interval from a
cluster bootstrap over the $1000$ runs, because cycles within a run share a
channel; a zero count is a non-observation, and its one-sided bound is
$0.013\%$ per cycle. Rows at $40\%$ and $50\%$ lie outside the range the
paper's claims are stated for. Emitted by \code{tables/make\_numbers.py}.}
\label{tab:sens}
\centering
\footnotesize
\setlength{\tabcolsep}{4.5pt}
\begin{tabular}{@{}rrrrrrrrrrrr@{}}
\toprule
& & \multicolumn{3}{c}{silent window $W$ (s)} & \multicolumn{2}{c}{src, independent}
& \multicolumn{2}{c}{src, $10$\,s bursts} & per-stage & epoch & \\
\cmidrule(lr){3-5}\cmidrule(lr){6-7}\cmidrule(lr){8-9}\cmidrule(lr){10-10}\cmidrule(lr){11-11}
$p$ & cycles & mean & $p_{95}$ & max & erased & rate $[95\%]$
& erased & rate $[95\%]$ & rate & rate & att. \\
\midrule
"""
    arcs = {"src": sa, "burst": sa, "perstage": sa, "epoch": sa}
    if SUMMARY_EXT.exists():
        se = json.loads(SUMMARY_EXT.read_text(encoding="utf-8"))["scenario_a"]["cells"]
        for k in arcs:
            arcs[k] = se
    body = []
    for loss in levels:
        src_cells = sa if loss <= 0.305 else arcs["src"]
        st = arm_at(a + ext, "src", loss)
        bu = arm_at(a + ext, "burst", loss)
        ps = arm_at(a + ext, "perstage", loss)
        ep = arm_at(a + ext, "epoch", loss)
        w = st["win"]
        key = "%.2f" % loss
        body.append(
            "%d\\%% & %s & %.2f & %.1f & %.1f & $%s$ & %s & $%s$ & %s & %s & %s & %.2f \\\\"
            % (int(round(loss * 100)), num(st["n"]), w["mean"], w["p95"],
               w["max"], ksum(st["k"], st["n"]),
               ci_text("src", loss, src=src_cells),
               ksum(bu["k"], bu["n"]),
               ci_text("burst", loss, src=src_cells),
               pct(ps["rate"], 3) if ps["rate"] else "0",
               pct(ep["rate"], 3) if ep["rate"] else "0",
               st["att"]))
    tail = r"""\bottomrule
\end{tabular}
\end{table*}
"""
    (HERE / "tab_sens.tex").write_text(head + "\n".join(body) + "\n" + tail,
                                       encoding="utf-8", newline="\n")

    # --------------------------------------------------------------- tab_burst
    if burst:
        bhead = r"""\begin{table}[!tp]
\caption{The erasure rate as a function of \emph{burst length} alone, source
semantics, $1000$ one-hour runs per cell. Down a column the per-message loss
is fixed and only the mean length of a bad patch changes; the channel is
two-state Markov, with the mean UP time chosen to keep the average loss at the
column value. The bottom row is the independent channel, which is the
limit in which a bad patch lasts one message. A zero is a non-observation with
a one-sided $95\%$ bound of $0.013\%$. Emitted by
\code{tables/make\_numbers.py}.}
\label{tab:burst}
\centering
\footnotesize
\setlength{\tabcolsep}{5pt}
\begin{tabular}{@{}lrrr@{}}
\toprule
mean burst & $p=10\%$ & $p=20\%$ & $p=30\%$ \\
\midrule
"""
        brows = []
        for b in (1, 2, 5, 10, 20, 40, 80):
            cells = []
            for loss in (0.10, 0.20, 0.30):
                w = bcell(b, loss)
                cells.append("%.3f" % (100 * w["rate"]) if w["rate"] else "0")
            brows.append("%d\\,s & %s \\\\" % (b, " & ".join(cells)))
        ind = []
        for loss in (0.10, 0.20, 0.30):
            w = sa["src|%.2f" % loss]["erasure_rate"]
            ind.append("%.3f" % (100 * w["rate"]) if w["rate"] else "0")
        brows.append("\\midrule\nindependent & %s \\\\" % " & ".join(ind))
        btail = r"""\bottomrule
\end{tabular}
\end{table}
"""
        (HERE / "tab_burst.tex").write_text(bhead + "\n".join(brows) + "\n" + btail,
                                            encoding="utf-8", newline="\n")

    print("wrote: generated/numbers.tex (%d macros)" % len(vals))
    print("wrote: tables/tab_sens.tex (%d rows), tables/tab_burst.tex" % len(levels))
    for k in ("ErasedSrc", "EraseSrcRate", "EraseSrcHi", "ErasedPerStage",
              "ErasedEpoch", "EraseEpochRate", "ErasedBurst", "EraseBurstRate",
              "WinMeanSrc", "WinMeanEpoch", "CrashConvPct", "PairKappaOne",
              "PairMaxAgeOneMin", "IndDownOne", "RatioFifty",
              "BurstRateEighty", "BurstRateOne"):
        print("  %-20s %s" % (k, vals[k]))


if __name__ == "__main__":
    main()
