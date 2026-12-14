# Fail-Closed but Unobserved

**Key-Refresh Agility and Lifecycle Observability in Hybrid WireGuard–Rosenpass VPNs**

> Research paper and reproducible evidence package. **Version v8** (2026-12-14):
> a full revision of `main @ 551f8b2` (v4/v7) in response to `review.md`,
> retargeted to **IEEE Transactions on Dependable and Secure Computing (TDSC)**,
> two-column IEEEtran, hard limit 20 pages (target ≤16; 18 at this commit).
> The point-by-point response is [`REVISION-RESPONSE-v8.md`](REVISION-RESPONSE-v8.md).
>
> The previous version's 25-page draft and v1–v3 simulation family were
> superseded and removed from the tree; the 2026-12-13 logs are archived under
> `experiments/results/legacy/` and are not used as evidence. Git history keeps
> the old tree. See "What changed in v8" below.

The repository contains the LaTeX source and built PDF
(`paper/main.tex`, `paper/main.pdf`), the source-faithful simulation and its
run-level statistics (`data/`), the six single-host experiments and their raw
logs/telemetry (`experiments/`), the ProVerif query-sensitivity model and Lean
counting development (`proverif/`, `lean/`), a claim–evidence map
(`claim_evidence.csv`), the specification (`paper.spec.yaml`) and the evidence
manifest (`manifest.json`).

## 1. What the paper asks

Not "is hybrid post-quantum key exchange secure" (there is ample literature),
but: **what does the implementation of the key lifecycle do to the data plane,
and can an operator tell from outside when it stops doing it?** The objects are
WireGuard with Rosenpass v0.2.3 at a pinned commit (`512fe42`).

- What does writing the Rosenpass output session key (OSK) into the WireGuard
  PSK field do to the installed transport keypair? **Nothing immediately**: the
  keypair keeps forwarding until its own 180 s rejection deadline. Erasure acts
  on the PSK, not the data plane.
- Which ages are bounded? The **usable keypair age** is bounded by WireGuard;
  while both daemons run (and writes succeed in order) the composition age
  κ ≤ 180 s; when **both** daemons stop, the last shared OSK remains configured
  and **both per-peer OSK ages and κ grow without bound** while keepalive traffic
  keeps the tunnel up. One stopped daemon is repaired into an **outage** by the
  survivor's erasure within two keypair lifetimes.
- What is the retransmission machine? **Two-stage**: only `InitHello` and
  `InitConf` are stored and retransmitted; `RespHello` and `EmptyData` are not.
  A lost `RespHello` is recovered by the next `InitHello` (backoff index
  continues); storing `InitConf` resets the index.
- Does packet loss reach the fail-closed path? In the source-faithful model,
  independent loss at 30% is **reachable but rare** (13 erasures in 29,911
  cycles, 1.3% of runs); at 0–10% none was observed in 30,000 cycles per level
  (run-level one-sided 95% bound 0.30%). Burst length governs the rate: at 30%
  average loss, mean bursts of 5 s give 0.014% and 80 s give 14.3%.
- Can an operator see it? **No** on any of the three surfaces. The built-in
  records are transitions only and conditional (`output-key` with an `outfile`,
  or `info!` at `Verbose` with `RUST_LOG ≥ info`); no query or monitor reports
  κ. `wg show preshared-keys` exposes PSK bytes and can detect the all-zero PSK
  of a never-negotiated peer, but not provenance or age.

## 2. What changed in v8 (response to `review.md`)

| review.md item | v8 change |
| --- | --- |
| 1. RespHello retransmission (blocker) | Rebuilt the message-level state machine in `data/rp_model.py`: only `InitHello`/`InitConf` stored; lost `RespHello` recovered by the next `InitHello` without resetting the index; `InitConf` reset; `EmptyData` ack-only. `data/test_semantics.py` has 57 scripted-trajectory checks; all Scenario A/B data and the comparison table were re-run. The corrected model is *not* zero at 30%: 13/29,911 cycles. |
| 2. "Zero observed" = "unreachable" | Deleted. Zero cells (p = 0/5/10%) are reported as 0/30,000 cycles, 0/1,000 runs, with the exact one-sided 95% run-level bound 0.30% (and the naive cycle-level Wilson limit 0.013% is shown only as a labelled comparison). At p = 30% the path is observed. |
| 3. "Only κ unbounded" | Corrected: usable keypair age bounded; OSK ages and κ unbounded when both daemons stop; one stopped daemon → survivor erasure → agreement ends → outage ≤ 2 keypair lifetimes. P2 is conditional and names its process and write conditions; the contract says "both". E6 observes the both-stopped state for 480 s. |
| 4. `wg set` asynchronous | New E5 (1,200 trials): plain 194/400 (48.5%) old value wins; delayed 50 ms 400/400; delayed 200 ms 400/400. Model gains a write pipeline (delay, failure, completion-order application, reorder counting); the "only residual path" wording is removed and the three residual paths are listed. |
| 5. E4 under-evidenced | Rewritten E4: 2 directions × {baseline 10, pre 5, inflight 5, post 5} = 50 trials; both-end `latest-handshakes`, PSK fingerprints, 3-ping probes, final tunnel check. In-flight median 6.73 s vs baseline 1.42 s, 10/10 extra retry, 0 timeouts, 0 handshake-epoch disagreements; 13/50 probe failures are reported honestly (incl. 6/20 baseline; virtualized-host stalls). |
| 6. Statistics | Run-level cluster bootstrap (2,000 resamples) for rates/means; exact run-level zero bounds; burst lengths 5–80 s; stationary vs up initial phase; latency 0–1 s; downtime σ ∈ {0, 0.8, 1.2}; Scenario B labelled conditional; 33.3 s burst cycle; never-negotiated realised fraction reported; paired crash shares one downtime draw and counts once. |
| 7. P4/P5 scoring | Table I separates E / Q / M for P4 and P5: P4 overall **no** (conditional transition records only; neither reports κ); P5 overall **no** (Q is partial: `wg show` detects all-zero PSK; `latest-handshakes` bounds keypair age only). P3 is restricted to the successful-write domain. |
| minor 1–8 | Version/status drift fixed across `paper`, `README`, `REPRO`, `TESTING`, `claim_evidence.csv`, `paper.spec.yaml`; `lean/` and `proverif/` headers aligned; abstract's log claim limited to E2/E3/E6 default-verbosity daemons; raw per-poll/per-trial telemetry and environment headers added; CSV byte-reproducibility separated from the JSON `elapsed_s` caveat; formal details in Appendix A; superseded v1–v3 simulations removed and old logs archived under `experiments/results/legacy/`. |
| Related work | Added key rotation/updatable encryption/PCS, key-management guidance, IKEv2/IPsec SAD comparison, crypto-agility and PRF/HKDF strands; corrected the X-Wing/dual-PRF attribution (dual-PRF is Aviram et al. 2022); verified all 44 bib entries from primary sources. |

## 3. Evidence boundary (read this first)

**There is no deployed VPN measurement in this repository.** No packet capture
on a production link, no two-host testbed, no real loss process.

| evidence | what it is | what it is not |
| --- | --- | --- |
| source analysis | line-pinned read of Rosenpass v0.2.3 `512fe42` and Linux 6.8 WireGuard | not runtime observation; the PSK-write-does-not-expire-keypair assumption is from the kernel netlink path and is tested in E1 |
| ProVerif 2.05 | query-sensitivity check: 5 queries × 5 generated single-rule controls | not a refinement of Rust; no timers, no second stateful peer |
| discrete-event simulation | source-faithful two-peer model (two-stage machine, split writes, WG replay, write faults) | not deployment traffic; single in-flight handshake; no data-plane loss; no host reboot; model-form error exceeds sampling intervals |
| Lean 4 | finite counting arithmetic (129 lines, no imports, no `sorry`) | not a probability argument, not a cryptographic bound |
| E1–E6 | one host, two network namespaces, software WireGuard; a handful of intervals per run | not a two-host testbed; no routing/MTU/NAT variation; E4's window is manufactured with netem; E2/E3/E6 use a single-initiator configuration |

The four kinds of artefact are **not** related by a refinement or consistency
theorem; each section states its own scope. The formal artefacts are collected
in Appendix A and do not carry the paper's quantitative claims.

## 4. Experiments at a glance

Raw logs and per-poll/per-trial telemetry are in `experiments/results/<eN>/`;
`experiments/results/summary.json` is parsed from them by
`experiments/analyze_results.py` and is the only experiment input to the number
generator.

| id | what was done | headline result (see `summary.json` / Table IV) |
| --- | --- | --- |
| E1 | write a PSK one side does not share; 3 repeats, both-end telemetry | traffic stops 179.2–180.0 s after the write (mean 179.6); at the first failed probe the last handshake on both ends is 180.7–181.2 s old; restoring the shared PSK on A alone recovers in 2.9–13.9 s |
| E2 | `SIGKILL` one daemon; 2 repeats, both-end PSK fingerprints | survivor erases 174.2–174.4 s after the kill; A's kernel still holds the old PSK; tunnel forwards 120.7–122.9 s more; down 295.0–297.3 s after the kill; last handshake → down 181.1–183.6 s (180 s deadline + poll latency); 0 bytes of daemon log |
| E3 | drop RP UDP/9999 on ingress in both namespaces; 2 repeats | erase 172.5–172.8 s after the block, both ends hold different values; down 122.0–122.2 s later (294.5–295.0 s after the block); last handshake 180.6–180.8 s before down and after the block; recovery 2.0–5.6 s after unblock; 0 bytes of daemon log |
| E4 | PSK write pre/inflight/post, both directions, 5 repeats + baseline; 50 trials | baseline 1.42 s; in-flight 6.73 s (one rekey timeout, 10/10 extra retry); pre/post 1.42 s; 0 timeouts, 0 epoch disagreements; 13/50 probe-window failures (6/20 baseline, virtualized-host stalls) |
| E5 | two back-to-back `wg set` writes; 4 blocks × 100 × {plain, delayed 50 ms, delayed 200 ms} | old value wins 194/400 (48.5%, Wilson [43.6, 53.4]) plain; 400/400 delayed 50 ms; 400/400 delayed 200 ms; 0 write errors |
| E6 | kill both daemons after a refresh (refresh observed at +130.5 s after baseline); observe 480.4 s; one run | tunnel forwards throughout (201/201 health polls); PSK equal and unchanged; WG rekeys 4× under the same OSK; OSK age 483.5 s at end (range 483.5–485.6); 0 bytes of daemon log |

See `TESTING.md` for VM rules and exact commands. Timing runs are exclusive on
the VM; E1/E2/E3/E6 use `-W 3` health pings and a two-consecutive-failure rule.
`experiments/jitter_diagnostic.sh` is the harness diagnostic behind the E4
probe-stall interpretation (not a protocol experiment); the E3 egress negative
control is under `experiments/results/e3/negative/`.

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
  `paper/figures/make_figures.py` — every number, table and figure in the paper
  is generated from the committed artefacts.

Headline Scenario A numbers (source arm, 1 h runs): at p = 30% independent,
13 erasures / 29,911 cycles (13/1,000 runs); p = 40%: 189/29,146; p = 50%:
1,088/27,901. Zero at p = 0/5/10 (0/30,000 cycles each). Burst at p = 30%:
β=5 s: 2/14,684; β=10: 66/14,509; β=20: 400/14,167; β=40: 1,213/13,534;
β=80: 1,820/12,728. The old v3 "per-stage" reading gives 0 up to 40% and
32/29,511 at 50%; the epoch reading gives 191/29,592 at 30% and 4,878/23,948 at
50% — both wrong, in opposite directions.

Scenario B (conditional 24 h budgets): paired crash at 1.00/h gives 1.83 h/day
of κ > 180 s, 2.52 h/day with both daemons stopped, 0.00 h/day stuck mismatch
and 0.01 h/day down (36 of 8,738 pair crashes land in the split-write window);
independent crash at 1.00/h gives 2.52 h/day down and 0.90 h/day in the
pending-outage state. Never-negotiated exposure is an input (persistent 5% /
25% nominal → 1.08 h / 6.00 h). Permanent RP-port block → 22.95 h/day down.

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

# 3) paper (pdflatex -> bibtex -> pdflatex x2); 18 pages
cd paper
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
cd ..

# 4) manifest (after any change; run from the repository root)
python tools/build_manifest.py
python tools/verify_manifest.py
```

Experiments E1–E6 are run on the lab VM; see `TESTING.md` and
`E:\vmware\说明.md`. `REPRO.md` is the full operational map, including the VM
commands, the ProVerif/Lean builds and the byte-reproducibility caveats.

## 7. Repository map

```text
paper/
  main.tex                  IEEEtran journal source (v8); sections/ inputs
  main.pdf                  built paper (18 pages)
  refs.bib                  27 verified entries (IEEEtran)
  sections/                 abstract, introduction, background, semantics,
                            experiments, simulation, discussion, related,
                            conclusion, appendix
  generated/numbers.tex     every number quoted in prose/captions
  tables/                   make_numbers.py, make_tables.py, tab_*.tex,
                            audit_v5.py (730 independent checks; 0 failures)
  figures/                  make_figures.py, refresh_timeline.pdf (in paper),
                            downgrade_paths.pdf (24 h view, artifact)
data/
  rp_model.py               source-faithful two-peer model
  sim_v4.py                 scenario drivers
  test_semantics.py         57 trajectory checks
  stats.py                  run-level statistics (self-test)
  scenario_a_{runs,cycles}.csv, scenario_b_runs.csv,
  sensitivity_v4_{runs,latency}.csv, sim_v4_summary.json
experiments/
  e1..e6, precheck.sh, analyze_results.py, jitter_diagnostic.sh
  results/{e1..e6}/         logs + telemetry
  results/summary.json      parsed experiment evidence
  results/e3/negative/      egress-drop negative control (EPERM at +126 s)
  results/jitter/           harness scheduling-stall diagnostic (E4 probes)
proverif/                   gen_model.py, rosenpass_refresh.pv, mutants/, out/
lean/                       Combiner.lean (129 lines), build.txt, README
tools/                      build_manifest.py, verify_manifest.py
claim_evidence.csv          claim -> evidence -> verification -> risk/gap
paper.spec.yaml             revision specification and claims
README.md, REPRO.md, TESTING.md
REVISION-RESPONSE-v8.md     point-by-point response to review.md
manifest.json               LF-normalised SHA-256 of every tracked file
```

## 8. Version pinning and limits

- Rosenpass v0.2.3, tag `v0.2.3`, commit `512fe426be9281366d92a910d391fe8ddd72bd10`
  (2026-08-03); paths in the paper are relative to `rosenpass/src/`.
- Linux 6.8 WireGuard source (`drivers/net/wireguard/`); the VM runs 6.8.0-155
  with `wireguard-tools` 1.0.20210914.
- The old v1–v3 simulation data (`sim_v2.py`, `sim_v3.py`, `refresh_v3.csv`, …)
  and the 2026-12-13 experiment logs are removed; git history retains them. No
  table or macro reads them.
- The paper is an anonymous submission draft: replace the author block for
  camera-ready.
- The source-analysis, ProVerif/Lean artefacts and first draft were produced
  with LLM assistance used as drafting and coding tools; the human authors are
  responsible for every claim, number and citation. See the Acknowledgment.
