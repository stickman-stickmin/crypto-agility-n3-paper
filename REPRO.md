# Reproducing everything in the paper (v9)

This file is the operational map for the v9 revision (IEEE TDSC two-column). It
assumes a checkout of this repository at the revision commit. Paths are relative
to the repository root unless stated. The simulation and the number generators
use only the Python standard library (the figure generator also needs
`matplotlib` and `numpy`); the VM experiments need a Linux host or the lab VM
described in `TESTING.md` and the local VM wrapper.

## 0. Environment

| component | version used |
| --- | --- |
| host | Windows 11, MiKTeX 25.12 (pdfTeX 4.23), Python 3.14.7 |
| figures | matplotlib 3.11.2, numpy 2.5.5 |
| LaTeX | `pdflatex` + `bibtex` (IEEEtran); `latexmk` is present but unusable here (no Perl) |
| Lean | 4.36.0 (`G:\academic_tools\elan-home\bin\lean.exe` on the authoring host) |
| ProVerif | 2.05 (binary not vendored; transcripts and `results.json` are committed) |
| experiments | Ubuntu 24.04.5 VM, kernel 6.8.0-155, `wireguard-tools` 1.0.20210914, Rosenpass 0.2.3 |
| pinned source | Rosenpass `512fe426be9281366d92a910d391fe8ddd72bd10` (v0.2.3); Linux 6.8 WireGuard tree |

## 1. Simulation (`data/sim_v4.py`, `data/rp_model.py`)

```powershell
cd data
python test_semantics.py            # scripted trajectory tests; exit 0, "57 checks, 0 failed"
python sim_v4.py --smoke            # 7-8 s sanity run into data/sim_v4_smoke/
python sim_v4.py                    # full run into data/ (about 9 min: A ~90 s, latency ~17 s, B ~247 s, sensitivity ~180 s)
python sim_v4.py --only a           # Scenario A + latency only
python sim_v4.py --only b           # Scenario B only
python sim_v4.py --only sens        # sensitivity only
```

Outputs (committed):

| file | content |
| --- | --- |
| `data/scenario_a_runs.csv` | one row per run: arm/channel/β/p/phase/latency, cycles, erased cycles, any-erasure, window sums, attempts by message type, PSK writes, mismatch, down, κ, WG failures, decision points |
| `data/scenario_a_cycles.csv` | per-cycle rows for the cells used by Fig. 1(b) and the window checks: src independent p=0,5,10,20,30,40,50 (1,000 runs each) and src burst β=10,80 at p=30 (500 runs each). Full per-cycle output for every cell is available with `python sim_v4.py --all-cycles` (about 800k rows) and is not committed |
| `data/scenario_b_runs.csv` | 14 configurations × 400 runs of 24 h |
| `data/sensitivity_v4_runs.csv` | downtime-shape (σ) and write-fault/reorder sensitivity runs |
| `data/sensitivity_v4_latency.csv` | latency sensitivity (`L` ∈ {0, 0.25, 0.5, 1.0} s, independent and burst) |
| `data/sim_v4_summary.json` | cells/configs/sensitivity aggregates, meta and the assertion report |

Checks (`sim_v4.py` prints them; all must hold):

- `transport_key_age_gt_180_s == 0` for every run;
- papled `frozen_s == one_stopped_s` and paired crashes counted once; independent
  `frozen_s <= one_stopped_s`;
- `stuck_mismatch <= mismatch`; the five 24 h segments sum to 86,400 s;
- latency window ≤ 60 s + tolerance (the W>60 rows at p=50 are explained in the
  paper: the nominal cap is 60 s; a slow InitConf can extend a cycle);
- no non-finite values.

Reproducibility: seeds are fixed (`20261213`); two full runs produce
byte-identical CSV files. The summary JSON contains `elapsed_s` and is therefore
not byte-identical between runs; all other fields are. `data/stats.py` and the
generators use deterministic bootstrap seeds, so numbers/tables/figures are
identical between runs. SHA-256 of the committed data (two independent full
passes; only `elapsed_s` differed in the JSON):

```text
04000c90cb3122c052fa6e0073fda9171686ad5895a0ce2c5ffda95c947bab5e  scenario_a_runs.csv
7590afe9b73c05f22d63000474a3abf15cd3250e97e8d8b40027e7aaa54250a5  scenario_a_cycles.csv
84bdd890b013957fc70dfcb9de1d0cc0dc56a80fada5784e508aa1d5b6b6da7e  scenario_b_runs.csv
89d28d9854bc4d1d6d912fcdab38770a4605a56f7227635010f63851e8d5d37b  sensitivity_v4_runs.csv
21cc139034741c558f933d018b1920f61ce47f67ecf8331645ea9bf777e0e932  sensitivity_v4_latency.csv
aa767b3243ab3e909aa717894accb6e41b6ac480070c7fe3bcbb34c3eeee463d  sim_v4_summary.json
```

## 2. Statistics, tables, number macros, figures

```powershell
python data/stats.py --self-test          # 9/9 checks
python paper/tables/audit_v5.py           # independent cross-check (730 checks; 0 failures, 14 known estimator/metadata diffs)
python paper/tables/make_numbers.py       # -> paper/generated/numbers.tex
python paper/tables/make_tables.py        # -> paper/tables/tab_*.tex (data-driven floats)
python paper/figures/make_figures.py      # -> paper/figures/refresh_timeline.pdf, downgrade_paths.pdf
```

The generators read the CSVs/JSON above and `experiments/results/summary.json`
only; no number in the prose or a caption is hand-typed. `paper/tables/tab_sources.tex`
is a hand-maintained source-evidence table (a static map, not data). Generated files: `numbers.tex`, `tab_sens.tex`, `tab_burst.tex`, `tab_sim.tex`,
`tab_sensitivity.tex`, `tab_experiments.tex`, and the two figure PDFs
(`refresh_timeline.pdf` is in the 16-page paper; `downgrade_paths.pdf` is a
24 h-budget view kept as an artifact and not included in the paper).
`tab_sources.tex` is a static supplementary table; `tab_delta.tex` is no longer
generated (the three-way comparison is prose + macros). `supplement/main.tex`
collects Tables S1--S4 (`tab_sources`, `tab_sens`, `tab_burst`,
`tab_sensitivity`) and builds with one `pdflatex` pass.

## 3. The paper

```powershell
cd paper
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
```

Expected: 16 pages (hard limit 20), no unresolved references, no overfull
boxes. Build the supplement from `supplement/` with `pdflatex main.tex`. The title page is an anonymous submission block; replace it with
the author block for camera-ready.

## 4. ProVerif query-sensitivity check (Appendix A)

```powershell
cd proverif
python gen_model.py          # regenerates base + five mutants from one source
python run_proverif.py       # requires a ProVerif 2.05 binary on PATH
```

`out/results.json`, `out/results.md` and `out/*.txt` are committed. The matrix is
identical to the previous round; the model is a sensitivity check, not a
refinement of the Rust code. If no ProVerif binary is available, inspect the
committed transcripts.

## 5. Lean development (Appendix A)

```powershell
cd lean
& 'G:\academic_tools\elan-home\bin\lean.exe' Combiner.lean
```

Expected: exit 0, four `#print axioms` lines listing only `propext` and
`Quot.sound`. The file has no imports and no `sorry`; `build.txt` records the
output. It checks finite counting arithmetic, not a cryptographic bound.

## 6. Experiments E1–E7 (VM)

The VM and the wrapper are described in `TESTING.md` and the local VM wrapper.
From Git Bash on the host, with the sandbox off:

```bash
bash /e/vmware/vm.sh doctor
bash /e/vmware/vm.sh run /d/program/paper-v2.1/repo/experiments/e5_wgset_order.sh /tmp/e5-out
bash /e/vmware/vm.sh run /d/program/paper-v2.1/repo/experiments/e4_psk_race.sh     /tmp/e4-out
bash /e/vmware/vm.sh run /d/program/paper-v2.1/repo/experiments/e1_psk_swap.sh     /tmp/e1-out
bash /e/vmware/vm.sh run /d/program/paper-v2.1/repo/experiments/e2_kill_one.sh     /tmp/e2-out
bash /e/vmware/vm.sh run /d/program/paper-v2.1/repo/experiments/e3_block_port.sh   /tmp/e3-out
bash /e/vmware/vm.sh run /d/program/paper-v2.1/repo/experiments/e6_both_stop.sh    /tmp/e6-out
bash /e/vmware/vm.sh run /d/program/paper-v2.1/repo/experiments/e3_negative_egress.sh /tmp/e3-neg-out
bash /e/vmware/vm.sh run /d/program/paper-v2.1/repo/experiments/jitter_diagnostic.sh /tmp/jitter-out

# E7 (real daemons behind a userspace logging UDP relay)
bash /e/vmware/vm.sh put experiments/e7_loss_relay.py /tmp/e7_loss_relay.py
bash /e/vmware/vm.sh ssh 'sudo -n python3 /tmp/e7_loss_relay.py --mode clean --cycles 2 --out /tmp/e7-clean0 --instance 2'
bash /e/vmware/vm.sh ssh 'for typ in InitHello RespHello InitConf EmptyData; do sudo -n python3 /tmp/e7_loss_relay.py --mode targeted --dropfirst $typ --out /tmp/e7-t-$typ --instance 1; done'
bash /e/vmware/vm.sh put experiments/e7_long_launch.sh /tmp/e7_long_launch.sh
bash /e/vmware/vm.sh ssh 'sudo -n bash /tmp/e7_long_launch.sh 4 long burst'   # default 4 x 4800 s; committed run stopped at ~36 min
# collect /tmp/e7-* into experiments/results/e7/{clean,targeted/<type>,long/inst0..3}
python experiments/analyze_e7.py

```

The last is a harness diagnostic for E4's scheduling stalls, not a protocol
experiment; it needs no root inside the VM.

Collect the logs and telemetry (tar them inside the VM and `vm.sh get`), put
them under `experiments/results/<eN>/`, then:

```powershell
python experiments/analyze_results.py     # parses logs/CSV -> experiments/results/summary.json
```

`summary.json` (E1–E6) and `experiments/results/e7/summary.json` (E7, parsed
by `python experiments/analyze_e7.py`) are the experiment inputs to the number
generator. Raw logs, per-poll/per-trial telemetry and E7 packet/PSK/event logs
are committed so that every interval and count can be recomputed. Timing runs must be exclusive on the VM (see `TESTING.md`); the
total wall time is about 55–65 minutes. E1, E2 and E3 were repeated; E4 is
2 directions × {baseline, pre, inflight, post} × 5 repeats (50 trials); E5 is
1,200 trials in three variants; E6 is a 480 s observation after killing both
daemons; E7 consists of a clean two-handshake run, four targeted drop-first
runs, and four parallel burst runs (36.3 min each in the committed run; launcher default 4800 s, p=30%, beta=80 s).

## 7. Evidence manifest

```powershell
python tools/build_manifest.py       # rewrite manifest.json (run last)
python tools/verify_manifest.py      # expected: 0 failed
```

The manifest hashes each listed file's content with CRLF normalised to LF, so a
Linux checkout and a Windows CRLF checkout produce the same digests. Rebuild it
after any file change. `manifest.json` does not list itself; `evidence.zip` is
not part of the tree.

## 8. What is not reproducible here

- No deployed/two-host measurement and no real loss process; E7 uses a userspace
  logging relay on one host, not a kernel traffic shaper or a real path.
- The VM's kernel and Rosenpass binary are pinned in `TESTING.md`; the
  experiments are single-host and susceptible to host scheduling (E4's probe
  window and E5's plain ordering are observed distributions, not constants).
- ProVerif and Lean binaries are not vendored; their committed outputs are the
  evidence. The upstream Rosenpass source is pinned by commit in the source
  table; the working copies under `tmp/` are not part of the repository.
- The old v1–v3 simulation family was superseded and removed; the 2026-12-13
  experiment logs are kept only under `experiments/results/legacy/` and are not
  used as evidence. Git history retains the old tree.
