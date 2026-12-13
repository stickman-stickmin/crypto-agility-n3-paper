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


# Scenario A (the loss scan) is emitted by make_numbers.py as tab_sens.tex,
# together with the generated macros of generated/numbers.tex.  It moved there
# because the scan is the sensitivity analysis of the loss parameter and the
# effective-attempt column had to be computed from the rate itself (review v2,
# S3.5 and S5.6 item 12); keeping it in two floats was duplication.
#
# Row labels carry the NOMINAL fleet fraction q that the model is run with, not
# the realised fraction the sampler produced.  The realised value is a sampled
# statistic (q=0.25 gave 29.0% and 26.8% in the two arms, a +-1.9 sigma draw) and
# belongs in the "never" column, where it is read from the summary JSON.  The
# earlier version printed the realised value in the label and the nominal one in
# the text, which is what review v2 S5.4 objected to.
LABELS = [
    ("baseline", "baseline"),
    ("never-persistent-5pct", "never negotiated, $q=5\\%$, persistent"),
    ("never-persistent-25pct", "never negotiated, $q=25\\%$, persistent"),
    ("never-transient-5pct", "never negotiated, $q=5\\%$, transient"),
    ("never-transient-25pct", "never negotiated, $q=25\\%$, transient"),
    ("crash-ind-0.05/h", "crash, one peer, $0.05$\\,h$^{-1}$"),
    ("crash-ind-0.20/h", "crash, one peer, $0.20$\\,h$^{-1}$"),
    ("crash-ind-1.00/h", "crash, one peer, $1.00$\\,h$^{-1}$"),
    ("crash-pair-0.05/h", "crash, both peers, $0.05$\\,h$^{-1}$"),
    ("crash-pair-0.20/h", "crash, both peers, $0.20$\\,h$^{-1}$"),
    ("crash-pair-1.00/h", "crash, both peers, $1.00$\\,h$^{-1}$"),
    ("rpblocked-perm", "port blocked, permanent"),
    ("rpblocked-transient", "port blocked, transient"),
    ("mixed", "mixed"),
]


# --------------------------------------------------------------- scenario B
def scenario_b_rows():
    summary = json.loads((DATA / "sim_v3_summary.json").read_text(encoding="utf-8"))
    configs = summary["scenario_b"]["configs"]

    def hours(cfg, key):
        return cfg["mean_hours"][key]

    out = []
    for key, label in LABELS:
        if key not in configs:
            continue
        c = configs[key]
        hours_silent = (hours(c, "classic_pq_unprotected_s")
                        + hours(c, "kappa_gt180_s")
                        + hours(c, "mismatch_forwarding_s"))
        out.append(
            "%-44s & %.1f\\%% & %.2f & %.2f & %.2f & %.2f & %.2f \\\\"
            % (label, 100 * c["realized_never_negotiated_fraction"],
               hours(c, "classic_pq_unprotected_s"),
               hours(c, "kappa_gt180_s"),
               hours(c, "mismatch_forwarding_s"),
               hours(c, "dataplane_down_s"),
               hours_silent))
    return out


SIM_HEAD = r"""\begin{table*}[!tp]
\caption{Scenario~B: $400$ runs of $24$\,h per configuration, hours per
$24$\,h averaged over runs. Output of the abstract model of
Section~\ref{s:simulation}, not a measurement of a tunnel; intervals in the
artefact are within-model. Row labels carry the \emph{nominal} fleet fraction
$q$; the ``never'' column is the \emph{realised} fraction, a property of the
sampler. The three silent columns partition forwarding time that no interface
reports: no post-quantum material, a shared key older than $180$\,s, and a
disagreement between the two configured values---the state in which the tunnel
still forwards and the next \WG{} handshake cannot succeed. No configuration
produces a data-plane key older than $180$\,s, so that column does not appear.
``One peer'' and ``both peers'' are the two crash regimes of
Section~\ref{s:simulation}. Emitted from \code{data/sim\_v3\_summary.json}
by \code{tables/make\_tables.py}.}
\label{tab:sim}
\centering
\footnotesize
\begin{tabular}{@{}lrrrrrr@{}}
\toprule
configuration & never & no PQ key & $\kappa>180$\,s & PSK mismatch & down &
silent \\
\midrule
"""

SIM_MID = r"""\midrule
%\multicolumn{7}{@{}l}{\emph{(continued)}}\\
"""

SIM_TAIL = r"""\bottomrule
\end{tabular}
\end{table*}
"""


ROW = {
    "base": "base model",
    "mut_leak": "mutant: PSK on the wire",
    "mut_static": "mutant: default key on failure",
    "mut_kp_keep": "mutant: forward past the deadline",
    "mut_fallback": "mutant: fall back to classic",
    "mut_kp_ghost": "mutant: packet on an uninstalled keypair",
}

QUERY_ORDER = ("Q0", "Q1", "Q2", "Q3", "Q4")


def proverif_float():
    res = json.loads((PV / "out" / "results.json").read_text(encoding="utf-8"))
    body = []
    for name in ["base", "mut_leak", "mut_static", "mut_kp_keep",
                 "mut_fallback", "mut_kp_ghost"]:
        r = res.get(name, {})
        cells = []
        for q in QUERY_ORDER:
            v = r.get(q, {}).get("result")
            if v is None:
                cells.append("--")
            elif v and name == "base" and q == "Q2":
                # true because no rule emits the goal: the deadline is
                # enforced by construction, not by a modelled timer
                cells.append("$\\dagger$")
            elif v:
                cells.append("\\checkmark")
            else:
                cells.append("\\textbf{\\textsf{x}}")
        body.append(f"{ROW[name]} & " + " & ".join(cells) + " \\\\")
    return r"""\begin{table*}[!tp]
\caption{Upper block: ProVerif 2.05 results for the five queries of
Section~\ref{s:models} against the base model and the five mutants.
\checkmark{} = the query holds on every trace of the model; $\dagger$ = it
holds because no rule emits the goal event, i.e.\ the deadline is enforced by
construction rather than by a modelled timer (Q2, Section~\ref{s:models});
\textbf{\textsf{x}} = a counterexample was found. The diagonal shows that the
five queries are falsifiable and mutually discriminating \emph{with respect to
the abstraction}; it is not a statement about the Rust implementation and does
not identify a guard in it (Section~\ref{s:models}). Q2 is the restated
fail-closed query: the model now carries a keypair object, so it can say
``no packet on a keypair past its deadline'' instead of the unstatable ``no
forwarding after an erasure''. Lower block: the status of each formal artefact
and of the paper-level claims they are sometimes taken to support.}
\label{tab:sym}
\centering
\footnotesize
\begin{minipage}{0.60\linewidth}
\centering
\begin{tabular}{@{}l*{5}{c}@{}}
\toprule
model & Q0 & Q1 & Q2 & Q3 & Q4 \\
\midrule
""" + "\n".join(body) + r"""
\bottomrule
\end{tabular}
\end{minipage}

\smallskip
\noindent\emph{Queries:} Q0 the static PSK never reaches the wire; Q1 a key
used while stale was delivered by a handshake; Q2 no packet rides a keypair
past its deadline; Q3 classic mode only for a peer that never negotiated;
Q4 every packet rides a keypair a handshake installed.

\smallskip
\begin{tabular}{@{}l p{11.6cm}@{}}
\toprule
\multicolumn{2}{@{}l}{\emph{Artefact status: what each one does and does not
establish}}\\
artefact & establishes / does not establish \\
\midrule
\code{proverif/rosenpass\_refresh.pv} & Q0, Q1, Q3, Q4 hold; Q2 holds
structurally (the post-deadline forwarding rule does not exist). The model
carries a keypair object, so post-erasure forwarding is now \emph{expressed}:
\code{Forward} occurs between \code{Erased} and \code{KeypairExpired}.
Bounded: retry loop unrolled once; no timers. Establishes nothing about the
Rust code. \\
\code{proverif/mutants/*.pv} & each of the five queries is falsifiable by a
one-rule edit, including Q2 and Q4. Does not establish that any code guard is
correctly modelled. \\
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
    b = scenario_b_rows()
    (HERE / "tab_sim.tex").write_text(
        SIM_HEAD + "\n".join(b) + "\n" + SIM_TAIL,
        encoding="utf-8", newline="\n")
    (HERE / "tab_proverif.tex").write_text(proverif_float(),
                                           encoding="utf-8", newline="\n")
    print(f"wrote tab_sim.tex ({len(b)} rows) and tab_proverif.tex")
    print("tab_sens.tex and generated/numbers.tex come from make_numbers.py")
