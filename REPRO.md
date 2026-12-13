# Reproducing everything in the paper

Paper: *Fail-Closed or Silent? Rethinking Crypto-Agility in Hybrid
WireGuard–Rosenpass VPNs*.

Every number in the paper is produced by one of the commands below from the
artefacts committed in this repository. Nothing is transcribed by hand:
`paper/tables/make_tables.py` reads the CSVs and emits the LaTeX floats, and
`paper/figures/make_figures.py` reads the same CSVs and emits the vector
figures.

## 0. Environment

| Component | Version used | Needed for |
| --- | --- | --- |
| MiKTeX | 25.12 (`pdflatex` 4.23, `bibtex` 4.2) | building the PDF |
| Python | 3.14.7 + matplotlib 3.11.2 + PyYAML | simulations, tables, figures |
| ProVerif | 2.05, Windows binary (`proverifbin2.05.tar.gz`) | symbolic model |
| Lean | 4.36.0 (commit `611c117`, Release) | combiner development |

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
produced the shipped `main.pdf` (15 pages). Do not switch to `latexmk`
without installing Perl.

## 2. The symbolic model (Table III, upper block)

```powershell
cd repo/proverif
python gen_model.py --outdir .          # writes the base model + 4 mutants
python run_proverif.py                  # runs all five, writes out/*.txt + out/results.json
```

`run_proverif.py` exits non-zero unless exactly the expected pattern holds:
the faithful model satisfies all four queries, and each mutant falsifies
exactly its own query. `out/results.md` is the human-readable matrix.

To run a single model by hand:

```powershell
..\..\tools\proverif\proverif2.05\proverif.exe rosenpass_refresh.pv
```

Recommended ProVerif 2.05 transcript is `out/base.txt`; the four mutants are
in `mutants/` and differ from the base by one visible fragment each (use
`git diff --no-index` or any diff tool to check).

## 3. The simulations (Tables II, IV; Figs. 1, 2)

```powershell
cd repo/data
python sim_refresh.py            # -> refresh_sim.csv      (scenario A)
python sim_downgrade.py          # -> downgrade_sim.csv    (scenario B)
python sim_sensitivity.py        # -> sensitivity_sim.csv  (backoff sensitivity)
```

All three use seed `20261213`. Run counts: 1000 runs × 5 loss levels
(scenario A), 400 runs × 8 configurations (scenario B). The scripts depend
only on the Python standard library, so the numbers do not depend on a
particular numerical stack.

## 4. Tables and figures

```powershell
cd repo/paper
python tables/make_tables.py     # -> tables/tab_sim.tex, tables/tab_proverif.tex
python figures/make_figures.py   # -> figures/*.pdf (+ preview/*.png)
```

Both scripts read only the CSVs/JSON above. Rebuilding the PDF afterwards
picks up the regenerated floats.

## 5. The Lean development (Table III, lower block)

```powershell
cd repo/lean
$env:PATH = 'G:\academic_tools\elan-home\bin;' + $env:PATH
lean Combiner.lean
```

A clean build prints exactly the four `#print axioms` lines and nothing
else; `build.txt` is the recorded output. No mathlib, no `lake exe cache
get`, no `sorry`. See `lean/README.md` for the toolchain pin and for why
VCVio was not used.

## 6. Source-level claims

Every `file:line` reference in the paper points into Rosenpass v0.2.3,
tag `v0.2.3`, commit `512fe426be9281366d92a910d391fe8ddd72bd10`
(2026-08-03). A copy of that tree is kept next to this repository (not committed, to keep
the paper repository small); paths in the paper are relative to
`rosenpass/src/`. To re-check any row of Table I:

```powershell
cd repo/research/rosenpass-src
git log -1 --format='%H %ci'        # must print 512fe426... 2026-08-03
```

## 7. What is *not* reproducible here

- The 180 s / 120 s / 130 s constants are read from source, not measured on
  a live tunnel. No PCAP, no testbed trace and no timing measurement exists
  in this repository, and the paper says so in the Evidence Boundary
  paragraph and again in Limitations.
- The reduction steps (the three loss inequalities) are paper arguments; the
  Lean development checks the combinatorics that assembles them, not the
  steps themselves.
- The VCVio route was attempted and abandoned for the reason recorded in
  `lean/README.md`; no VCVio artefact is claimed.
