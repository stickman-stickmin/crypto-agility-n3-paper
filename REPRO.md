# Reproducing everything in the paper

Paper: *Fail-Closed but Unobserved: Key-Refresh Agility and Lifecycle
Observability in Hybrid WireGuard–Rosenpass VPNs* (v2, post-review revision;
19 pages).

Every number in the paper is produced by one of the commands below from the
artefacts committed in this repository. Nothing is transcribed by hand:
`paper/tables/make_tables.py` reads the simulation summary and the ProVerif
results and emits the LaTeX floats, and `paper/figures/make_figures.py` reads
the same artefacts and emits the vector figures.

Two simulation families are kept on purpose. `data/sim_v2.py` is the model the
paper reports; `data/sim_refresh.py`, `data/sim_downgrade.py` and
`data/sim_sensitivity.py` are the earlier two-message family, and the
difference between the two is itself one of the results (Table V, upper
block).

## 0. Environment

| Component | Version used | Needed for |
| --- | --- | --- |
| MiKTeX | 25.12 (`pdflatex` 4.23, `bibtex` 4.2) | building the PDF |
| Python | 3.14.7 + matplotlib 3.11.2 + PyYAML | simulations, tables, figures |
| ProVerif | 2.05, Windows binary (`proverifbin2.05.tar.gz`) | symbolic model |
| Lean | 4.36.0 (commit `611c117`, Release) | arithmetic development |

There is **no live measurement** and no network access requirement at
reproduction time.

## 1. The paper

```powershell
cd repo/paper
$env:PATH = 'G:\academic_tools\miktex\miktex\bin\x64;' + $env:PATH
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
```

`latexmk` is present on this machine but fails because there is no Perl
installed; the four-command chain above is the verified route and is what
produced the shipped `main.pdf` (19 pages, no overfull boxes, no undefined
references). Do not switch to `latexmk` without installing Perl.

## 2. The simulations the paper reports (Table V; Figs. 1 and 3)

```powershell
cd repo/data
python sim_v2.py        # ~11 s, writes refresh_v2.csv, downgrade_v2.csv, sim_v2_summary.json
```

- Seed `20261213`. Two consecutive runs produce **byte-identical** files.
- Scenario A: 1000 one-hour runs per loss level `p ∈ {0, 5, 10, 20, 30}%`,
  run twice — once with the source's three-message exchange `(1-p)^3` and once
  with the earlier two-message convention `(1-p)^2` — for 279,429 cycle rows.
- Scenario B: 400 runs of 24 h per configuration over 11 configurations
  (persistent and transient never-negotiated, three crash rates, permanent and
  transient blocked port, mixed), 4,400 run rows.
- `sim_v2_summary.json` carries every aggregate the paper quotes, with 95%
  intervals, raw erasure counts and Wilson intervals. The table and figure
  generators read this file, not the CSVs, so a full re-run of the 280k-row
  CSVs is only needed if you change a parameter.
- The ten modelling assumptions are stated in the `sim_v2.py` docstring. The
  paper restates the four that matter (three messages, a data plane with its
  own clock, crashes anywhere in a cycle, retry as the source does it) plus
  two phase assumptions.

Invariants asserted by the script and checked in review: `transport_key_age_gt_180_s == 0`
in all 4,400 runs; baseline outage and composition-over-age both zero; the
silent window never exceeds 60 s (responder) or 50 s (initiator); the OSK age
at every erasure is exactly 180 s; and the persistent never-negotiated
classic time equals the realised fleet fraction times 24 h exactly.

## 3. The earlier simulation family (kept for the two-message comparison)

```powershell
cd repo/data
python sim_refresh.py            # -> refresh_sim.csv      (scenario A, (1-p)^2)
python sim_downgrade.py          # -> downgrade_sim.csv    (scenario B, v1 semantics)
python sim_sensitivity.py        # -> sensitivity_sim.csv  (backoff sensitivity)
```

These files are retained unchanged from the submitted version. The paper no
longer quotes the sensitivity numbers: that experiment was built on a
misreading of the retransmission cap (it assumed a 5 s ceiling where the
source's realised range is [5, 10) s), so its conclusion is superseded rather
than repeated.

## 4. Tables and figures

```powershell
cd repo/paper
python tables/make_tables.py     # -> tables/tab_sim.tex (Table V), tables/tab_proverif.tex (Table VI)
python figures/make_figures.py   # -> figures/*.pdf (+ preview/*.png)
```

Both scripts read only `data/sim_v2_summary.json` and
`proverif/out/results.json`. Rebuilding the PDF afterwards picks up the
regenerated floats. Tables I–IV and VII are hand-written LaTeX in `main.tex`;
they contain no computed numbers except the line numbers and the source
constants they cite.

## 5. The symbolic model (Table VI, upper block)

```powershell
cd repo/proverif
python gen_model.py --outdir .          # writes the base model + 4 mutants
python run_proverif.py                  # runs all five, writes out/*.txt + out/results.json
```

`run_proverif.py` exits non-zero unless exactly the expected pattern holds:
the base model satisfies all four queries and each mutant falsifies exactly
its own. What the matrix establishes is stated in the paper: the four queries
are falsifiable and mutually discriminating **with respect to the
abstraction**. Q2 holds vacuously (no rule can emit `UseAfterErase`), which
Table VI marks with †. The matrix is not a refinement proof and does not
identify a guard in the Rust source.

To run a single model by hand:

```powershell
..\..\tools\proverif\proverif2.05\proverif.exe rosenpass_refresh.pv
```

## 6. The Lean development (Table VI, lower block)

```powershell
cd repo/lean
$env:PATH = 'G:\academic_tools\elan-home\bin;' + $env:PATH
lean Combiner.lean
```

A clean build prints exactly the four `#print axioms` lines and nothing else;
`build.txt` is the recorded output. No mathlib, no `lake exe cache get`, no
`sorry`. See `lean/README.md` for the toolchain pin and for why VCVio was not
used.

What it proves, stated in the same terms the paper uses: a coupling lemma and a
telescoping lemma over **counts** (`adv` is the number of winning points, not a
normalised advantage), plus two-hop instantiations that take the per-hop
inequalities as **hypotheses**. The coupling lemma is not instantiated by the
combiner theorems, and no PRF term appears. It is arithmetic support for a
paper argument, not a formalised reduction.

## 7. Source-level claims (Tables II–IV)

Every `file:line` reference in the paper points into Rosenpass v0.2.3, tag
`v0.2.3`, commit `512fe426be9281366d92a910d391fe8ddd72bd10` (2026-08-03).
A copy of that tree is kept next to this repository (not committed, to keep
the paper repository small); paths in the paper are relative to
`rosenpass/src/`. To re-check any row of Table IV:

```powershell
cd research/rosenpass-src
git log -1 --format='%H %ci'        # must print 512fe426... 2026-08-03
```

The two non-Rosenpass sources used for the WireGuard side are
`refs.bib:wireguardprotocol` and `refs.bib:linuxwireguardnetlink`
(`drivers/net/wireguard/netlink.c`: `set_peer()` only copies
`WGPEER_A_PRESHARED_KEY` into `peer->handshake.preshared_key`; the current
keypairs are expired only when the device private key changes).

## 8. What is *not* reproducible here

- **No testbed.** The 120 s / 130 s / 180 s constants are read from source, and
  the claim that a PSK write leaves installed keypairs intact is read from the
  WireGuard protocol description and the kernel handler above — it is not
  measured. That is the single load-bearing assumption of the paper, and
  Table VII lists the four experiments (E1–E4) that would settle it, each with
  the observation that would falsify the model.
- **The combiner is not proved IND-CCA.** The additive bound and the
  per-component bound are paper arguments under an extraction/dual-PRF
  assumption on HMAC-BLAKE2b; the two per-component reductions are described
  but not written out. Section IV says so explicitly.
- **No end-to-end formalisation.** There is no machine-checked bridge between
  the ProVerif abstraction and the Lean arithmetic.
- **The VCVio route** was attempted and abandoned for the reason recorded in
  `lean/README.md`; no VCVio artefact is claimed.
