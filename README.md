# Fail-Closed but Unobserved

**Key-Refresh Agility and Lifecycle Observability in Hybrid WireGuard–Rosenpass VPNs**

> Research paper and reproducible evidence package. **Version v9** (2026-12-15):
> revision of v8 (`6e22fb9`, itself a rebuild from `551f8b2`) in response to the
> external review of v8 (`review-TDSC-v8.md`, not shipped here), for **IEEE
> Transactions on Dependable and Secure Computing (TDSC)**, two-column IEEEtran,
> hard limit 20 pages, target ≤16 pages; the paper is **16 pages**. The
> point-by-point response is [`REVISION-RESPONSE-v9.md`](REVISION-RESPONSE-v9.md);
> the v8 response is kept in [`REVISION-RESPONSE-v8.md`](REVISION-RESPONSE-v8.md).

The repository contains the LaTeX source and built PDF
(`paper/main.tex`, `paper/main.pdf`), supplementary tables
(`supplement/main.tex`, `supplement/main.pdf`), the source-derived simulation
and statistics (`data/`), seven single-host experiments and raw logs/telemetry
(`experiments/`), the ProVerif query-sensitivity model and Lean counting
development (`proverif/`, `lean/`), a claim–evidence map
(`claim_evidence.csv`), the specification (`paper.spec.yaml`) and the evidence
manifest (`manifest.json`).

## 1. What the paper asks

**What does the implementation of the key lifecycle do to the data plane, and
can an operator tell from outside when it stops doing it?** The objects are
WireGuard with Rosenpass v0.2.3 at a pinned commit (`512fe42`).

- Writing the Rosenpass output session key (OSK) into the WireGuard PSK field
  **does not** invalidate the installed transport keypair: it keeps forwarding
  until its own 180 s rejection deadline. Erasure acts on the PSK.
- The **usable keypair age** is bounded by WireGuard; the composition age
  κ ≤ 180 s while both daemons stay alive continuously with ordered successful
  writes. When **both** daemons stop, the last shared OSK remains configured and
  both per-peer OSK ages and κ grow without bound. A single stopped daemon whose
  survivor holds a session becomes an **outage** within two keypair lifetimes
  after the survivor erases. A **restart** enters a **sessionless** state: no
  session, no erasure timer, the old shared OSK stays configured, so κ can
  exceed 180 s with both daemons running until a post-restart handshake
  completes. Failed or overtaken writes are a second route.
- The retransmission machine is **two-stage**: only `InitHello` and `InitConf`
  are stored and retransmitted; `RespHello` and `EmptyData` are not. A lost
  `RespHello` is recovered by the next `InitHello` (backoff continues); storing
  `InitConf` resets the index.
- Packet loss reaches the fail-closed path in the source-derived model: at 30%
  independent loss, 13 erasures in 29,911 cycles; at 0–10% none in 30,000
  cycles per level (run-level 95% bound 0.30%). Burst length governs the rate:
  at 30% average loss, mean bursts of 5 s give 0.014% and 80 s give 14.3%.
  E7 checks the real binary's retransmission order and erasure path under
  logged loss.
- Can an operator see it? **No** on any of the three surfaces. The only record
  is conditional (`output-key` with an `outfile`, printed before the write;
  `info!` only at `Verbose` with `RUST_LOG ≥ info`), carries no timestamp or
  result, and is absent in both-stopped and sessionless states. No query or
  monitor reports κ. `wg show preshared-keys` prints `(none)` for an unset or
  all-zero PSK and so detects a never-provisioned peer, but not provenance or
  age.

## 2. What changed in v9 (response to the external review of v8)

| review item | v9 change |
| --- | --- |
| M1 sessionless state | Added to the lifecycle model, P2, contract clause 2, abstract, contributions and Table I; Scenario B note says κ > 180 s already includes the post-restart window (`_crash_peer`/`_restart_peer` clear the session). |
| M2 real-binary loss validation | New **E7** (`e7_loss_relay.py`): real Rosenpass 0.2.3 daemons behind a logging UDP relay; clean cycle, targeted first-packet loss for all four message types, and four parallel burst runs (p = 30%, β = 80 s, ~36 min); 8 of 55 cycles erased (14.55%, Wilson 7.56–26.16%) vs model 14.30%; results under `experiments/results/e7/`. Absolute model rates remain labelled model results. |
| M3 P3 naming | Renamed **P3 (no fallback on a successful write)**: fault-model property, not active-adversary downgrade resistance; never-negotiated state stays under P5; distinguished from combiner security. |
| M4 observability definition | Definition 1 rewritten: (E) is coverage + prefix-reconstructibility (timestamp, peer, cause, write outcome, timer/no-message transitions); relation to event-sourced (Q) stated. |
| M5 experiment scale | E1–E3 means removed (ranges; n = 3/2/2); E4 primary outcomes = completion/epoch agreement/PSK agreement, ping failures secondary; E6 labelled single-run demonstration; contributions separate composition experiments (E1–E3, E6) from isolating micro-experiments (E4, E5). |
| M6 formal artefacts & pages | Appendix A compacted (honest reach + matrix + proof-gap note); Table III (source evidence) and Scenario-A/sensitivity tables moved to `supplement/main.pdf` (Tables S1–S4); redundant disclaimers trimmed; paper reduced from 18 to 16 pages. |
| M7 positioning & citations | Abstract rewritten; positioning sharpened; non-peer-reviewed 2026 blog references removed; repeated disclaimers reduced; `refs.bib` annotations normalised to their own entries (25 entries). |
| minor facts | `wg show` `(none)` corrected; abstract/P2 conditional wording aligned; P4 Table I row corrected; derived numbers hand-typed ($36\times$, $15\times$, $5\times$, 2.25, nine, 33.3, 23.3) replaced by macros; README bib count, missing `notes/` references, local `E:\vmware\说明.md` paths and orphan `tab_delta.tex` cleaned; E1 timing arithmetic aligned. |

## 3. Evidence boundary

**There is no deployed VPN measurement in this repository.**

| evidence | what it is | what it is not |
| --- | --- | --- |
| source analysis | line-pinned read of Rosenpass v0.2.3 `512fe42` and Linux 6.8 WireGuard | not runtime observation; PSK-write-does-not-expire-keypair was read from the kernel netlink path and tested in E1 |
| ProVerif 2.05 | query-sensitivity check: 5 queries × 5 generated single-rule controls | not a refinement of Rust; no timers, no second stateful peer |
| discrete-event simulation | source-derived two-peer model (two-stage machine, split writes, WG replay, write faults) | not deployment traffic; single in-flight handshake; no data-plane loss; no host reboot; model-form error exceeds sampling intervals |
| Lean 4 | finite counting arithmetic (129 lines, no imports, no `sorry`) | not a probability argument, not a cryptographic bound |
| E1–E6 | one host, network namespaces, software WireGuard; a handful of intervals per run | not a two-host testbed; E4's window is manufactured with netem; E2/E3/E6 single-initiator |
| E7 | real Rosenpass 0.2.3 behind a userspace logging UDP relay; directed loss and long burst runs | userspace relay with fixed 0.5 s delay and single-initiator config; finite cycles; not a deployment rate |

## 4. Experiments at a glance

Raw logs and per-poll/per-trial telemetry are in `experiments/results/`;
`experiments/results/summary.json` (E1–E6) and
`experiments/results/e7/summary.json` (E7) are parsed by `analyze_results.py`
and `analyze_e7.py`.

| id | what was done | headline result |
| --- | --- | --- |
| E1 | write a PSK one side does not share; 3 repeats | traffic stops 179.2–180.0 s after the write; handshake age 180.7–181.2 s at first failed probe; recovery 2.9–13.9 s |
| E2 | `SIGKILL` one daemon; 2 repeats | survivor erases 174.2–174.4 s after kill; tunnel forwards 120.7–122.9 s more; down 181.1–183.6 s (last hs → down); 0 bytes log |
| E3 | ingress-drop RP UDP/9999; 2 repeats | erase 172.5–172.8 s; down 122.0–122.2 s later; recovery 2.0–5.6 s; 0 bytes log |
| E4 | PSK write pre/inflight/post, 50 trials | baseline 1.42 s; in-flight 6.73 s (extra rekey timeout, 10/10); 0 timeouts/epoch disagreements; 13/50 probe-window failures (6/20 baseline, VM stalls) |
| E5 | back-to-back `wg set`; 1,200 trials | old value wins 194/400 (48.5%) plain; 400/400 with 50 ms delay; 400/400 with 200 ms |
| E6 | kill both daemons, observe 480 s; 1 run | tunnel forwards (201/201 polls); PSKs equal/unchanged; 4 WG rekeys; OSK age 483.5 s at end; 0 bytes log |
| E7 | real binary behind logging UDP relay: clean, four drop-first tests, 4 parallel burst runs (p=30%, β=80 s, ~36 min) | clean 8 transmissions (2/type); targeted drops: 1 exchange/side, PSKs equal; long: 8 erased cycles / 55 (14.55%, Wilson 7.56–26.16%) vs model 14.30% (1,820/12,728); 16 erasure events |

## 5. Simulation at a glance

- `data/rp_model.py` — two-peer message-level machine, split writes, WG keypair
  replay, write pipeline, independent/burst channel, paired shared downtime.
- `data/sim_v4.py` — Scenario A (1000 runs/cell independent, 500 burst),
  Scenario B (14 configs × 400 runs × 24 h), latency/downtime/write-fault
  sensitivity; writes CSVs + `sim_v4_summary.json`.
- `data/test_semantics.py` — 57 scripted trajectory checks; all pass.
- `data/stats.py` — run-level cluster bootstrap, exact bounds, Wilson/CP;
  self-test 9/9.
- `paper/tables/make_numbers.py`, `make_tables.py`,
  `paper/figures/make_figures.py` — numbers, tables and figures from artefacts.

Headline Scenario A numbers (source arm, 1 h runs): p = 30% independent
13/29,911 cycles; p = 40%: 189/29,146; p = 50%: 1,088/27,901; zero at
p = 0/5/10 (0/30,000 cycles each). Burst at p = 30%: β=5 s 2/14,684; β=10
66/14,509; β=20 400/14,167; β=40 1,213/13,534; β=80 1,820/12,728 (14.30%).
Perstage at 50%: 32/29,511; epoch at 30%: 191/29,592; epoch at 50%:
4,878/23,948.

## 6. Quick start

```powershell
# 1) simulation + tests (about 10 min total: full sim ~9 min)
cd data
python test_semantics.py
python sim_v4.py
python stats.py --self-test

# 2) tables, number macros, figures
cd ..
python paper/tables/make_numbers.py
python paper/tables/make_tables.py
python paper/figures/make_figures.py

# 3) E7 summary from the committed raw outputs (no VM needed)
python experiments/analyze_e7.py
python paper/tables/make_numbers.py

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
`experiments/e7_long_launch.sh`). See `TESTING.md` for VM rules and
`REPRO.md` for the full operational map.

## 7. Repository map

```text
paper/
  main.tex                  IEEEtran journal source (v9); sections/ inputs
  main.pdf                  built paper (16 pages)
  refs.bib                  25 verified entries (IEEEtran)
  sections/                 abstract, introduction, background, semantics,
                            experiments, simulation, discussion, related,
                            conclusion, appendix
  generated/numbers.tex     every measured/derived number quoted in prose/captions
  tables/                   make_numbers.py, make_tables.py, tab_*.tex,
                            audit_v5.py; tab_sources.tex is a supplementary table
  figures/                  make_figures.py, refresh_timeline.pdf (in paper),
                            downgrade_paths.pdf (artifact, not in paper)
supplement/
  main.tex, main.pdf        Tables S1–S4 (source evidence; Scenario A/sensitivity)
data/
  rp_model.py               source-derived two-peer model
  sim_v4.py                 scenario drivers
  test_semantics.py         57 trajectory checks
  stats.py                  run-level statistics (self-test)
  scenario_a_{runs,cycles}.csv, scenario_b_runs.csv,
  sensitivity_v4_{runs,latency}.csv, sim_v4_summary.json
experiments/
  e1..e6 scripts, precheck.sh, analyze_results.py, jitter_diagnostic.sh
  e7_loss_relay.py, e7_long_launch.sh, analyze_e7.py
  results/{e1..e6}/         logs + telemetry
  results/e7/               clean, targeted/{InitHello,RespHello,InitConf,EmptyData},
                            long/inst0..3, summary.json
  results/summary.json      parsed E1–E6 evidence
proverif/                   gen_model.py, rosenpass_refresh.pv, mutants/, out/
lean/                       Combiner.lean (129 lines), build.txt, README
tools/                      build_manifest.py, verify_manifest.py
claim_evidence.csv          claim -> evidence -> verification -> risk/gap
paper.spec.yaml             revision specification and claims
README.md, REPRO.md, TESTING.md
REVISION-RESPONSE-v8.md, REVISION-RESPONSE-v9.md
manifest.json               LF-normalised SHA-256 of every tracked file
```

## 8. Version pinning and limits

- Rosenpass v0.2.3, tag `v0.2.3`, commit `512fe426be9281366d92a910d391fe8ddd72bd10`
  (2026-08-03); paths in the paper are relative to `rosenpass/src/`.
- Linux 6.8 WireGuard source; the VM runs 6.8.0-155 with `wireguard-tools`
  1.0.20210914.
- The paper is an anonymous submission draft: replace the author block for
  camera-ready.
- The source analysis, ProVerif/Lean artefacts and first draft were produced with
  LLM assistance used as drafting and coding tools; the human authors are
  responsible for every claim, number and citation.
