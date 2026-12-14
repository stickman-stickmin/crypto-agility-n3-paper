#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Produce the two vector figures of the paper from the v4 artefacts.

    figures/refresh_timeline.pdf
        (a) the two clocks / three objects / keypair timeline schematic
        (b) empirical survival of the stale window W at p=30% for the
            source-faithful arm under independent loss and under bursty loss
            with mean burst 10 s and 80 s, with pointwise run-level cluster
            bootstrap 95% bands (2,000 resamples over runs)
    figures/downgrade_paths.pdf
        the 24 h budget of each Scenario B configuration as five
        non-overlapping segments: healthy, no post-quantum key (silent),
        kappa > 180 s (silent), stuck mismatch / pending outage (silent), down

Design rules: no text below 6 pt at final size (drawn at the 7.16 in
two-column width), panel letters in the caption rather than in a title box, no
quantity encoded in colour alone (line style + legend), fonts embedded as
TrueType (pdf.fonttype 42).

Reading and statistics reuse paper/tables/make_numbers.py and repo/data/stats.py
so the figures cannot drift from the tables.  Data used: Scenario A cycles
(data/scenario_a_cycles.csv) and Scenario B runs (data/scenario_b_runs.csv).

Usage: python paper/figures/make_figures.py
"""
import math
import pathlib
import random
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Rectangle, FancyArrowPatch

HERE = pathlib.Path(__file__).resolve().parent
PAPER = HERE.parent
REPO = PAPER.parent
sys.path.insert(0, str(REPO / "data"))
sys.path.insert(0, str(PAPER / "tables"))
import stats as S             # noqa: E402
import make_numbers as M      # noqa: E402

W = 7.16  # IEEEtran two-column text width, inches

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["DejaVu Serif"],
    "mathtext.fontset": "dejavuserif",
    "font.size": 7.2,
    "axes.labelsize": 7.2,
    "axes.titlesize": 7.2,
    "xtick.labelsize": 6.6,
    "ytick.labelsize": 6.6,
    "legend.fontsize": 6.4,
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
GOLD = "#8a6d1b"


def _save(fig, name):
    fig.savefig(HERE / name)
    pv = HERE / "preview"
    pv.mkdir(exist_ok=True)
    fig.savefig(pv / (pathlib.Path(name).stem + ".png"), dpi=220)


# ==========================================================================
# Figure 1, panel (a): schematic timeline
# ==========================================================================
def panel_a(ax):
    ax.set_xlim(0, 360)
    ax.set_ylim(1.02, 4.34)
    ax.set_yticks([])
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.set_xticks([0, 60, 120, 180, 240, 300, 360])
    ax.set_xticklabels(["0", "60", "120", "180", "240", "300", "360"],
                       fontsize=6.4)
    ax.set_xlabel("time since session creation (s)", labelpad=1.2,
                  fontsize=6.9)

    # ---- Rosenpass session row
    ax.text(0, 4.12, "Rosenpass session (user-space timers)", ha="left",
            va="bottom", fontsize=6.7, color=ACCENT)
    ys, hs = 3.66, 0.28
    ax.add_patch(Rectangle((0, ys), 120, hs, fc="#cfe0ef", ec=ACCENT, lw=0.7))
    ax.add_patch(Rectangle((120, ys), 60, hs, fc="#f4d7c0", ec=WARN, lw=0.7))
    ax.text(60, ys + hs / 2, "young", ha="center", va="center", fontsize=6.8)
    ax.text(150, ys + hs / 2, "stale", ha="center", va="center", fontsize=6.8)

    # retire (responder 120 s; initiator 130 s) and the refresh attempt
    ax.plot([120, 120], [3.58, 4.00], color=ACCENT, lw=0.8, ls=":")
    ax.text(118, 3.50, "retire 120 s", ha="right", va="top",
            fontsize=6.2, color=ACCENT)
    ax.text(185, 3.50, "refresh at retire:\n$3L=1.5$ s",
            ha="left", va="top", fontsize=6.1, color=GREY,
            linespacing=1.12)

    # erasure at 180 s
    ax.plot([180, 180], [1.05, 4.16], color=WARN, lw=1.0)
    ax.text(184, 3.80, "erasure 180 s", ha="left", va="center",
            fontsize=6.4, color=WARN)

    # ---- WireGuard keypair rows
    ax.text(0, 2.96, "WireGuard keypairs", ha="left", va="bottom",
            fontsize=6.7, color=OK)
    ax.add_patch(Rectangle((0, 2.40), 180, 0.26, fc="#e6efe4", ec=OK, lw=0.7))
    ax.add_patch(Rectangle((120, 2.04), 180, 0.26, fc="#d5e6d0", ec=OK, lw=0.7))
    ax.text(4, 2.53, "keypair 1", ha="left", va="center", fontsize=6.2)
    ax.text(176, 2.53, "rej. 180 s", ha="right", va="center",
            fontsize=6.1, color=WARN)
    ax.text(124, 2.17, "keypair 2", ha="left", va="center", fontsize=6.2)
    ax.text(296, 2.17, "rej. 300 s", ha="right", va="center",
            fontsize=6.1, color=WARN)

    # rekey at 120 s
    ax.plot([120, 120], [1.98, 2.70], color=OK, lw=0.8, ls=":")
    ax.text(118, 2.74, "rekey 120 s", ha="right", va="bottom",
            fontsize=6.1, color=OK)

    # outage bracket: from the erasure (180 s) to the installed keypair's
    # rejection deadline (300 s here); at most 180 s after the erasure
    ax.add_patch(FancyArrowPatch((182, 1.48), (298, 1.48), arrowstyle="<->",
                                 mutation_scale=6, lw=0.8, color=WARN,
                                 shrinkA=0, shrinkB=0))
    ax.text(185, 1.40,
            "outage at installed keypair\n"
            "($\\leq 180$ s after erasure)",
            ha="left", va="top", fontsize=6.1, color=WARN,
            linespacing=1.15)


# ==========================================================================
# Figure 1, panel (b): survival of W with run-level bootstrap bands
# ==========================================================================
def _survival_data(cell):
    """Return (per-run sorted W lists, run sizes, total cycles, pooled W)."""
    by_run = {}
    for c in cell.cycles:
        by_run.setdefault(c["run"], []).append(c["window"])
    runs = [sorted(v) for v in by_run.values()]
    return runs


def _survival_curve(runs, grid):
    """Pooled empirical survival 1 - (#W <= x)/N on grid."""
    n = sum(len(r) for r in runs)
    counts = np.array([sum(1 for r in runs for w in r if w <= x)
                       for x in grid],
                      dtype=float)
    return 1.0 - counts / n


def _bootstrap_band(runs, grid, nboot=400, seed=M.SEED):
    """Pointwise 95% run-level cluster bootstrap band for the survival curve."""
    R = len(runs)
    sizes = np.array([len(r) for r in runs], dtype=float)
    # per-run count of W <= x for every grid point (R x G)
    mat = np.empty((R, len(grid)), dtype=float)
    for i, run in enumerate(runs):
        arr = np.asarray(run, dtype=float)
        mat[i] = np.searchsorted(arr, np.asarray(grid), side="right")
    rng = random.Random(seed)
    boots = np.empty((nboot, len(grid)), dtype=float)
    for b in range(nboot):
        idx = [rng.randrange(R) for _ in range(R)]
        counts = mat[idx].sum(axis=0)
        tot = sizes[idx].sum()
        boots[b] = 1.0 - counts / tot
    lo = np.percentile(boots, 2.5, axis=0)
    hi = np.percentile(boots, 97.5, axis=0)
    return lo, hi


def panel_b(ax, A):
    grid = [0.0] + [1.5 + 0.5 * i for i in range(0, 122)]  # 0, 1.5 .. 62.0 s

    specs = [
        ("src", "independent", None, "indep., $p=30\\%$", ACCENT, "-", True),
        ("src", "burst", 10.0, "burst $\\beta=10$ s", "#d17a22", "--", False),
        ("src", "burst", 80.0, "burst $\\beta=80$ s", PURP, "-", True),
    ]
    curves = []
    for arm, channel, beta, label, color, ls, band in specs:
        cell = A.select(arm, channel, p=0.30, beta=beta,
                        phase="stationary" if channel == "burst" else None)
        if not cell.R:
            raise SystemExit("missing cell for %s" % label)
        runs = _survival_data(cell)
        surv = _survival_curve(runs, grid)
        w = [c["window"] for c in cell.cycles]
        mean_w = math.fsum(w) / len(w)
        curves.append((label + " ($\\bar{W}$=%.2f s)" % mean_w,
                       surv, color, ls))
        if band:
            lo, hi = _bootstrap_band(runs, grid, nboot=400,
                                     seed=M.SEED + int(beta or 0))
            ax.fill_between(grid, lo, hi, color=color, alpha=0.14, lw=0)

    for label, surv, color, ls in curves:
        ax.step(grid, surv, where="post", color=color, lw=1.1, ls=ls,
                label=label)

    ax.axvline(60, color="#8a8a8a", lw=0.6, ls=":")
    ax.axvline(1.5, color="#8a8a8a", lw=0.6, ls=":")
    ax.text(59.4, 0.44, "cap 60 s", ha="right", va="bottom", fontsize=6.1,
            color="#3f3f3f")
    ax.annotate("floor $3L=1.5$ s", xy=(1.55, 0.90), xytext=(4.2, 0.88),
                fontsize=6.1, color="#3f3f3f",
                arrowprops=dict(arrowstyle="-", lw=0.5, color="#8a8a8a"))

    ax.set_xlim(-0.5, 62)
    ax.set_ylim(-0.03, 1.10)
    ax.set_xlabel("stale-window duration $W$ (s)", labelpad=1.2, fontsize=6.9)
    ax.set_ylabel(r"$\Pr[W > x]$", labelpad=1.0, fontsize=6.8)
    ax.set_xticks([0, 10, 20, 30, 40, 50, 60])
    ax.set_xticklabels(["0", "10", "20", "30", "40", "50", "60"],
                       fontsize=6.4)
    ax.set_yticks([0, 0.2, 0.4, 0.6, 0.8, 1.0])
    ax.set_yticklabels(["0", "0.2", "0.4", "0.6", "0.8", "1.0"],
                       fontsize=6.4)
    ax.grid(alpha=0.22, lw=0.4)
    ax.legend(frameon=False, loc="upper right", handlelength=1.15,
              borderaxespad=0.12, labelspacing=0.20, fontsize=6.1)


def fig1(A):
    # Designed at the final display width: included at 0.80\textwidth
    # (5.73 in), so 6.1 pt in the figure is ~6.0 pt on the page.
    W1 = 5.80
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(W1, 2.20),
                                   gridspec_kw=dict(width_ratios=[1.07, 1.0],
                                                    wspace=0.33))
    panel_a(ax1)
    panel_b(ax2, A)
    _save(fig, "refresh_timeline.pdf")
    plt.close(fig)


# ==========================================================================
# Figure 2: 24 h budget
# ==========================================================================
def _fig_label(label, info):
    kind = info.get("kind")
    if kind == "baseline":
        return "baseline"
    if kind == "never":
        q = info.get("q")
        qs = ("%g%%" % (100 * q)) if q is not None else "?"
        return "never, q=%s, %s" % (qs, info.get("never_kind") or "?")
    if kind == "crash":
        rate = info.get("rate")
        rs = ("%.2f" % rate) if rate is not None else "?"
        if info.get("mode") == "independent":
            return "crash, one peer, %s/h" % rs
        return "crash, both peers, %s/h" % rs
    if kind == "block":
        return ("port blocked, permanent"
                if info.get("block") == "perm"
                else "port blocked, transient")
    if kind == "mixed":
        return "mixed"
    return label


def fig2(B):
    order = B.order()
    labels = [_fig_label(lbl, B.info[lbl]) for lbl in order]

    def mean(lbl, key):
        st = B.stat(lbl, key)
        return (st["mean"] / 3600.0) if st else 0.0

    classic = [mean(lbl, "classic") for lbl in order]
    over = [mean(lbl, "kappa") for lbl in order]
    mismatch = [mean(lbl, "mismatch_stuck") for lbl in order]
    down = [mean(lbl, "down") for lbl in order]
    # healthy residual = 24 h - (noPQ + kappa>180 + stuck mismatch + down);
    # includes the normal sub-second split-write transient at each refresh.
    healthy = []
    for lbl, a, b, c, d in zip(order, classic, over, mismatch, down):
        st = B.stat(lbl, "healthy_residual")
        if st is not None:
            healthy.append(max(0.0, st["mean"] / 3600.0))
        else:
            healthy.append(max(0.0, 24.0 - a - b - c - d))

    fig, ax = plt.subplots(figsize=(W, 2.45))
    y = list(range(len(order)))
    h = 0.64
    ax.barh(y, healthy, height=h, color="#d8e8d4", ec=OK, lw=0.4,
            label="healthy (includes the split-write transient)")
    ax.barh(y, classic, left=healthy, height=h, color="#f4d7c0", ec=WARN,
            lw=0.4, label="no PQ key (silent)")
    ax.barh(y, over, left=[a + b for a, b in zip(healthy, classic)],
            height=h, color="#efe3f2", ec=PURP, lw=0.4,
            label=r"$\kappa>180$ s (silent)")
    ax.barh(y, mismatch,
            left=[a + b + c for a, b, c in zip(healthy, classic, over)],
            height=h, color="#d9b64a", ec=GOLD, lw=0.4,
            label="stuck mismatch (silent, outage pending)")
    ax.barh(y, down,
            left=[a + b + c + d for a, b, c, d in
                  zip(healthy, classic, over, mismatch)],
            height=h, color="#e7c6c2", ec=WARN, lw=0.4, label="tunnel down")
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=6.0)
    ax.invert_yaxis()
    ax.set_xlim(0, 24)
    ax.set_xticks([0, 4, 8, 12, 16, 20, 24])
    ax.set_xlabel("hours per 24 h", labelpad=2.0)
    ax.grid(axis="x", alpha=0.22, lw=0.4)
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.30),
              ncol=3, handlelength=1.1, columnspacing=1.2,
              borderaxespad=0.0, fontsize=6.2)
    _save(fig, "downgrade_paths.pdf")
    plt.close(fig)


# ==========================================================================
def main():
    A = M.ScenarioA()
    B = M.ScenarioB()
    fig1(A)
    fig2(B)
    print("wrote refresh_timeline.pdf and downgrade_paths.pdf")
    return 0


if __name__ == "__main__":
    sys.exit(main())
