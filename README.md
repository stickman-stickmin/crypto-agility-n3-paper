# Fail-Closed but Unobserved

**Key-Refresh Agility and Lifecycle Observability in Hybrid WireGuard–Rosenpass VPNs**

> Research paper and reproducible evidence package. **Version v10** (2026-12-18;
> M5-2 addendum 2026-12-19): revision of v9 (`4530b38`) in response to the
> external review of v9 (`review-TDSC-v9.md`, not shipped here), for **IEEE
> Transactions on Dependable and Secure Computing (TDSC)**, two-column IEEEtran,
> **fixed 16-page limit** (raised from 15 on 2026-12-19 for the M5-2 prototype);
> the paper is **16 pages** (including references). The point-by-point response
> is [`REVISION-RESPONSE-v10.md`](REVISION-RESPONSE-v10.md); earlier responses
> are kept in [`REVISION-RESPONSE-v9.md`](REVISION-RESPONSE-v9.md) and
> [`REVISION-RESPONSE-v8.md`](REVISION-RESPONSE-v8.md).

The repository contains the LaTeX source and built PDF
(`paper/main.tex`, `paper/main.pdf`), supplementary material
(`supplement/main.tex`, `supplement/main.pdf`; Tables S1–S4 + supplementary
Appendix A), the source-derived simulation and statistics (`data/`), nine
single-host experiments and raw logs/telemetry (`experiments/`), a write-log
patch of Rosenpass v0.2.3 and an external reference monitor (`patches/`,
`experiments/refmon.py`), the ProVerif
query-sensitivity model and Lean counting development (`proverif/`, `lean/`), a
claim–evidence map (`claim_evidence.csv`), the specification
(`paper.spec.yaml`) and the evidence manifest (`manifest.json`).

## 1. What the paper asks

**What does the implementation of the key lifecycle do to the data plane, and
can an operator tell from outside when it stops doing it?** The objects are
WireGuard with Rosenpass v0.2.3 at a pinned commit (`512fe42`).

- Writing the Rosenpass output session key (OSK) into the WireGuard PSK field
  **does not** invalidate the installed transport keypair: it keeps forwarding
  until its own 180 s rejection deadline. Erasure acts on the PSK.
- The **usable keypair age** is bounded by WireGuard; the composition age
  κ ≤ 180 s + D while both daemons stay alive continuously and every write
  (including erasures) succeeds, is applied in order and within D. When **both**
  daemons stop, the last shared OSK remains configured and both per-peer OSK
  ages and κ grow without bound. A single stopped daemon whose survivor holds a
  session becomes an **outage** within two keypair lifetimes after the survivor
  erases. A **restart** enters a **sessionless** state: no session, no erasure
  timer, the old shared OSK stays configured, so κ can exceed 180 s with both
  daemons running until a post-restart handshake completes. Failed or overtaken
  writes (both writes failing or reordering to a matching old OSK) are a second
  route.
- The retransmission machine is **two-stage**: only `InitHello` and `InitConf`
  are stored and retransmitted; `RespHello` and `EmptyData` are not. A lost
  `RespHello` is recovered by the next `InitHello` (backoff continues); storing
  `InitConf` resets the index.
- Packet loss reaches the fail-closed path in the source-derived model: at 30%
  independent loss, 13 erased cycles in 29,911 cycles; at 0–10% none in 30,000
  cycles per level (run-level 95% bound 0.30%). Burst length governs the rate:
  at 30% average loss, mean bursts of 5 s give 0.014% and 80 s give 14.30%
  (two-sided) or 15.68% (single-initiator arm). E7 checks the real binary's
  retransmission order and erasure path under logged loss in the model's
  two-sided regime; E8 observes the restart/sessionless state and simultaneous
  initiation directly; E9 demonstrates a reference monitor that flags the
  both-stopped and sessionless windows (10.3 s and 10.6 s after they begin) and
  a write-outcome patch of v0.2.3 that records a failed `wg set` with exit
  code 1.
- Can an operator see it? **No** on any of the three surfaces. The only record
  is conditional (`output-key` with an `outfile`, printed before the write;
  `info!` only at `Verbose` with `RUST_LOG ≥ info`), carries no timestamp or
  result, and is absent in both-stopped and sessionless states. No query or
  monitor reports κ. `wg show preshared-keys` prints `(none)` for an unset or
  all-zero PSK and so detects a never-provisioned peer, but not provenance or
  age.

## 2. What changed in v10 (response to the external review of v9)

| review item | v10 change |
| --- | --- |
| M1 E7 vs model regime | Both fixes: `rp_model.py` gains a `single_initiator` arm (1,873/11,944 = 15.68%, cluster CI 15.10–16.32%, 131.0 s cycle, 50 s window) alongside the two-sided 14.30% (1,820/12,728, 121.5 s cycle, 60 s window); E7 converted to the **two-sided** configuration with startup stagger and rerun **serially** (4 × 80 min, load/steal logged). Clean (3 runs), targeted (5 per type), long (4 serial) replaced; instance-level cluster bootstrap replaces the cycle-level Wilson interval as the primary interval; open-tail cycles and attempts/cycle reported. |
| M2 sessionless evidence | New **E8** (`e8_restart_sessionless.py`): (a) both daemons restarted together while the relay drops all RP datagrams for 480 s → tunnel forwards, PSK stays old, logs 0 B, old OSK age > 480 s; release → new shared OSK in 3.31 s, then B,A,B at 121.6 s; (b) single restart with B dead → sessionless survivor does not erase at Trej (480 s, 0 B log). `semantics.tex` wording corrected; model text states sessionless is folded into κ>180 h; crossed exchange noted as not modelled / timing-dependent. |
| M3 P2/P3/Table I/contribution 1 | D defined at P2, "applied within D of issue" added (incl. erasure writes); Table I formula `B2 = Trej + D = 180 s + D`; P2 failure condition narrowed to both writes failing/reordered; P3 domain excludes manual reconfiguration and second clause fixed; contribution 1 conditions completed. |
| M4 classification & terms | Three end-to-end composition experiments (E2, E3, E6), three isolating experiments (E1, E4, E5), two real-binary experiments (E7, E8), and the E9 reference-monitor/write-patch demonstration; "erased cycles" vs "erasure events" unified across abstract, text, tables, conclusion and supplement footnotes; abstract avoids "measure". |
| M5 positioning & docs | NIST SP 800-57 and 3 runtime-monitoring references added (29 entries, all cited); Artifact Availability subsection added; local VM paths in REPRO/TESTING/experiments README replaced by `<VM_WRAPPER>`/`<REPO>` placeholders. **M5-2 implemented (option C, both prototypes, 2026-12-19)**: (a) `patches/rosenpass-v0.2.3-write-log.patch` appends a JSON write-outcome record (timestamp, peer, reason, device, exit code) after `wg set` exits; (b) `experiments/refmon.py` polls `wg show` and daemon PIDs every 0.5 s and raises BOTH_STOPPED / SESSIONLESS / PSK_MISMATCH / WRITE_FAILED alerts; new E9 + Discussion §VII-B; the monitor is sound for the silent states but incomplete for κ while healthy. |
| M6 text/facts | Duplicate keyword fixed; "All six" → "All nine"; abstract grammar rewritten (~250 words incl. E9 sentence); E7 clean cycle 121.6 s aligned with the two-sided model's 121.5 s; wording kept as "mechanism/consistency check on one loss pattern, not a deployment rate". |
| page limit | **16 pages fixed** (raised from 15 on 2026-12-19 to fit M5-2): v10 had compressed the paper to 15 pages (prose condensed, Tables I/III tightened, Appendix A moved to the supplement); the M5-2 additions bring it to **16 pages** including references. |

## 3. Evidence boundary

**There is no deployed VPN measurement in this repository.**

| evidence | what it is | what it is not |
| --- | --- | --- |
| source analysis | line-pinned read of Rosenpass v0.2.3 `512fe42` and Linux 6.8 WireGuard | not runtime observation; PSK-write-does-not-expire-keypair was read from the kernel netlink path and tested in E1 |
| ProVerif 2.05 | query-sensitivity check: 5 queries × 5 generated single-rule controls | not a refinement of Rust; no timers, no second stateful peer |
| discrete-event simulation | source-derived two-peer model (two-stage machine, split writes, WG replay, write faults) plus a matched single-initiator arm | not deployment traffic; single in-flight handshake; no data-plane loss; no host reboot; model-form error exceeds sampling intervals |
| Lean 4 | finite counting arithmetic (129 lines, no imports, no `sorry`) | not a probability argument, not a cryptographic bound |
| E1–E6 | one host, network namespaces, software WireGuard; a handful of intervals per run | not a two-host testbed; E4's window is manufactured with netem; E2/E3/E6 single-initiator |
| E7 | real Rosenpass 0.2.3 behind a userspace logging UDP relay, two-sided configuration; clean ×3, targeted ×5 per type, four serial 80-min burst runs | userspace relay with fixed 0.5 s delay; finite cycles; not a deployment rate |
| E8 | restart/sessionless state on the real binary, two-sided relay, default verbosity: both-restart + 480 s block, single-restart survivor | one run per scenario; crossed exchange after simultaneous initiation is timing-dependent and not bounded |

## 4. Experiments at a glance

Raw logs and per-poll/per-trial telemetry are in `experiments/results/`;
`experiments/results/summary.json` (E1–E6),
`experiments/results/e7/summary.json` (E7) and
`experiments/results/e8/summary.json` (E8) and
`experiments/results/e9/summary.json` (E9) are parsed by `analyze_results.py`,
`analyze_e7.py`, `analyze_e8.py` and `analyze_e9.py`.

| id | what was done | headline result |
| --- | --- | --- |
| E1 | write a PSK one side does not share; 3 repeats | traffic stops 179.2–180.0 s after the write; handshake age 180.7–181.2 s at first failed probe; recovery 2.9–13.9 s |
| E2 | `SIGKILL` one daemon; 2 repeats | survivor erases 174.2–174.4 s after kill; tunnel forwards 120.7–122.9 s more; down 181.1–183.6 s (last hs → down); 0 bytes log |
| E3 | ingress-drop RP UDP/9999; 2 repeats | erase 172.5–172.8 s; down 122.0–122.2 s later; recovery 2.0–5.6 s; 0 bytes log |
| E4 | PSK write pre/inflight/post, 50 trials | baseline 1.42 s; in-flight 6.73 s (extra rekey timeout, 10/10); 0 timeouts/epoch disagreements; 13/50 probe-window failures (6/20 baseline, VM stalls) |
| E5 | back-to-back `wg set`; 1,200 trials | old value wins 194/400 (48.5%) plain; 400/400 with 50 ms delay; 400/400 with 200 ms |
| E6 | kill both daemons, observe 480 s; 1 run | tunnel forwards (201/201 polls); PSKs equal/unchanged; 4 WG rekeys; OSK age 483.5 s at end; 0 bytes log |
| E7 | real binary behind logging UDP relay, two-sided, serial: clean ×3, targeted ×5 per type, long 4 × 80 min (p=30%, β=80 s) | clean 121.60–121.62 s cycle, second handshake by B; targeted 20/20 recovered, one exchange/side, PSKs equal; long: 145 cycles (141 closed + 4 open tail, 0 open-tail erased), 18 erased cycles (36 erasure events) = 12.41% (cluster 95% CI 9.46–15.49%; per-instance 9.09–16.67%, i.e. 3/33, 6/36, 4/41, 5/35), 15.06 transmissions/cycle (model 12.38), load max 1.13, steal 0 ticks; matched two-sided model 14.30% (1,820/12,728); single-initiator model arm 15.68% (1,873/11,944) |
| E8 | restart/sessionless: both restart + 480 s block; single restart with B dead | (a) blocked 480 s: 221/221 polls ok, PSK old, logs 0 B, old OSK age 480.2 s; release: new shared OSK in 3.31 s, then B,A,B; 3 episodes of split-write transient (max 1.34 s); (b) 480 s: 225/225 polls, PSK old (age 480.6 s), 74 InitHello, 0 B log |
| E9 | reference monitor (0.5 s poll) + patched write-outcome log: both stopped; single restart; failed `wg set` | baseline 6/6 `exchanged` records exit 0; both stopped: BOTH_STOPPED +10.3 s, 94/94 polls, old OSK age 213.7 s, 0 B logs, no record during window; sessionless: SESSIONLESS +10.6 s, 93/93 polls, age 213.7 s, 0 B logs, 37 InitHello; failed write: exit 1, WRITE_FAILED +0.33 s, default log 153 B generic error |

## 5. Simulation at a glance

- `data/rp_model.py` — two-peer message-level machine, split writes, WG keypair
  replay, write pipeline, independent/burst channel, paired shared downtime,
  single-initiator option.
- `data/sim_v4.py` — Scenario A (1000 runs/cell independent, 500 burst),
  Scenario B (14 configs × 400 runs × 24 h), latency/downtime/write-fault
  sensitivity; writes CSVs + `sim_v4_summary.json`.
- `data/run_single_initiator_control.py` — matched single-initiator arm (burst
  p=30%, β=80 s stationary + p=0) → `single_initiator_{runs,cycles}.csv`,
  `single_initiator_summary.json`.
- `data/test_semantics.py` — 60 scripted trajectory checks; all pass.
- `data/stats.py` — run-level cluster bootstrap, exact bounds, Wilson/CP;
  self-test 9/9.
- `paper/tables/make_numbers.py`, `make_tables.py`,
  `paper/figures/make_figures.py` — numbers, tables and figures from artefacts.

Headline Scenario A numbers (source arm, 1 h runs): p = 30% independent
13/29,911 cycles; p = 40%: 189/29,146; p = 50%: 1,088/27,901; zero at
p = 0/5/10 (0/30,000 cycles each). Burst at p = 30%: β=5 s 2/14,684; β=10
66/14,509; β=20 400/14,167; β=40 1,213/13,534; β=80 1,820/12,728 (14.30%);
single-initiator arm at β=80: 1,873/11,944 (15.68%). Perstage at 50%:
32/29,511; epoch at 30%: 191/29,592; epoch at 50%: 4,878/23,948.

## 6. Quick start

```bash
# 1) simulation + tests (about 13 min total: full sim ~9 min, control ~3 min)
cd data
python test_semantics.py
python run_single_initiator_control.py
python sim_v4.py
python stats.py --self-test

# 2) tables, number macros, figures
cd ..
python paper/tables/make_numbers.py
python paper/tables/make_tables.py
python paper/figures/make_figures.py

# 3) E7/E8/E9 summaries from the committed raw outputs (no VM needed)
python experiments/analyze_e7.py
python experiments/analyze_e8.py
python experiments/analyze_e9.py
python paper/tables/make_numbers.py
python paper/tables/make_tables.py

# 4) paper + supplement (pdflatex -> bibtex -> pdflatex x2); 16 pages
cd paper
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
cd ../supplement
pdflatex -interaction=nonstopmode main.tex
cd ..

# 5) manifest (after any change; run from the repository root)
python tools/build_manifest.py
python tools/verify_manifest.py
```

Experiments E1–E6 run on the lab VM; E7 runs the real daemons behind a
userspace UDP relay (`experiments/e7_loss_relay.py`,
`experiments/e7_long_launch.sh`, four serial 80-min instances); E8 restarts the
daemons into the sessionless state (`experiments/e8_restart_sessionless.py`); E9
runs the external monitor `experiments/refmon.py` and the patched binary
(`patches/build_patched_rosenpass.sh`, `experiments/e9_refmon_demo.py`). See
`TESTING.md` for VM rules and `REPRO.md` for the full operational map.

## 7. Repository map

```text
paper/
  main.tex                  IEEEtran journal source (v10); sections/ inputs
  main.pdf                  built paper (16 pages)
  refs.bib                  29 verified entries (IEEEtran)
  sections/                 abstract, introduction, background, semantics,
                            experiments, simulation, discussion, related,
                            conclusion
  generated/numbers.tex     every measured/derived number quoted in prose/captions
  tables/                   make_numbers.py, make_tables.py, tab_*.tex,
                            audit_v5.py; tab_sources.tex is a supplementary table
  figures/                  make_figures.py, refresh_timeline.pdf (in paper),
                            downgrade_paths.pdf (artifact, not in paper)
supplement/
  main.tex, main.pdf        Tables S1–S4 + supplementary Appendix A (formal artefacts)
data/
  rp_model.py               source-derived two-peer model (two-sided + single-initiator)
  sim_v4.py                 scenario drivers
  run_single_initiator_control.py   matched single-initiator arm
  test_semantics.py         60 trajectory checks
  stats.py                  run-level statistics (self-test)
  scenario_a_{runs,cycles}.csv, scenario_b_runs.csv,
  sensitivity_v4_{runs,latency}.csv, sim_v4_summary.json,
  single_initiator_{runs,cycles}.csv, single_initiator_summary.json
experiments/
  e1..e6 scripts, precheck.sh, analyze_results.py, jitter_diagnostic.sh
  e7_loss_relay.py, e7_long_launch.sh, analyze_e7.py
  e8_restart_sessionless.py, analyze_e8.py
  refmon.py, e9_refmon_demo.py, analyze_e9.py
  results/{e1..e6}/         logs + telemetry
  results/e7/               clean/rep0..2, targeted/{InitHello,RespHello,InitConf,EmptyData}/rep0..4,
                            long/inst0..3, summary.json
  results/e8/               restart_blocked/, single_restart/, summary.json
  results/e9/               both_stop/, sessionless/, writefail/, summary.json
  results/summary.json      parsed E1–E6 evidence
patches/
  rosenpass-v0.2.3-write-log.patch   post-write JSON record in output_key (M5-2)
  build_patched_rosenpass.sh         build/install instructions
proverif/                   gen_model.py, rosenpass_refresh.pv, mutants/, out/
lean/                       Combiner.lean (129 lines), build.txt, README
tools/                      build_manifest.py, verify_manifest.py
claim_evidence.csv          claim -> evidence -> verification -> risk/gap
paper.spec.yaml             revision specification and claims
README.md, REPRO.md, TESTING.md
REVISION-RESPONSE-v8.md, REVISION-RESPONSE-v9.md, REVISION-RESPONSE-v10.md
manifest.json               LF-normalised SHA-256 of every tracked file
```

## 8. Version pinning and limits

- Rosenpass v0.2.3, tag `v0.2.3`, commit `512fe426be9281366d92a910d391fe8ddd72bd10`
  (2026-08-03); paths in the paper are relative to `rosenpass/src/`. E9 runs a
  patched build of this commit (`rosenpass-patched`, patch in `patches/`); the
  release binary is unchanged and used by E1–E8.
- Linux 6.8 WireGuard source; the VM runs 6.8.0-155 with `wireguard-tools`
  1.0.20210914.
- The paper is an anonymous submission draft: replace the author block for
  camera-ready.
- The source analysis, ProVerif/Lean artefacts and first draft were produced with
  LLM assistance used as drafting and coding tools; the human authors are
  responsible for every claim, number and citation.
