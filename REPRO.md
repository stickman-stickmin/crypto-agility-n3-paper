# Reproducing everything in the paper (v10)

This file is the operational map for the v10 revision (IEEE TDSC two-column,
fixed 16-page limit; M5-2 addendum 2026-12-19). It assumes a checkout of this repository at the revision
commit. Paths are relative to the repository root unless stated. The simulation
and the number generators use only the Python standard library (the figure
generator also needs `matplotlib` and `numpy`); the VM experiments need a Linux
host or the lab VM described in `TESTING.md` and the wrapper guide.

## 0. Environment

| component | version used |
| --- | --- |
| host | Windows 11, MiKTeX 25.12 (pdfTeX 4.23), Python 3.14.7 |
| figures | matplotlib 3.11.2, numpy 2.5.5 |
| LaTeX | `pdflatex` + `bibtex` (IEEEtran); `latexmk` is present but unusable here (no Perl) |
| Lean | 4.36.0 (`G:/academic_tools/elan-home/bin/lean.exe` on the authoring host) |
| ProVerif | 2.05 (binary not vendored; transcripts and `results.json` are committed) |
| experiments | Ubuntu 24.04.5 VM, kernel 6.8.0-155, `wireguard-tools` 1.0.20210914, Rosenpass 0.2.3 |
| pinned source | Rosenpass `512fe426be9281366d92a910d391fe8ddd72bd10` (v0.2.3); Linux 6.8 WireGuard tree |
| E9 build | Rust 1.100.1 (cargo 1.100.1) with crates from rsproxy.cn; gcc 13, cmake, libsodium-dev; `BINDGEN_EXTRA_CLANG_ARGS="-I$(gcc -print-file-name=include)"`; patch `patches/rosenpass-v0.2.3-write-log.patch` |

## 1. Simulation (`data/sim_v4.py`, `data/rp_model.py`)

```bash
cd data
python test_semantics.py            # scripted trajectory tests; exit 0, "60 checks, 0 failed"
python run_single_initiator_control.py   # single-initiator arm: Source, burst p=30%, beta=80 s, stationary + p=0 (~3 min)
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
| `data/single_initiator_runs.csv` | the matched single-initiator control (cfg `single_initiator=True`): 500 runs of the Source arm at burst p=30%, β=80 s, stationary phase, plus 1,000 runs at p=0; one row per run |
| `data/single_initiator_cycles.csv` | per-cycle rows for the single-initiator burst cell (erased flag, window, retire/die offsets) |
| `data/single_initiator_summary.json` | aggregates and run-level cluster bootstrap for the single-initiator control |
| `data/scenario_b_runs.csv` | 14 configurations × 400 runs of 24 h |
| `data/sensitivity_v4_runs.csv` | downtime-shape (σ) and write-fault/reorder sensitivity runs |
| `data/sensitivity_v4_latency.csv` | latency sensitivity (`L` ∈ {0, 0.25, 0.5, 1.0} s, independent and burst) |
| `data/sim_v4_summary.json` | cells/configs/sensitivity aggregates, meta and the assertion report |

Checks (`sim_v4.py` prints them; all must hold):

- `transport_key_age_gt_180_s == 0` for every run;
- paired `frozen_s == one_stopped_s` and paired crashes counted once; independent
  `frozen_s <= one_stopped_s`;
- `stuck_mismatch <= mismatch`; the five 24 h segments sum to 86,400 s;
- latency window ≤ 60 s + tolerance (the W>60 rows at p=50 are explained in the
  paper: the nominal cap is 60 s; a slow InitConf can extend a cycle);
- no non-finite values.

Reproducibility: seeds are fixed (`20261213`); two full runs produce
byte-identical CSV files. The summary JSON contains `elapsed_s` and is therefore
not byte-identical between runs; all other fields are. `data/stats.py` and the
generators use deterministic bootstrap seeds, so numbers/tables/figures are
identical between runs.

## 2. Statistics, tables, number macros, figures

```bash
python data/stats.py --self-test          # 9/9 checks
python paper/tables/audit_v5.py           # independent cross-check; result: OK
python paper/tables/make_numbers.py       # -> paper/generated/numbers.tex
python paper/tables/make_tables.py        # -> paper/tables/tab_*.tex (data-driven floats)
python paper/figures/make_figures.py      # -> paper/figures/refresh_timeline.pdf, downgrade_paths.pdf
```

The generators read the CSVs/JSON above, `experiments/results/summary.json`,
`experiments/results/e7/summary.json`, `experiments/results/e8/summary.json`,
`experiments/results/e9/summary.json` and `data/single_initiator_summary.json`;
no number in the prose or a caption is hand-typed. `paper/tables/tab_sources.tex` is a hand-maintained source-evidence
table (a static map, not data). Generated files: `numbers.tex`, `tab_sens.tex`,
`tab_burst.tex`, `tab_sim.tex`, `tab_sensitivity.tex`, `tab_experiments.tex`,
and the two figure PDFs (`refresh_timeline.pdf` is in the 16-page paper;
`downgrade_paths.pdf` is a 24 h-budget view kept as an artifact and not included
in the paper). `supplement/main.tex` collects Tables S1--S4 (`tab_sources`,
`tab_sens`, `tab_burst`, `tab_sensitivity`) plus supplementary Appendix A (the
formal-artefact note moved out of the main paper) and builds with one `pdflatex`
pass.

## 3. The paper

```bash
cd paper
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
```

Expected: **16 pages** (fixed limit 16, including references), no unresolved
references, no overfull boxes (one 1.3 pt overfull vbox warning on the last
page is harmless). Build the supplement from `supplement/` with
`pdflatex main.tex`. The title page is an anonymous submission block; replace it
with the author block for camera-ready.

## 4. ProVerif query-sensitivity check (supplementary Appendix A)

```bash
cd proverif
python gen_model.py          # regenerates base + five mutants from one source
python run_proverif.py       # requires a ProVerif 2.05 binary on PATH
```

`out/results.json`, `out/results.md` and `out/*.txt` are committed. The matrix is
identical to the previous round; the model is a sensitivity check, not a
refinement of the Rust code. If no ProVerif binary is available, inspect the
committed transcripts.

## 5. Lean development (supplementary Appendix A)

```bash
cd lean
& 'G:/academic_tools/elan-home/bin/lean.exe' Combiner.lean
```

Expected: exit 0, four `#print axioms` lines listing only `propext` and
`Quot.sound`. The file has no imports and no `sorry`; `build.txt` records the
output. It checks finite counting arithmetic, not a cryptographic bound.

## 6. Experiments E1–E9 (VM)

The VM and the wrapper are described in `TESTING.md` and the wrapper guide.
From Git Bash on the host, with the sandbox off:

```bash
bash <VM_WRAPPER> doctor
bash <VM_WRAPPER> run <REPO>/experiments/e5_wgset_order.sh /tmp/e5-out
bash <VM_WRAPPER> run <REPO>/experiments/e4_psk_race.sh     /tmp/e4-out
bash <VM_WRAPPER> run <REPO>/experiments/e1_psk_swap.sh     /tmp/e1-out
bash <VM_WRAPPER> run <REPO>/experiments/e2_kill_one.sh     /tmp/e2-out
bash <VM_WRAPPER> run <REPO>/experiments/e3_block_port.sh   /tmp/e3-out
bash <VM_WRAPPER> run <REPO>/experiments/e6_both_stop.sh    /tmp/e6-out
bash <VM_WRAPPER> run <REPO>/experiments/e3_negative_egress.sh /tmp/e3-neg-out
bash <VM_WRAPPER> run <REPO>/experiments/jitter_diagnostic.sh /tmp/jitter-out

# E7 (real daemons behind a userspace logging UDP relay, two-sided configuration)
bash <VM_WRAPPER> put experiments/e7_loss_relay.py /tmp/e7_loss_relay.py
for r in 0 1 2; do   # clean: two handshakes, 3 runs
  bash <VM_WRAPPER> ssh "sudo -n python3 /tmp/e7_loss_relay.py --mode clean --cycles 2 --out /tmp/e7-clean-rep$r --instance 0 --seed $((20261215+r))"
done
for typ in InitHello RespHello InitConf EmptyData; do for r in 0 1 2 3 4; do
  bash <VM_WRAPPER> ssh "sudo -n python3 /tmp/e7_loss_relay.py --mode targeted --dropfirst $typ --out /tmp/e7-t-$typ-rep$r --instance 1 --seed $((20261215+r))"
done; done
bash <VM_WRAPPER> put experiments/e7_long_launch.sh /tmp/e7_long_launch.sh
bash <VM_WRAPPER> ssh 'sudo -n bash /tmp/e7_long_launch.sh 4 long burst 0'  # 4 x 4800 s SERIAL from instance 0; 4th arg = START index; finished instances copied to /root/e7-out
# collect /tmp/e7-clean-rep*, /tmp/e7-t-*-rep*, /tmp/e7-long-* into
# experiments/results/e7/{clean/rep0..2, targeted/<type>/rep0..4, long/inst0..3}
python experiments/analyze_e7.py

# E8 (restart and sessionless state; default Quiet verbosity, no outfile)
bash <VM_WRAPPER> put experiments/e8_restart_sessionless.py /tmp/e8_restart_sessionless.py
bash <VM_WRAPPER> ssh 'sudo -n python3 /tmp/e8_restart_sessionless.py --scenario a --out /tmp/e8-a --instance 0'
bash <VM_WRAPPER> ssh 'sudo -n python3 /tmp/e8_restart_sessionless.py --scenario b --out /tmp/e8-b --instance 0'
# collect /tmp/e8-a into experiments/results/e8/restart_blocked, /tmp/e8-b into
# experiments/results/e8/single_restart
python experiments/analyze_e8.py

# E9 (reference monitor + write-outcome patch; needs the patched binary)
# Build once from a v0.2.3 checkout (prerequisites in TESTING.md):
bash patches/build_patched_rosenpass.sh /path/to/rosenpass-v0.2.3-checkout
sudo install -m755 /path/to/rosenpass-v0.2.3-checkout/target/release/rosenpass /usr/local/bin/rosenpass-patched
bash <VM_WRAPPER> put experiments/refmon.py /tmp/refmon.py
bash <VM_WRAPPER> put experiments/e9_refmon_demo.py /tmp/e9_refmon_demo.py
bash <VM_WRAPPER> put experiments/e7_loss_relay.py /tmp/e7_loss_relay.py
bash <VM_WRAPPER> ssh 'sudo -n mkdir -p /root/e9-out'
for sc in both_stop sessionless writefail; do
  bash <VM_WRAPPER> ssh "sudo -n python3 /tmp/e9_refmon_demo.py --scenario $sc --out /root/e9-out/$sc --instance 0"
done
# collect /root/e9-out/{both_stop,sessionless,writefail} into experiments/results/e9/
python experiments/analyze_e9.py

# matched single-initiator model control (no VM needed)
cd data && python run_single_initiator_control.py && cd ..
```

The jitter script is a harness diagnostic for E4's scheduling stalls, not a
protocol experiment; it needs no root inside the VM.

Collect the logs and telemetry (tar them inside the VM and `vm.sh get`), put
them under `experiments/results/<eN>/`, then:

```bash
python experiments/analyze_results.py     # parses logs/CSV -> experiments/results/summary.json
```

`summary.json` (E1–E6), `experiments/results/e7/summary.json` (E7, parsed by
`python experiments/analyze_e7.py`), `experiments/results/e8/summary.json` (E8,
parsed by `python experiments/analyze_e8.py`) and
`experiments/results/e9/summary.json` (E9, parsed by
`python experiments/analyze_e9.py`) are the experiment inputs to the number
generator. Raw logs, per-poll/per-trial telemetry and E7/E8/E9
packet/PSK/event logs are committed so that every interval and count can be
recomputed. Timing runs must be exclusive on the VM (see `TESTING.md`); the
total wall time is about 55–65 minutes for E1–E6, about 5.5 h for E7 (four
serial 80-min instances plus the clean/targeted repeats), about 26 minutes for
E8 and about 8 minutes for E9 (two 210 s observations plus a 12 s write-failure
run). E1, E2 and E3 were repeated; E4 is 2 directions × {baseline, pre,
inflight, post} × 5 repeats (50 trials); E5 is 1,200 trials in three variants;
E6 is a 480 s observation after killing both daemons; E7 consists of three clean
two-handshake runs, five targeted drop-first runs per message type (20), and
four serial 80-min burst runs at p=30%, β=80 s with `/proc/loadavg` and steal
ticks recorded; E8 is one run per scenario; E9 is one run per scenario
(both_stop 210 s, sessionless 210 s, writefail 12 s) with the patched binary
(record of every completed `wg set`) and `refmon.py` polling every 0.5 s.

## 7. Evidence manifest

```bash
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
  table; the working copies under `tmp/` are not part of the repository. E9's
  patched binary is not vendored either: the diff (`patches/`) and build script
  rebuild it from v0.2.3; `target/release/rosenpass` was built from a patched
  checkout (sha256 of `rosenpass-patched` at run time:
  `e7457edf…16e8`; original release binary `76eab373…103b`).
- The old v1–v3 simulation family was superseded and removed; the 2026-12-13
  experiment logs are kept only under `experiments/results/legacy/` and are not
  used as evidence. Git history retains the old tree (including the v9
  single-initiator E7 run, superseded by the two-sided rerun in v10).
