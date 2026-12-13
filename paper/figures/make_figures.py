#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Produce the three vector figures of the paper from the simulation CSVs.

    figures/refresh_timeline.pdf   fig1  (C2)
    figures/downgrade_paths.pdf    fig2  (C3)
    figures/combiner.pdf           fig3  (C1)

Every data-driven element is read from data/*.csv, so each plotted number can
be traced back to the script and to the fixed seed.  Only fig2(a) and fig3 are
schematics; both are labelled as such in the caption.

Usage: python make_figures.py
"""

import collections
import csv
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE.parent.parent / "data"
W1 = 3.5

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["DejaVu Serif"],
    "mathtext.fontset": "dejavuserif",
    "font.size": 7,
    "axes.labelsize": 7,
    "axes.titlesize": 7,
    "xtick.labelsize": 6.5,
    "ytick.labelsize": 6.5,
    "legend.fontsize": 6.2,
    "axes.linewidth": 0.6,
    "lines.linewidth": 1.0,
    "pdf.fonttype": 42,
    "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02,
})

INK = "#1b1b1b"
GREY = "#6e6e6e"
ACCENT = "#1f4e79"
WARN = "#b03a2e"
PURP = "#6c3483"


def _save(fig, name):
    fig.savefig(HERE / name)
    pv = HERE / "preview"
    pv.mkdir(exist_ok=True)
    fig.savefig(pv / (pathlib.Path(name).stem + ".png"), dpi=220)


# --------------------------------------------------------------- fig1 ------
def fig1():
    rows = list(csv.DictReader(open(DATA / "refresh_sim.csv", encoding="utf-8")))
    by_loss = collections.defaultdict(list)
    for r in rows:
        by_loss[float(r["loss"])].append(float(r["silent_window_s"]))
    losses = sorted(by_loss)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(W1 * 1.92, 1.65))

    # ---- (a) state timeline, straight from protocol.rs L108-110 -----------
    ax1.set_xlim(0, 200)
    ax1.set_ylim(0, 4.3)
    ax1.get_yaxis().set_visible(False)
    for s in ("left", "right", "top"):
        ax1.spines[s].set_visible(False)
    ax1.set_xlabel("time since session creation (s)", labelpad=1.5)

    ax1.axvspan(0, 120, color="#cfe0ef", lw=0)
    ax1.axvspan(120, 180, color="#f4d7c0", lw=0)
    ax1.axvspan(180, 200, color="#e7c6c2", lw=0)

    ax1.text(60, 3.75, "young", ha="center", fontsize=6.2, color=INK)
    ax1.text(150, 3.75, "stale, no signal", ha="center", fontsize=6.2, color=INK)
    ax1.text(199, 3.75, "erased", ha="right", fontsize=6.0, color=WARN)

    ax1.axvline(120, color=INK, lw=0.7, ls="--")
    ax1.axvline(180, color=WARN, lw=1.0)
    ax1.annotate("", xy=(178, 2.25), xytext=(122, 2.25),
                 arrowprops=dict(arrowstyle="<->", lw=0.7, color=ACCENT))
    ax1.text(150, 2.45, "silent window $\\leq$ 60 s", ha="center", fontsize=6.2,
             color=ACCENT)
    ax1.text(118, 0.95, "$T_{\\mathrm{rekey}}$ = 120/130 s", ha="right",
             fontsize=6.0, color=INK)
    ax1.text(178, 0.95, "$T_{\\mathrm{reject}}$ = 180 s", ha="right",
             fontsize=6.0, color=WARN)
    ax1.text(60, 1.55, "PSK valid for forwarding", ha="center", fontsize=6.0,
             color=GREY)

    # ---- (b) survival of the silent window -------------------------------
    for i, p in enumerate(losses):
        d = sorted(by_loss[p])
        n = len(d)
        xs, ys = [0.0], [1.0]
        for k, v in enumerate(d):
            if v > xs[-1]:
                xs.append(v)
                ys.append(1.0 - k / n)
        xs.append(max(d))
        ys.append(0.0)
        ax2.step(xs, ys, where="post",
                 color=plt.cm.viridis(0.12 + 0.78 * i / max(1, len(losses) - 1)),
                 label=f"{int(p*100)}% loss")
    ax2.set_xlim(0, 62)
    ax2.set_ylim(-0.02, 1.02)
    ax2.set_xlabel("silent window duration (s)", labelpad=1.5)
    ax2.set_ylabel(r"$\Pr[W > x]$", labelpad=1.5)
    ax2.legend(frameon=False, loc="upper right", handlelength=1.2,
               borderaxespad=0.2, labelspacing=0.25)
    ax2.grid(alpha=0.25, lw=0.4)

    fig.tight_layout(pad=0.25, w_pad=1.4)
    _save(fig, "refresh_timeline.pdf")
    plt.close(fig)


# --------------------------------------------------------------- fig2 ------
def fig2():
    rows = list(csv.DictReader(open(DATA / "downgrade_sim.csv",
                                    encoding="utf-8")))
    by = collections.defaultdict(list)
    for r in rows:
        by[r["scenario"]].append(r)

    fig = plt.figure(figsize=(W1 * 1.92, 2.0))
    gs = fig.add_gridspec(1, 2, width_ratios=[1.0, 1.02], wspace=0.28)

    # ---- (a) schematic of the degradation paths --------------------------
    ax = fig.add_subplot(gs[0, 0])
    ax.set_xlim(-0.35, 11.15)
    ax.set_ylim(0, 10)
    ax.axis("off")
    ax.set_title("(a) degradation paths (schematic)", loc="left", fontsize=7,
                 pad=2)

    def box(x, y, w, h, text, fc="#ffffff", ec=INK, fs=5.8, tc=INK):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.08",
                                    fc=fc, ec=ec, lw=0.6))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                fontsize=fs, color=tc)

    def arrow(x0, y0, x1, y1, col=INK):
        ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle="-|>",
                                     mutation_scale=5, lw=0.6, color=col,
                                     shrinkA=1.5, shrinkB=1.5))

    box(0.10, 8.40, 3.2, 1.15, "no peer /\nnever negotiates",
        fc="#f6e7e5", ec=WARN)
    box(6.40, 8.40, 3.6, 1.15, "handshake\nsucceeds", fc="#e3edf6", ec=ACCENT)

    box(0.10, 6.20, 3.2, 1.15, "CLASSIC\nno PSK at all", fc="#f4d7c0", ec=WARN)
    box(3.70, 6.20, 2.9, 1.15, "ACTIVE\nfresh PQ PSK", fc="#e3edf6", ec=ACCENT)
    box(7.50, 6.20, 3.1, 1.15, "FROZEN\n(process gone)",
        fc="#efe3f2", ec=PURP)

    box(3.70, 3.90, 2.9, 1.15, "STALE $\\leq$60 s\nsilent",
        fc="#f4d7c0", ec=WARN)
    box(3.70, 1.60, 2.9, 1.15, "ERASED\ntunnel down", fc="#e7c6c2", ec=WARN)

    arrow(1.70, 8.40, 1.70, 7.35, WARN)
    arrow(8.20, 8.40, 5.15, 7.35, ACCENT)
    arrow(6.60, 6.775, 7.50, 6.775, PURP)
    arrow(5.15, 6.20, 5.15, 5.05, WARN)
    arrow(5.15, 3.90, 5.15, 2.75, WARN)
    ax.text(5.60, 5.60, "rekey due", fontsize=5.4, color=WARN)
    ax.text(5.60, 3.30, "180 s", fontsize=5.4, color=WARN)

    ax.text(0.10, 0.55, "arrows follow the source, colours are explained "
            "in the caption", fontsize=5.0, color=GREY, style="italic",
            va="bottom")

    # ---- (b) 24 h time budget --------------------------------------------
    ax2 = fig.add_subplot(gs[0, 1])
    order = ["baseline", "never-5pct", "never-25pct", "crash-0.05/h",
             "crash-0.20/h", "crash-1.00/h", "rpblocked", "mixed"]
    lab = {"baseline": "baseline", "never-5pct": "never 5%",
           "never-25pct": "never 25%", "crash-0.05/h": "crash .05/h",
           "crash-0.20/h": "crash .20/h", "crash-1.00/h": "crash 1/h",
           "rpblocked": "port blocked", "mixed": "mixed"}
    order = [o for o in order if o in by]

    classic, stale, down = [], [], []
    for o in order:
        rs = by[o]
        n = len(rs)
        classic.append(sum(float(r["pq_unprotected_s"]) for r in rs) / n / 3600)
        stale.append(sum(float(r["stale_over_180_s"]) for r in rs) / n / 3600)
        down.append(sum(float(r["outage_down_s"]) for r in rs) / n / 3600)
    y = list(range(len(order)))
    hh = 0.62
    ax2.barh(y, classic, height=hh, color="#f4d7c0", ec=WARN, lw=0.4,
             label="no PQ key (silent)")
    ax2.barh(y, stale, left=classic, height=hh, color="#efe3f2", ec=PURP,
             lw=0.4, label="key age $>$180 s")
    ax2.barh(y, down, left=[a + b for a, b in zip(classic, stale)],
             height=hh, color="#e7c6c2", ec=WARN, lw=0.4, label="tunnel down")
    ax2.set_yticks(y)
    ax2.set_yticklabels([lab[o] for o in order], fontsize=6.0)
    ax2.invert_yaxis()
    ax2.set_xlabel("hours per 24 h", labelpad=1.5)
    ax2.set_title("(b) where the 24 h budget goes", loc="left", fontsize=7,
                  pad=2)
    ax2.grid(axis="x", alpha=0.25, lw=0.4)
    ax2.set_xlim(0, 24)
    ax2.legend(frameon=False, loc="upper right", fontsize=5.6,
               handlelength=1.1, borderaxespad=0.2, labelspacing=0.25)

    _save(fig, "downgrade_paths.pdf")
    plt.close(fig)


# --------------------------------------------------------------- fig3 ------
def fig3():
    fig, ax = plt.subplots(figsize=(W1 * 1.92, 1.65))
    ax.set_xlim(-0.35, 20.25)
    ax.set_ylim(0, 10)
    ax.axis("off")

    def box(x, y, w, h, text, fc="#ffffff", ec=INK, fs=5.8, tc=INK):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.08",
                                    fc=fc, ec=ec, lw=0.6))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                fontsize=fs, color=tc)

    def arrow(x0, y0, x1, y1, col=INK):
        ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle="-|>",
                                     mutation_scale=5, lw=0.6, color=col,
                                     shrinkA=1.5, shrinkB=1.5))

    box(0.10, 7.70, 3.5, 1.25, "ct$_1$\nMcEliece-460896", fc="#e3edf6")
    box(0.10, 6.15, 3.5, 1.25, "ct$_2$\nMcEliece-460896", fc="#e3edf6")
    box(0.10, 4.60, 3.5, 1.25, "ct$_3$\nKyber-512", fc="#e3edf6")
    box(0.10, 3.05, 3.5, 1.25, "PSK$_{\\mathrm{init}}$\n(out of band)",
        fc="#f2f2f2")

    box(4.35, 2.85, 3.3, 6.35,
        "$\\mathrm{ck}$\n\nHMAC-BLAKE2b-256\nchained mix\n\n"
        "prftree.rs `mix`\nprotocol.rs L1246", fc="#eef4ea", fs=5.8)
    box(8.30, 4.75, 2.6, 1.50, "labeled PRF\ntree $\\to$ OSK", fc="#eef4ea")
    box(11.60, 4.75, 2.3, 1.50, "OSK\n$=$ WG PSK", fc="#fdf3d8", ec="#a67c00")
    box(14.60, 4.45, 5.2, 2.10,
        "WireGuard\n`wg set ... preshared-key`\napp_server.rs L634",
        fc="#f6e7e5", ec=WARN, fs=5.4)

    for yy in (8.325, 6.775, 5.225, 3.675):
        arrow(3.60, yy, 4.35, 6.05 if yy > 5 else 5.95)
    arrow(7.65, 5.50, 8.30, 5.50)
    arrow(10.90, 5.50, 11.60, 5.50)
    arrow(13.90, 5.50, 14.60, 5.50)

    ax.text(0.10, 9.60, "combiner (top) and the reduction chain it is proved "
            "against (Lean, tier B)", fontsize=6.3)
    ax.text(0.10, 1.95,
            "L1:  $\\Pr[G_1]-\\Pr[G_0] \\leq \\varepsilon_1$"
            "        reduce to the McEliece games", fontsize=6.0)
    ax.text(0.10, 1.25,
            "L2:  $\\Pr[G_2]-\\Pr[G_1] \\leq \\varepsilon_2$"
            "        reduce to the Kyber-512 game", fontsize=6.0)
    ax.text(0.10, 0.55,
            "L3:  $\\mathrm{Adv}^{\\mathrm{comb}}"
            " \\leq \\varepsilon_1+\\varepsilon_2+\\delta$"
            "        telescoping; $\\delta$ = PRF term", fontsize=6.0)

    _save(fig, "combiner.pdf")
    plt.close(fig)


if __name__ == "__main__":
    fig1()
    fig2()
    fig3()
    print("wrote refresh_timeline.pdf, downgrade_paths.pdf, combiner.pdf")
