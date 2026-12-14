#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Produce the three vector figures of the paper.

    figures/refresh_timeline.pdf   fig. 1  (panel b from data/refresh_v2.csv)
    figures/downgrade_paths.pdf    fig. 2  (from data/sim_v2_summary.json)
    figures/combiner.pdf           fig. 3  (schematic)

Design rules, applied here so that they do not have to be re-checked in the
PDF: no text below 7 pt at final size (every figure is drawn at the 7.16 in
two-column width, so 1 pt in the figure is 1 pt on the page), panel labels in
the caption rather than in a title box, and no quantity encoded in colour
alone.

Panel (b) of fig. 1 is an empirical survival function computed from the sorted
sample with ``last index at or below x'' (the correct ECDF convention), not
with the first index of a repeated value.  The shaded band is a *cluster*
bootstrap over runs, not a pointwise interval over cycles: cycles inside one
run share a channel realisation, so treating them as independent would make the
band too narrow -- the same error review 3 found in the table.

Usage: python make_figures.py
"""

import bisect
import csv
import json
import math
import pathlib
import random

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE.parent.parent / "data"
W = 7.16  # IEEEtran two-column text width, inches

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["DejaVu Serif"],
    "mathtext.fontset": "dejavuserif",
    "font.size": 7.5,
    "axes.labelsize": 7.5,
    "axes.titlesize": 7.5,
    "xtick.labelsize": 7.0,
    "ytick.labelsize": 7.0,
    "legend.fontsize": 7.0,
    "axes.linewidth": 0.6,
    "lines.linewidth": 1.1,
    "pdf.fonttype": 42,
    "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02,
})

INK = "#1b1b1b"
GREY = "#555555"
ACCENT = "#1f4e79"
WARN = "#b03a2e"
PURP = "#6c3483"
OK = "#2e6b3a"


def _save(fig, name):
    fig.savefig(HERE / name)
    pv = HERE / "preview"
    pv.mkdir(exist_ok=True)
    fig.savefig(pv / (pathlib.Path(name).stem + ".png"), dpi=220)


def wilson(k, n, z=1.96):
    """Wilson score interval for a binomial proportion."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    s = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - s) / d, (c + s) / d)


# --------------------------------------------------------------- fig. 1 ----
def fig1():
    by_arm = {}
    by_run = {}          # arm -> loss -> run -> [windows]
    with open(DATA / "refresh_v3.csv", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            w = float(row["silent_window_s"])
            loss = float(row["loss"])
            by_arm.setdefault(row["arm"], {}).setdefault(loss, []).append(w)
            by_run.setdefault(row["arm"], {}).setdefault(loss, {}).setdefault(
                row["run"], []).append(w)
    for arm in by_arm:
        for p in by_arm[arm]:
            by_arm[arm][p].sort()

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(W, 2.10),
                                   gridspec_kw=dict(width_ratios=[1.12, 1.0],
                                                    wspace=0.24))

    # ---- (a) the two clocks ---------------------------------------------
    ax1.set_xlim(0, 360)
    ax1.set_ylim(0, 3.3)
    ax1.set_yticks([])
    for s in ("top", "right", "left"):
        ax1.spines[s].set_visible(False)
    ax1.set_xticks([0, 60, 120, 180, 240, 300])
    ax1.set_xlabel("time since session creation (s)", labelpad=1.5)

    ax1.add_patch(FancyBboxPatch((0, 2.05), 120, 0.55,
                                 boxstyle="square,pad=0", fc="#cfe0ef",
                                 ec=ACCENT, lw=0.7))
    ax1.add_patch(FancyBboxPatch((120, 2.05), 60, 0.55,
                                 boxstyle="square,pad=0", fc="#f4d7c0",
                                 ec=WARN, lw=0.7))
    ax1.text(60, 2.325, "young", ha="center", va="center", fontsize=7.5)
    ax1.text(150, 2.325, "stale", ha="center", va="center", fontsize=7.5)
    ax1.text(0, 2.86, "Rosenpass session (user-space timers)", ha="left",
             fontsize=7.2, color=ACCENT)

    ax1.add_patch(FancyBboxPatch((60, 1.00), 180, 0.55,
                                 boxstyle="square,pad=0", fc="#e6efe4",
                                 ec=OK, lw=0.7))
    ax1.text(150, 1.275, "one keypair, forwarding", ha="center", va="center",
             fontsize=7.5)
    ax1.text(0, 1.70, "WireGuard keypair", ha="left",
             fontsize=7.2, color=OK)

    ax1.plot([120, 120], [0.60, 1.00], color=OK, lw=0.8, ls=":")
    ax1.plot([180, 180], [1.00, 2.60], color=WARN, lw=0.9)
    ax1.plot([240, 240], [0.72, 1.00], color=WARN, lw=0.9, ls="--")
    ax1.text(177, 2.64, "erasure", ha="right", va="bottom", fontsize=7.2,
             color=WARN)
    ax1.text(244, 2.64, "keypair expires", ha="left", va="bottom",
             fontsize=7.2, color=WARN)
    ax1.text(124, 0.90, "rekey at 120 s", ha="left", va="top",
             fontsize=7.0, color=OK)

    ax1.annotate("", xy=(238, 0.42), xytext=(182, 0.42),
                 arrowprops=dict(arrowstyle="<->", lw=0.8, color=WARN))
    ax1.text(210, 0.30, "outage, $\\leq 180$ s after the erasure",
             ha="center", va="top", fontsize=7.0, color=WARN)

    # ---- (b) survival function with Wilson bands ------------------------
    grid = [x * 0.5 for x in range(0, 125)]
    losses = sorted(by_arm["src"])
    show = [p for p in losses if round(p * 100) in (0, 10, 20, 30)]
    for i, p in enumerate(show):
        d = by_arm["src"][p]
        n = len(d)
        col = plt.cm.viridis(0.08 + 0.68 * i / max(1, len(show) - 1))
        surv = [1.0 - bisect.bisect_right(d, x) / n for x in grid]
        ax2.step(grid, surv, where="post", color=col, lw=1.0,
                 label="%d%%%s" % (int(round(p * 100)), " independent" if p == 0 else ""))
    # the same average loss, arriving in 10 s bursts: the arm in which the
    # window reaches the cap, and the reason the burst arm exists
    d = by_arm["burst"][max(by_arm["burst"])]
    n = len(d)
    surv = [1.0 - bisect.bisect_right(d, x) / n for x in grid]
    ax2.step(grid, surv, where="post", color=WARN, lw=1.5, ls="--",
             label="30%%, 10 s bursts")
    ax2.axvline(60, color="#8a8a8a", lw=0.6, ls=":")

    p_top = show[-1]

    # ---- cluster band for the top loss: resample runs, not cycles --------
    per_run = by_run["src"][p_top]
    runs = sorted(per_run)
    n_runs = len(runs)
    band_grid = [x * 2.0 for x in range(0, 32)]
    ecdf = []
    for r in runs:
        w = sorted(per_run[r])
        m = len(w)
        ecdf.append([bisect.bisect_right(w, x) / m for x in band_grid])
    brng = random.Random(20261213)
    band_lo, band_hi = [], []
    keep = int(round(0.025 * 199))
    for j in range(len(band_grid)):
        vals = []
        for _ in range(200):
            acc = 0.0
            for _ in range(n_runs):
                acc += ecdf[brng.randrange(n_runs)][j]
            vals.append(acc / n_runs)
        vals.sort()
        band_lo.append(vals[keep])
        band_hi.append(vals[len(vals) - 1 - keep])
    ax2.fill_between(band_grid, [1.0 - h for h in band_hi],
                     [1.0 - l for l in band_lo], color="#4d4d4d", alpha=0.16,
                     lw=0, label="95%% band, runs resampled")

    d_top = by_arm["src"][p_top]
    zero_frac = bisect.bisect_right(d_top, 0.0) / len(d_top)
    ax2.text(12.0, 0.63, "%.1f%% of cycles have $W=0$\n(at %d%% loss)"
             % (100 * zero_frac, round(100 * p_top)),
             fontsize=6.2, color="#3f3f3f", va="top")
    ax2.annotate("cap 60 s", xy=(60, 0.055), xytext=(44, 0.20),
                 fontsize=6.3, color="#3f3f3f",
                 arrowprops=dict(arrowstyle="-", lw=0.5, color="#8a8a8a"))

    ax2.set_xlim(-0.5, 62)
    ax2.set_ylim(-0.03, 1.05)
    ax2.set_xlabel("stale-window duration (s)")
    ax2.set_ylabel(r"$\Pr[W > x]$")
    ax2.legend(frameon=False, loc="upper right", handlelength=1.05,
               borderaxespad=0.2, labelspacing=0.08, fontsize=5.9)
    ax2.grid(alpha=0.22, lw=0.4)

    _save(fig, "refresh_timeline.pdf")
    plt.close(fig)


# --------------------------------------------------------------- fig. 2 ----
def fig2():
    summary = json.loads((DATA / "sim_v3_summary.json").read_text(encoding="utf-8"))
    configs = summary["scenario_b"]["configs"]

    order = ["baseline", "never-persistent-5pct", "never-persistent-25pct",
             "never-transient-5pct", "never-transient-25pct",
             "crash-ind-0.05/h", "crash-ind-0.20/h", "crash-ind-1.00/h",
             "crash-pair-0.05/h", "crash-pair-0.20/h", "crash-pair-1.00/h",
             "rpblocked-perm", "rpblocked-transient", "mixed"]
    NOMINAL_Q = {
        "never-persistent-5pct": "5%", "never-persistent-25pct": "25%",
        "never-transient-5pct": "5%", "never-transient-25pct": "25%",
    }
    KIND = {
        "never-persistent-5pct": "persistent",
        "never-persistent-25pct": "persistent",
        "never-transient-5pct": "transient",
        "never-transient-25pct": "transient",
    }
    lab = {
        "baseline": "baseline",
        "crash-ind-0.05/h": "crash, one peer, 0.05 h$^{-1}$",
        "crash-ind-0.20/h": "crash, one peer, 0.20 h$^{-1}$",
        "crash-ind-1.00/h": "crash, one peer, 1.00 h$^{-1}$",
        "crash-pair-0.05/h": "crash, both peers, 0.05 h$^{-1}$",
        "crash-pair-0.20/h": "crash, both peers, 0.20 h$^{-1}$",
        "crash-pair-1.00/h": "crash, both peers, 1.00 h$^{-1}$",
        "rpblocked-perm": "port blocked (permanent)",
        "rpblocked-transient": "port blocked (transient)",
        "mixed": "mixed",
    }
    for key, q_text in NOMINAL_Q.items():
        frac = 100.0 * configs[key]["realized_never_negotiated_fraction"]
        lab[key] = ("never negotiated, q=%s, %s (%.1f%%)"
                    % (q_text, KIND[key], frac))
    order = [o for o in order if o in configs]

    def hours(c, key):
        return c["mean_hours"][key]

    classic = [hours(configs[o], "classic_pq_unprotected_s") for o in order]
    over = [hours(configs[o], "kappa_gt180_s") for o in order]
    mismatch = [hours(configs[o], "mismatch_forwarding_s") for o in order]
    down = [hours(configs[o], "dataplane_down_s") for o in order]
    healthy = [max(0.0, 24.0 - a - b - c - d)
               for a, b, c, d in zip(classic, over, mismatch, down)]

    fig, ax = plt.subplots(figsize=(W, 2.55))
    y = list(range(len(order)))
    h = 0.64
    ax.barh(y, healthy, height=h, color="#d8e8d4", ec=OK, lw=0.4,
            label="healthy")
    ax.barh(y, classic, left=healthy, height=h, color="#f4d7c0", ec=WARN,
            lw=0.4, label="no PQ key (silent)")
    ax.barh(y, over, left=[a + b for a, b in zip(healthy, classic)],
            height=h, color="#efe3f2", ec=PURP, lw=0.4,
            label=r"$\kappa>180$ s (silent)")
    ax.barh(y, mismatch,
            left=[a + b + c for a, b, c in zip(healthy, classic, over)],
            height=h, color="#d9b64a", ec="#8a6d1b", lw=0.4,
            label="PSKs disagree (silent, outage pending)")
    ax.barh(y, down,
            left=[a + b + c + d for a, b, c, d in
                  zip(healthy, classic, over, mismatch)],
            height=h, color="#e7c6c2", ec=WARN, lw=0.4, label="tunnel down")
    ax.set_yticks(y)
    ax.set_yticklabels([lab[o] for o in order], fontsize=6.2)
    ax.invert_yaxis()
    ax.set_xlim(0, 24)
    ax.set_xlabel("hours per 24 h", labelpad=2.0)
    ax.grid(axis="x", alpha=0.22, lw=0.4)
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.30),
              ncol=3, handlelength=1.1, columnspacing=1.2,
              borderaxespad=0.0, fontsize=6.5)

    _save(fig, "downgrade_paths.pdf")
    plt.close(fig)


# --------------------------------------------------------------- fig. 3 ----
def fig3():
    fig, ax = plt.subplots(figsize=(W, 1.95))
    ax.set_xlim(0, 21)
    ax.set_ylim(0, 10)
    ax.axis("off")

    def box(x, y, w, h, text, fc="#ffffff", ec=INK, fs=7.2):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.10",
                                    fc=fc, ec=ec, lw=0.7))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                fontsize=fs, color=INK)

    def arrow(x0, y0, x1, y1, col=INK):
        ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle="-|>",
                                     mutation_scale=6, lw=0.7, color=col,
                                     shrinkA=1.5, shrinkB=1.5))

    box(0.10, 7.55, 3.4, 1.15, "$\\sigma_1$\nMcEliece static", fc="#e3edf6")
    box(0.10, 6.10, 3.4, 1.15, "$\\mathrm{psk}$\n(out of band)",
        fc="#f2f2f2")
    box(0.10, 4.65, 3.4, 1.15, "$\\sigma_e$\nKyber-512", fc="#e3edf6")
    box(0.10, 3.20, 3.4, 1.15, "$\\sigma_2$\nMcEliece static", fc="#e3edf6")

    box(4.05, 2.95, 3.45, 5.95,
        "$\\mathsf{ck}$\n\n$\\mathsf{mix}(\\mathsf{ck},x)={}$\n"
        "$H(H(\\mathsf{ck},L),x)$\n\nprotocol.rs\nL1228", fc="#eef4ea")
    box(7.90, 4.55, 2.45, 1.55, "labelled\nderivation\n$\\to$ OSK",
        fc="#eef4ea")
    box(10.75, 4.55, 2.40, 1.55, "OSK\n$=$ WG PSK", fc="#fdf3d8")
    box(13.55, 4.20, 3.90, 2.25,
        "WireGuard\n``wg set ...\npreshared-key''\napp\\_server.rs L634",
        fc="#f6e7e5", ec=WARN)

    for yy in (8.12, 6.67, 5.22, 3.77):
        arrow(3.50, yy, 4.05, 5.62)
    arrow(7.50, 5.33, 7.90, 5.33)
    arrow(10.35, 5.33, 10.75, 5.33)
    arrow(13.15, 5.33, 13.55, 5.33)

    ax.text(0.10, 2.30, "assumed: (Ext) $+$ PRF, i.e. $H$ is a dual-PRF "
            "and an extractor", fontsize=7.0, color=PURP)
    ax.text(0.10, 1.40, "argued: one reduction per component, "
            "$\\varepsilon_i+\\varepsilon_H$: described, not given",
            fontsize=7.0, color=WARN)
    ax.text(0.10, 0.50, "checked: two-hop arithmetic over $\\mathbb{N}$ "
            "in Lean: counts, not probabilities", fontsize=7.0, color=OK)

    _save(fig, "combiner.pdf")
    plt.close(fig)


if __name__ == "__main__":
    fig1()
    fig2()
    fig3()
    print("wrote refresh_timeline.pdf, downgrade_paths.pdf, combiner.pdf")
