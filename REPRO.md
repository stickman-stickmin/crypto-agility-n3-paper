# Reproducing everything in the paper

Paper: *Fail-Closed but Unobserved: Key-Refresh Agility and Lifecycle
Observability in Hybrid WireGuard–Rosenpass VPNs* (v4, revision after the third
review round; 25 pages, recorded in §9).

Every number in the paper is produced by one of the commands below from the
artefacts committed in this repository. Nothing is transcribed by hand:
`paper/tables/make_tables.py` reads the simulation summary and the ProVerif
results and emits the LaTeX floats, and `paper/figures/make_figures.py` reads
the same artefacts and emits the vector figures.

Three simulation generations are kept on purpose. `data/sim_v3.py` is the model
the paper reports: two peers, a per-stage retransmission state machine, two
channel models and two crash regimes, with a coarser `epoch` arm inside the same
script so that the modelling error is measurable (Table VI). `data/sim_v2.py`
is the previous single-peer model; it is kept because its `epoch` semantics are
the comparison arm and because the reviewer's objections are checkable against
it. `data/sim_refresh.py`, `data/sim_downgrade.py` and `data/sim_sensitivity.py`
are the original two-message family; no table or figure reads their output.
`data/sim_v3.py --only a --ext --out-dir data/sensitivity_v3` extends the loss
grid to p = 40% and 50% (Table VII, last two rows).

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
produced the shipped `main.pdf` (25 pages, no overfull hbox, no undefined
references, no overfull `\vbox`). Do not switch to `latexmk` without installing
Perl.

## 2. The simulations the paper reports (Tables VI-VIII; Figs. 1 and 3)

```bash
cd repo/data
python sim_v3.py                                       # ~35 s
python sim_v3.py --only a --ext --out-dir sensitivity_v3   # ~4 s, extended grid
```

- Seed `20261213`. Two consecutive runs produce **byte-identical** files.
- Scenario A: 1000 one-hour runs per cell, one row per refresh cycle, three arms
  (`stage`, `burst`, `epoch`) at `p ∈ {0, 5, 10, 20, 30}%`, plus a 40%/50%
  extension in `sensitivity_v3/`.
- Scenario B: 400 runs of 24 h per configuration over 14 configurations
  (persistent and transient never-negotiated; three crash rates applied to one
  peer and to both; permanent and transient blocked port; mixed), 5,600 run rows.
- `sim_v3_summary.json` carries every aggregate the paper quotes, with 95%
  intervals, raw erasure counts and Wilson intervals. The table and figure
  generators read this file and the CSVs.
- The twelve modelling assumptions are stated in the `sim_v3.py` docstring. The
  paper restates the ones that change a result: two peers with independent
  timers and PSK fields, per-stage retransmission with a stage-local backoff
  index, roles derived from the 10 s retirement asymmetry, one handshake in
  flight, and the two channel models.

Invariants asserted by the script and checked in review: `transport_key_age_gt_180_s == 0`
in all configurations; baseline outage and disagreement both zero; the silent
window never exceeds 60 s; a cycle in the `stage` arm always uses at least three
one-way transmissions; and the persistent never-negotiated classic time equals
the realised fleet fraction times 24 h exactly.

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
python tables/make_tables.py     # -> tables/tab_sim.tex (Table VIII), tables/tab_proverif.tex (Table IV)
python tables/make_numbers.py    # -> generated/numbers.tex, tab_sens.tex (VII), tab_delta.tex (VI)
python figures/make_figures.py   # -> figures/*.pdf (+ preview/*.png)
```

The three generators read only the CSVs, `data/sim_v3_summary.json` and
`proverif/out/results.json`. Rebuilding the PDF afterwards picks up the
regenerated floats. Tables I--III, V and IX are hand-written LaTeX in `main.tex`;
they contain no computed numbers except the line numbers and the source
constants they cite.

## 5. The symbolic model (Table VII, upper block)

```bash
cd repo/proverif
python gen_model.py --outdir .          # writes the base model + 5 mutants
python run_proverif.py                  # runs all six, writes out/*.txt + out/results.json
```

ProVerif 2.05 is required and is **not** vendored. The Windows binary from
`proverifbin2.05.tar.gz` works when unpacked at
`<workspace>/tools/proverif/proverif2.05/proverif.exe`, which is the first
entry of `_CANDIDATES` in `run_proverif.py`; the Linux binary (`proverif`) works
the same way once its path is added there. Verified in this revision: the base
model returns Q0-Q4 all true and each of the five mutants falsifies exactly its
own query (exit 0).

The v3 model carries a **keypair object** (`type kp`, `fun mk_kp(psk)`), so Q2
could be restated from the unstatable "no forwarding after an erasure" to "no
packet on a keypair past its deadline". Q2 is still structurally true -- the
deadline is enforced by the absence of a rule in `StageDEAD`, which the float
marks with a dagger -- and Q4 (packet provenance) is its non-structurally-true
companion; `mut_kp_keep` and `mut_kp_ghost` are the mutants for the two.

To run a single model by hand:

```bash
../tools/proverif/proverif2.05/proverif.exe rosenpass_refresh.pv
```

No testbed is needed for this section.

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


## 9. Page budget

The compiled paper is **25 pages**. It grew from 22 because the review revision
adds a modelling-validity subsection with its own float (Table VI), a fifth
silent segment in the 24 h budget (Fig. 3), a symbolic-vs-computational
subsection (§IV-C) and a subsection on the upstream analysis (§V-F), while the
related-work comparison table was replaced by prose; the experiment revision
adds §VII-G, which reports the three runs and carries Table IX. `README.md` and
`paper.spec.yaml` state the same number; the page count is recorded here rather
than treated as a correction item.

## 10. The evidence manifest, and how to verify it

`manifest.json` was rebuilt for this revision. The previous one could not be
verified on any platform: of its 45 entries, 37 hashed the committed LF blob, 5
hashed a CRLF rendering, 1 matched neither, 1 listed the manifest itself, and 1
named `evidence.zip`, which is not in the tree. A Linux checkout failed 5-6
entries and a Windows checkout with `core.autocrlf=true` failed 37.

The rebuild removes the ambiguity instead of documenting it:

- **Object hashed.** Each file's content with **CRLF normalised to LF**. The
  digest is therefore a property of the file, not of the checkout's
  line-ending configuration, and the same manifest verifies on Linux and on
  Windows. This was tested by converting two files to CRLF in place and
  re-running the verifier: still all entries pass.
- **Keys** are forward-slash repo-relative paths; each entry also records the
  normalised byte length, so a truncated copy fails on size rather than hash.
- **Not listed:** `manifest.json` itself (a manifest cannot contain its own
  digest), `evidence.zip` (not part of the repository), and `.git/`.
- `.gitignore` was re-encoded to UTF-8 (one comment line was GBK, which made
  the file invalid UTF-8), and `manifest.json` is no longer ignored, since an
  ignored manifest cannot be verified from a fresh clone.

Rebuild and verify:

```bash
python tools/build_manifest.py     # rewrite manifest.json (run this last)
python tools/verify_manifest.py    # every entry; exit 0 = all match
```

`verify_manifest.py` reports every failure rather than the first, and also
notes tracked files that are missing from the manifest.

## 11. Experiments: two run, two open

E1 and E2 have been run on a single Linux host (Ubuntu 24.04.5, kernel
6.8.0-155, two network namespaces, software WireGuard, Rosenpass 0.2.3 from the
release tarball):

| | script | result | log |
|---|---|---|---|
| E1 | `experiments/e1_psk_swap.sh` | traffic stopped 178.7 s after a PSK write, at the keypair deadline | `experiments/results/e1_20261213T121548.log` |
| E2 | `experiments/e2_kill_one.sh` | survivor erased at 170.2 s, tunnel down 120.3 s later, 0 bytes logged | `experiments/results/e2_20261213T124309.log` |

`paper/tables/make_numbers.py` parses those two logs into the number macros, so
the intervals in the prose and in Table IX are not transcribed by hand. E3 and
E4 remain open. E3 needs only a DROP rule on the RP UDP port inside one
namespace, so it is runnable on the same host; E4 needs a write that lands
inside an in-flight handshake, which is a timing injection rather than a
topology problem. `TESTING.md` records the protocol, the acceptance criteria, and
the four script bugs that the first run exposed.

`TESTING.md` is the hand-off document for that work: exact commands, the
acceptance criteria (which Delta implies which verdict), the Rosenpass build
recipe for E2, the files to return, and the list of things an automated agent
must *not* do (re-run until the expected verdict appears, restate model output
as measurement, edit the paper's numbers).
