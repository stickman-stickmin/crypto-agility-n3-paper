# Reproducing everything in the paper

Paper: *Fail-Closed but Unobserved: Key-Refresh Agility and Lifecycle
Observability in Hybrid WireGuard–Rosenpass VPNs* (v6, revision after the third
review round; 28 pages, recorded in §9).

Every number in the paper is produced by one of the commands below from the
artefacts committed in this repository. Nothing is transcribed by hand:
`paper/tables/make_tables.py` reads the simulation summary and the ProVerif
results and emits the LaTeX floats, and `paper/figures/make_figures.py` reads
the same artefacts and emits the vector figures.

Three simulation generations are kept on purpose. `data/sim_v3.py` is the model
the paper reports: two peers, the source's two-phase message machine (**only
`InitHello` and `InitConf` are stored and retransmitted**; a lost `RespHello` is
recovered by the next `InitHello`, and the initiation's backoff index keeps
counting), two channel models and two crash regimes, with three coarser
retransmission readings (`perstage`, `epoch`) and a burst-length scan inside the
same script so that the modelling error is measurable (Tables VI and VIII).
`data/test_semantics.py` drives that machine through a scripted channel and
asserts the transmission sequence at each loss position. `data/sim_v2.py`
is the previous single-peer model; it is kept because its `epoch` semantics are
the comparison arm and because the reviewer's objections are checkable against
it. `data/sim_refresh.py`, `data/sim_downgrade.py` and `data/sim_sensitivity.py`
are the original two-message family; no table or figure reads their output.
`data/sim_v3.py --only a --ext --out-dir data/sensitivity_v3` extends the loss
grid to p = 40% and 50% (the sensitivity table, last two rows).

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

## 2. The simulations the paper reports (the simulation, sensitivity and
burst tables; Figs. 1 and 3)

```bash
cd repo/data
python sim_v3.py                                    # ~40 s, sim + sensitivity
python sim_v3.py --ext --out-dir sensitivity_v3      # ~30 s, the 40%/50% rows
python sim_v3.py --burst-scan                        # ~15 s, burst table
python test_semantics.py                             # asserts; exit 0 = ok
```

- Seed `20261213`. Two consecutive runs produce **byte-identical** files.
- Scenario A: 1000 one-hour runs per cell, one row per refresh cycle, four arms
  (`src`, `burst`, `perstage`, `epoch`) at `p ∈ {0, 5, 10, 20, 30}%`, plus a
  40%/50% extension in `sensitivity_v3/`. The burst scan uses the `src` machine
  at `β ∈ {1, 2, 5, 10, 20, 40, 80}` s and `p ∈ {10, 20, 30}%`.
- Scenario B: 400 runs of 24 h per configuration over 14 configurations
  (persistent and transient never-negotiated; three crash rates applied to one
  peer and to both; permanent and transient blocked port; mixed), 5,600 run rows.
- `sim_v3_summary.json` carries every aggregate the paper quotes: raw erasure
  counts, Wilson intervals over cycles, and **cluster bootstraps over runs**
  (the run is the independent unit; cycles inside one hour share a channel).
  The table and figure generators read this file and the CSVs, so the interval
  the paper prints is the cluster one and a zero count is printed as a
  non-observation with an upper bound. The JSON also records `elapsed_s`, so it
  is not byte-identical across runs even though the CSVs are.
- The twelve modelling assumptions are stated in the `sim_v3.py` docstring. The
  paper restates the ones that change a result: two peers with independent
  timers and PSK fields, two phases and two timers (Section III-D), roles
  derived from the 10 s retirement asymmetry, one handshake in flight, a
  `wg set` that is atomic and ordered (which E4 contradicts), and the two
  channel models.

Invariants asserted by the script and checked in review: `transport_key_age_gt_180_s == 0`
in all configurations; baseline outage and disagreement both zero; the silent
window never exceeds 60 s; a cycle in the `src` arm always uses at least three
one-way transmissions; and the persistent never-negotiated classic time equals
the realised fleet fraction times 24 h exactly.

`test_semantics.py` is the machine check that review 3 asked for. It drives
**the same code path** as the simulation with a scripted delivery pattern and
asserts five invariants: no two `RespHello` in a row, every `RespHello` at the
timestamp of the `InitHello` that caused it, no `InitHello` after the first
`InitConf`, the first `InitConf` retransmission in `[0.25, 0.5)` s even after a
first phase that consumed most of the window, and an index that keeps advancing
when a reply is lost. Seven scripts cover the loss positions. The negative
control runs the same seven against `semantics="perstage"` and requires that at
least one invariant break; it breaks two on three of the scripts. The oracle is
the two `store_msg_for_retransmission` call sites (`protocol.rs` L740,
L811-812), not a run of the Rust.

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
python tables/make_tables.py     # -> tab_sim.tex (simulation), tab_proverif.tex (matrix)
python tables/make_numbers.py    # -> generated/numbers.tex, tab_sens.tex, tab_burst.tex
python figures/make_figures.py   # -> figures/*.pdf (+ preview/*.png)
```

The three generators read only the CSVs, `data/sim_v3_summary.json` and
`proverif/out/results.json`. Rebuilding the PDF afterwards picks up the
regenerated floats. The remaining tables are hand-written LaTeX in `main.tex`
and in the two appendices; they contain no computed numbers except the line
numbers and the source constants they cite.

## 5. The symbolic model (the matrix, upper block)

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

## 6. The Lean development (the lower block of the matrix table)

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
`rosenpass/src/`. To re-check any row of the source table:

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

- **No testbed, but four single-host experiments.** The 120 s / 130 s / 180 s
  constants are read from source. The claim that a PSK write leaves installed
  keypairs intact was read from the WireGuard protocol description and the
  kernel handler above and is now **measured**: E1 stopped traffic 178.7 s
  after the write, at the keypair's deadline (§11). What a namespace on one
  kernel cannot produce is a channel: loss and burst behaviour are model
  parameters, and E4's in-flight window had to be manufactured with `netem`.
- **The combiner is not proved IND-CCA.** The additive bound and the
  per-component bound are paper arguments under an extraction/dual-PRF
  assumption on HMAC-BLAKE2b; the two per-component reductions are described
  but not written out. Section IV-A and Appendix A say so explicitly.
- **No end-to-end formalisation.** There is no machine-checked bridge between
  the ProVerif abstraction and the Lean arithmetic.
- **The VCVio route** was attempted and abandoned for the reason recorded in
  `lean/README.md`; no VCVio artefact is claimed.


## 9. Page budget

The compiled paper is **28 pages**. It grew from 27 in v6, and the growth is
entirely appendix: the combiner and the symbolic analysis were reduced to one
main-text section (Section IV) that states what each establishes and what it
does not, with the key schedule, the reduction, the Lean statements, the
ProVerif matrix and the counterexample traces moved to Appendix A and
Appendix B. The main line is now the lifecycle, the source analysis, the
simulation with its experiments, and the operational contract, as the third
review asked. `README.md` and `paper.spec.yaml` state the same number; the page
count is recorded here rather than treated as a correction item.

Repository size: `data/refresh_v3.csv` is 66 MB (580,000 cycle rows: four
readings x five loss levels x 1,000 runs), above GitHub's 50 MB advisory and
under its 100 MB limit. It is the per-cycle evidence behind the simulation
table; a reader
who wants only the aggregates can use `sim_v3_summary.json` (110 kB) and never
open the CSV.

Reproduction warnings: no overfull hbox and no undefined reference, but 77
`Underfull \hbox` warnings remain. They come from long monospaced identifiers
(`WGPEER_A_PRESHARED_KEY`, `store_msg_for_retransmission`) that TeX cannot
hyphenate; raising `\emergencystretch` to 3em trades them against overfull
lines, and the paper prefers the loose line to the overflow. The `OT1/ptm/m/scit`
font-shape warning is IEEEtran's small-caps italic falling back for `\textsc`
inside a title; it changes no glyph in the body.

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

## 11. Experiments: four run, one open

E1–E4 have been run on a single Linux host (Ubuntu 24.04.5, kernel 6.8.0-155,
two network namespaces, software WireGuard, Rosenpass 0.2.3 from the release
tarball):

| | script | result | log |
|---|---|---|---|
| E1 | `experiments/e1_psk_swap.sh` | traffic stopped 178.7 s after a PSK write, at the keypair deadline | `experiments/results/e1_20261213T121548.log` |
| E2 | `experiments/e2_kill_one.sh` | survivor erased at 170.2 s, tunnel down 120.3 s later, 0 bytes logged | `experiments/results/e2_20261213T124309.log` |
| E3 | `experiments/e3_block_port.sh` | erasure at 170.9 s, outage 119.7 s later, 180.8 s after the last handshake, recovery in 5.1 s | `experiments/results/e3_20261213T132206.log` |
| E4 | `experiments/e4_psk_race.sh` | in-flight write cost 6.50 s against a 1.41 s baseline | `experiments/results/e4_20261213T134244.log` |

`paper/tables/make_numbers.py` parses those logs into the number macros, so the
intervals in the prose and in the experiments table are not
transcribed by hand.

| E5 | `experiments/e5_wgset_order.sh` | 161/400 back-to-back trials left the first-issued PSK installed; 400/400 with a 50 ms delay on the first child | `experiments/results/e5/e5_run2_*.log`, `e5_run3_*.log` |

E5 answers the question path (ii) of Section III-C leaves open: whether two
`wg set ... preshared-key` calls issued back to back can land out of order. It
needs one host, root, and neither Rosenpass nor a peer, so it runs anywhere the
kernel has WireGuard. **It has been run**: two clean runs of 200 trials each
plus the pooled count above, on the lab VM (Ubuntu 24.04, kernel 6.8.0-155,
`wg-tools` 1.0.20210914). The delayed variant is the control that fixes the
direction---a write that is *applied* later wins regardless of when it was
*requested*---and the plain variant is the code-relevant number, because the
two writes are launched back to back with nothing to order them.

The first two attempts to run it failed on bugs in the script, both now fixed
and both worth knowing: `ip -n <ns> wg set` is not a command (`ip` has no `wg`
object; it has to be `ip netns exec`), and a peer whose public key equals the
device's own is silently dropped by `wg` with exit status 0, which makes every
read-back look like a lost write. Logs are only committed from runs after both
fixes.

What E4 does **not** establish is also recorded: one trial per offset, one
direction, one side's `latest-handshakes`, no AEAD accounting---so the paper no
longer claims "no half-open state".
`TESTING.md` records the protocol, the acceptance criteria, and the script bugs
that the first runs exposed.

`TESTING.md` is the hand-off document for that work: exact commands, the
acceptance criteria (which Delta implies which verdict), the Rosenpass build
recipe for E2, the files to return, and the list of things an automated agent
must *not* do (re-run until the expected verdict appears, restate model output
as measurement, edit the paper's numbers).
