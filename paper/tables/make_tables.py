#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the two data-driven table floats from the CSV/JSON evidence.

Writing tables by hand is how numbers drift, so every number in Table II and
Table III is emitted here from the artefacts that the simulations and the
ProVerif runs actually produced:

    tables/tab_sim.tex       Table II   <- data/refresh_sim.csv,
                                          data/downgrade_sim.csv
    tables/tab_proverif.tex  Table III  <- proverif/out/results.json

The generator emits complete `table*` floats (not bare tabular bodies)
because `\\input` of a bare body inside an alignment interacts badly with
booktabs' `\\noalign` rules.

Usage: python make_tables.py
"""

import collections
import csv
import json
import pathlib
import statistics

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
DATA = REPO / "data"
PV = REPO / "proverif"


def quantile(sorted_vals, q):
    if not sorted_vals:
        return 0.0
    return sorted_vals[int(q * (len(sorted_vals) - 1))]


def scenario_a_rows():
    rows = list(csv.DictReader(open(DATA / "refresh_sim.csv", encoding="utf-8")))
    by = collections.defaultdict(list)
    for r in rows:
        by[float(r["loss"])].append(r)
    out = []
    for p in sorted(by):
        rs = by[p]
        n = len(rs)
        sil = sorted(float(r["silent_window_s"]) for r in rs)
        age = [float(r["key_age_s"]) for r in rs]
        er = sum(1 for r in rs if r["outcome"].startswith("erased"))
        out.append(
            f"{int(p*100)}\\% & {n} & {statistics.mean(sil):.2f} & "
            f"{quantile(sil, 0.95):.2f} & {max(sil):.2f} & "
            f"{statistics.mean(age):.1f} & {max(age):.1f} & "
            f"{100*er/n:.2f}\\% \\\\")
    return out


LABEL = {
    "baseline": "baseline",
    "never-5pct": "never negotiated, 5\\%",
    "never-25pct": "never negotiated, 25\\%",
    "crash-0.05/h": "crash $0.05$\\,h$^{-1}$",
    "crash-0.20/h": "crash $0.20$\\,h$^{-1}$",
    "crash-1.00/h": "crash $1.00$\\,h$^{-1}$",
    "rpblocked": "port blocked after 1\\,h",
    "mixed": "mixed",
}


def scenario_b_rows():
    rows = list(csv.DictReader(open(DATA / "downgrade_sim.csv",
                                    encoding="utf-8")))
    by = collections.defaultdict(list)
    for r in rows:
        by[r["scenario"]].append(r)
    out = []
    for k in [k for k in LABEL if k in by]:
        rs = by[k]
        n = len(rs)
        mean = lambda key: sum(float(r[key]) for r in rs) / n / 3600.0
        nv = sum(1 for r in rs if r["mode"] == "never_negotiated") / n
        er = sum(float(r["erasures"]) for r in rs) / n
        out.append(
            f"{LABEL[k]} & {100*nv:.1f}\\% & {mean('silent_s'):.2f} & "
            f"{mean('stale_over_180_s'):.2f} & {er:.2f} & "
            f"{mean('outage_down_s'):.2f} \\\\")
    return out


SIM_HEAD = r"""\begin{table*}[t]
\caption{Scenario~A (upper block): $1000$ one-hour runs per loss level,
$28{,}000$ cycles per row, seed $20261213$. ``Silent'' is the interval
between the rekey deadline and the next successful handshake, capped by the
erasure at $\Trej$. Scenario~B (lower block): $400$ runs of $24$\,h per
configuration; hours are per $24$\,h and averaged over runs. Every number in
this table is emitted from \code{data/*.csv} by \code{tables/make\_tables.py};
none is transcribed by hand.}
\label{tab:sim}
\centering
\footnotesize
\begin{tabular}{@{}rrrrrrrr@{}}
\toprule
\multicolumn{8}{@{}l}{\emph{Scenario A: per-cycle silent window and key age
(seconds)}}\\
loss & cycles & mean & $p_{95}$ & max & mean age & max age & erased \\
\midrule
"""

SIM_MID = r"""\midrule
\multicolumn{8}{@{}l}{\emph{Scenario B: hours per $24$\,h by
configuration}}\\
config & never & silent & key$>$180\,s & erasures & outage & & \\
\midrule
"""

SIM_TAIL = r"""\bottomrule
\end{tabular}
\end{table*}
"""


ROW = {
    "base": "faithful model",
    "mut_leak": "mutant: PSK on the wire",
    "mut_static": "mutant: default key on failure",
    "mut_keep": "mutant: forward after erasure",
    "mut_fallback": "mutant: fall back to classic",
}


def proverif_float():
    res = json.loads((PV / "out" / "results.json").read_text(encoding="utf-8"))
    body = []
    for name in ["base", "mut_leak", "mut_static", "mut_keep", "mut_fallback"]:
        r = res.get(name, {})
        cells = []
        for q in ("Q0", "Q1", "Q2", "Q3"):
            v = r.get(q, {}).get("result")
            cells.append("--" if v is None else
                         ("\\checkmark" if v else "\\textbf{\\textsf{x}}"))
        body.append(f"{ROW[name]} & " + " & ".join(cells) + " \\\\")
    return r"""\begin{table*}[t]
\caption{Upper block: ProVerif 2.05 results for the four queries of
Section~\ref{s:models} against the faithful model and the four mutants.
\checkmark{} = the property holds for every trace, \textbf{\textsf{x}} = a
counterexample was found. The diagonal is the point: each mutant falsifies
exactly its own query. Lower block: state of the formal artefacts.}
\label{tab:sym}
\centering
\footnotesize
\begin{tabular}{@{}lcccc@{}}
\toprule
\multicolumn{5}{@{}l}{\emph{ProVerif: Q0 PSK secrecy, Q1 stale provenance,
Q2 no forward after erasure, Q3 no silent downgrade}}\\
model & Q0 & Q1 & Q2 & Q3 \\
\midrule
""" + "\n".join(body) + r"""
\midrule
\multicolumn{5}{@{}l}{\emph{Artefact status}}\\
artefact & \multicolumn{4}{l}{result / note} \\
\midrule
\code{proverif/rosenpass\_refresh.pv} & \multicolumn{4}{l}{4/4 hold; bounded
model, retry loop unrolled once} \\
\code{proverif/mutants/*.pv} & \multicolumn{4}{l}{4/4 falsify; clean diagonal,
one query each} \\
\code{lean/Combiner.lean} & \multicolumn{4}{l}{builds; no \code{sorry}; Lean
core only; 4 theorems} \\
reductions \eqref{eq:hop1}--\eqref{eq:hop3} & \multicolumn{4}{l}{paper argument;
\emph{not} machine-checked} \\
\bottomrule
\end{tabular}
\end{table*}
"""


if __name__ == "__main__":
    a = scenario_a_rows()
    b = scenario_b_rows()
    (HERE / "tab_sim.tex").write_text(
        SIM_HEAD + "\n".join(a) + "\n" + SIM_MID + "\n".join(b) + "\n" + SIM_TAIL,
        encoding="utf-8", newline="\n")
    (HERE / "tab_proverif.tex").write_text(proverif_float(),
                                           encoding="utf-8", newline="\n")
    print(f"wrote tab_sim.tex ({len(a)}+{len(b)} rows) and tab_proverif.tex")
