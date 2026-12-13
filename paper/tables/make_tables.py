#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the data-driven table floats from the simulation and solver
artefacts.

Writing tables by hand is how numbers drift, so every data cell of the two
floats below is emitted here from what the artefacts actually contain:

    tables/tab_sim.tex       <- data/sim_v2_summary.json
                                  Scenario A: per-cycle silent window, erasure
                                    counts and Wilson intervals, for the
                                    three-message model and the two-message
                                    arm
                                  Scenario B: hours per 24 h per configuration,
                                    with the keypair-age column that shows the
                                    correction
    tables/tab_proverif.tex  <- proverif/out/results.json

The generator emits complete `table*` floats (not bare tabular bodies) because
`\\input` of a bare body inside an alignment interacts badly with booktabs'
`\\noalign` rules.

Usage: python make_tables.py
"""

import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
DATA = REPO / "data"
PV = REPO / "proverif"

SECONDS_PER_HOUR = 3600.0


def fmt_int(n):
    """Thousands separator that survives in text mode without siunitx."""
    return "{:,}".format(n).replace(",", "{,}")


# --------------------------------------------------------------- scenario A
def scenario_a_rows():
    summary = json.loads((DATA / "sim_v2_summary.json").read_text(encoding="utf-8"))
    cells = summary["scenario_a"]["cells"]

    def cell(msgs, loss):
        return cells[f"msgs={msgs}|loss={loss:.2f}"]

    losses = [0.0, 0.05, 0.10, 0.20, 0.30]
    out = []
    for p in losses:
        c3 = cell(3, p)
        c2 = cell(2, p)
        m = c3["metrics"]
        er = c3["erasure_rate"]
        er2 = c2["erasure_rate"]
        if er["raw_numerator"] == 0:
            rate = "$0/%s$" % fmt_int(er["raw_denominator"])
        else:
            rate = r"$%s/%s$" % (fmt_int(er["raw_numerator"]),
                                 fmt_int(er["raw_denominator"]))
        if er["raw_numerator"] == 0:
            ci = "$[0, %.3f]$" % (100 * er["wilson95_high"])
        else:
            ci = r"$[%.3f, %.3f]$" % (100 * er["wilson95_low"],
                                      100 * er["wilson95_high"])
        rate2 = r"$%s/%s$" % (fmt_int(er2["raw_numerator"]),
                              fmt_int(er2["raw_denominator"]))
        out.append(
            r"%d\%% & %s & %.2f & %.2f & %.2f & %s & %s & %s \\"
            % (int(round(p * 100)), fmt_int(c3["n_cycles"]),
               m["silent_window_s"]["mean"], m["silent_window_s"]["p95"],
               m["silent_window_s"]["max"], rate, ci, rate2))
    return out


LABELS = [
    ("baseline", "baseline"),
    ("never-persistent-5pct", "never negotiated, $5\\%$, persistent"),
    ("never-persistent-25pct", "never negotiated, $29\\%$, persistent"),
    ("never-transient-5pct", "never negotiated, $5\\%$, transient"),
    ("never-transient-25pct", "never negotiated, $27\\%$, transient"),
    ("crash-0.05/h", "crash $0.05$\\,h$^{-1}$"),
    ("crash-0.20/h", "crash $0.20$\\,h$^{-1}$"),
    ("crash-1.00/h", "crash $1.00$\\,h$^{-1}$"),
    ("rpblocked-perm", "port blocked, permanent"),
    ("rpblocked-transient", "port blocked, transient"),
    ("mixed", "mixed"),
]


# --------------------------------------------------------------- scenario B
def scenario_b_rows():
    summary = json.loads((DATA / "sim_v2_summary.json").read_text(encoding="utf-8"))
    configs = summary["scenario_b"]["configs"]

    def hours(cfg, key):
        return cfg["metrics"][key]["mean"] / SECONDS_PER_HOUR

    out = []
    for key, label in LABELS:
        if key not in configs:
            continue
        c = configs[key]
        out.append(
            "%-46s & %.1f\\%% & %.2f & %.2f & %.2f & %.2f & %.2f & \\\\"
            % (label, 100 * c["realized_never_negotiated_fraction"],
               hours(c, "classic_pq_unprotected_s"),
               hours(c, "composition_age_gt_180_s"),
               hours(c, "transport_key_age_gt_180_s"),
               hours(c, "psk_mismatch_s"),
               hours(c, "dataplane_down_s")))
    return out


SIM_HEAD = r"""\begin{table*}[t]
\caption{Upper block: scenario~A, $1000$ one-hour runs per loss level, seed
$20261213$. $W$ is the unsignalled stale interval, in seconds, under the
three-message model; the last two columns repeat the erasure count and rate
under the two-message convention of our earlier analysis, because the
difference between them is one of the results. ``Rate'' is a raw count over a
denominator with a Wilson $95\%$ interval; a zero count is printed as $0/n$
rather than as $0.00\%$. Lower block: scenario~B, $400$ runs of $24$\,h per
configuration, hours per $24$\,h averaged over runs. The ``kp $>180$'' column
is identically zero: \WG{} bounds the data-plane key age itself, which is why
the unbounded quantity is the composition age and not the key age. Every cell
is emitted from \code{data/sim\_v2\_summary.json} by
\code{tables/make\_tables.py}.}
\label{tab:sim}
\centering
\footnotesize
\begin{tabular}{@{}lrrrrrrr@{}}
\toprule
\multicolumn{8}{@{}l}{\emph{Scenario A: silent window and erasure, three
messages per attempt compared with two}}\\
loss & cycles & mean $W$ & $p_{95}$ & max $W$ & erased (3 msg) &
rate $[95\%]$ & erased (2 msg) \\
\midrule
"""

SIM_MID = r"""\midrule
\multicolumn{8}{@{}l}{\emph{Scenario B: hours per $24$\,h, by
configuration}}\\
configuration & never & no PQ key & $\kappa>180$\,s & kp $>180$\,s &
PSK mismatch & down & \\
\midrule
"""

SIM_TAIL = r"""\bottomrule
\end{tabular}
\end{table*}
"""


ROW = {
    "base": "base model",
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
            if v is None:
                cells.append("--")
            elif v and name == "base" and q == "Q2":
                # true, but no rule can emit the goal: vacuous
                cells.append("$\\dagger$")
            elif v:
                cells.append("\\checkmark")
            else:
                cells.append("\\textbf{\\textsf{x}}")
        body.append(f"{ROW[name]} & " + " & ".join(cells) + " \\\\")
    return r"""\begin{table*}[t]
\caption{Upper block: ProVerif 2.05 results for the four queries of
Section~\ref{s:models} against the base model and the four mutants.
\checkmark{} = the query holds on every trace of the model, $\dagger$ = it
holds vacuously because no rule can emit the goal event, \textbf{\textsf{x}}
= a counterexample was found. The diagonal shows that the four queries are
falsifiable and mutually discriminating \emph{with respect to the
abstraction}; it is not a statement about the Rust implementation and does not
identify a guard in it (Section~\ref{s:symbolic}). Lower block: the status of
each formal artefact and of the paper-level claims they are sometimes taken to
support.}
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
\bottomrule
\end{tabular}

\smallskip
\begin{tabular}{@{}l p{11.6cm}@{}}
\toprule
\multicolumn{2}{@{}l}{\emph{Artefact status: what each one does and does not
establish}}\\
artefact & establishes / does not establish \\
\midrule
\code{proverif/rosenpass\_refresh.pv} & Q0, Q1, Q3 hold structurally; Q2
vacuous. Bounded: retry loop unrolled once. Establishes nothing about the Rust
code. \\
\code{proverif/mutants/*.pv} & each of the four queries is falsifiable by a
one-rule edit. Does not establish that any code guard is correctly modelled. \\
\code{lean/Combiner.lean} & builds; no \code{sorry}; only \code{propext} and
\code{Quot.sound}. Two-hop arithmetic over $\mathbb{N}$, counts not
probabilities; coupling lemma not instantiated. \\
\eqref{eq:additive}--\eqref{eq:anyone} & paper argument under assumption
\textup{(Ext)}; the two per-component reductions are not given, so the
combiner is \emph{not} proved IND-CCA. \\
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
