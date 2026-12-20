# Fail-Closed but Unobserved

**Key-Refresh Agility and Lifecycle Observability in Hybrid WireGuard–Rosenpass VPNs**

Research paper and reproducible evidence package for IEEE Transactions on
Dependable and Secure Computing (TDSC). The submission draft is **16 pages**
(including references), with a **4-page supplement**.

- Paper: [`paper/main.pdf`](paper/main.pdf) — LaTeX source in [`paper/main.tex`](paper/main.tex)
- Supplement: [`supplement/main.pdf`](supplement/main.pdf) — source-evidence
  table (S1), Scenario-A/sensitivity tables (S2–S4), and Appendix A
- Reproduction map: [`REPRO.md`](REPRO.md) · Test log: [`TESTING.md`](TESTING.md)
- Claim–evidence map: [`claim_evidence.csv`](claim_evidence.csv)
- Evidence manifest: [`manifest.json`](manifest.json)

## What the paper studies

Post-quantum migration makes key rotation a runtime property: a deployed VPN
must replace key material on schedule, and an operator must be able to tell
when replacement stops. The paper studies **key-refresh agility** for WireGuard
with Rosenpass v0.2.3 at a pinned commit (`512fe426…`).

Three objects are separated:

1. the **Rosenpass output session key (OSK)** negotiated by the key daemon;
2. the **configured WireGuard PSK** written through `wg set`;
3. the **kernel transport keypair**, which WireGuard creates in its own
   handshakes and rejects at its own 180 s deadline.

The central question is: **what does this key lifecycle do to the data plane,
and can an operator tell from outside when freshness stops?**

## Main findings

- **Fail-closed acts on the PSK, not the data plane.** A successful erasure
  write replaces the PSK with a random value but does not invalidate the
  installed keypair. The tunnel keeps forwarding until the keypair reaches
  WireGuard's 180 s rejection deadline, so the outage arrives 0–180 s after the
  erasure decision (120.7–122.9 s after erasure in E2, 122.0–122.2 s in E3).
- **The composition age is not bounded by process liveness alone.** While both
  daemons stay alive, every write succeeds, is applied in per-writer issue
  order and within delay `D`, the composition age is bounded by `180 s + D`
  (P2; proof sketch in Section III-F). The bound does not hold once both
  daemons stop, when a restart leaves neither peer with a session (the
  **sessionless** state: no session, no erasure timer), or when writes fail or
  are overtaken (when both writes of a refresh fail, the old shared OSK stays
  until the next refresh; max `κ` 243.5 s at `f = 0.01` in the model baseline
  arm).
- **Retransmission is a two-stage machine, not a per-stage one.** Only
  `InitHello` and `InitConf` are stored for retransmission; `RespHello` and
  `EmptyData` are not. A lost `RespHello` is recovered by the next
  `InitHello` without resetting its backoff, while storing `InitConf` resets
  the retry index.
- **Built-in observability fails P4 and P5.** `output-key` exists only with an
  `outfile`, is printed before the write, and carries no timestamp or write
  result; `info!` needs `Verbose` and `RUST_LOG >= info` and has only an
  env_logger wall-clock prefix. Neither reports the composition age, and both
  are absent in the both-stopped and sessionless states. `wg show` can detect
  an unset/all-zero PSK but exposes no provenance, installation time or age.
- **An external monitor detects precursor states, not the age predicate
  itself.** E9 shows that a write-outcome patch records failed `wg set` calls
  and that an external monitor flags the both-stopped and sessionless precursor
  states after one grace period plus detection latency (10.3–10.6 s). The
  monitor is not a sound Definition 1(M) monitor for `κ > B2`: in E9's run it
  fires about 169 s before `κ > 180 s` (the old OSK was ~1 s old at the kill;
  generally the lead is 180 − (age at stop) − grace seconds) and produced a
  false `SESSIONLESS` alert in the failed-write run when `κ ≈ 12.8 s` (A was
  not sessionless: its handshake completed and its write failed). Its
  `since_change` field allows a continuously running monitor to estimate `κ`
  from the first-seen shared fingerprint within poll plus write delay, but only
  under provenance and cold-start assumptions; E9 did not exercise an age rule.
  P4 scores built-in surfaces only; such an external history-keeping monitor is
  discussed in Section VI-B, not scored.

## What this revision corrects (v11)

This is a post-review consistency revision of v10 (2026-12-19). The independent
review of v10 and the follow-up audit are reflected in the paper and artifacts:

- **E7 is not a matched two-sided rate test.** Real two-sided daemons initiate
  concurrently under loss while the model keeps one handshake in flight. E7's
  raw 145 B-completion boundaries contain 10 duplicate completions within
  0.98 s; merging completions within 10 s leaves **135 cycles** (131 closed +
  4 open tails), **18 erased cycles** (36 events) = **13.33%**
  (per-instance 3/33, 6/32, 4/36, 5/34; four-instance cluster bootstrap
  10.14–16.67%, 2,000 resamples, 25 distinct ratios, indicative only). Of the
  cleaned cycles, 41 attempted `InitHello` in both directions, 43 only A→B, 47
  only B→A, 4 none; **all 18 erased cycles lie in the bidirectional class,
  0/90 in single-direction cycles**. Daemon logs contain 307 protocol-error
  lines (116 Expected RespConf/got RespHello, 176 RespConf for a non-existent
  session, 15 RespHello for a non-existent session), from duplicate
  retransmissions and crossed handshakes. E7 validates retransmission order and
  the erasure path, not a rate.
- **E9's monitor is a precursor detector.** Its old shared-OSK age at the end of
  the both-stopped window is 211.1 s from write records (210.3 s first-seen by
  the monitor; the handshake-epoch proxy overstates it at 213.7 s).
- **Zero-cell statistics use one unit.** The exact per-run bound (0.30%/run)
  and per-cycle Wilson limit (0.0128%/cycle) are not divided as "23.4×";
  folded to the same unit they are 0.010%/cycle equivalent and 0.38%/run
  (1.28× the exact bound, slightly conservative).
- **P2 has an explicit proof sketch**, the single-initiator mechanism is stated
  precisely (B's `initiation_requested` latch), and the `info!` timestamp and
  biscuit wording are corrected.

## Experiments at a glance

All experiments run on one host in network namespaces with software WireGuard.
E1–E6 are interval/order experiments; E7–E9 add a userspace UDP relay and run
the real Rosenpass v0.2.3 binary.

| ID | Purpose | Headline observation |
| --- | --- | --- |
| E1 | Mismatched PSK write on one side | Outage at the keypair deadline (179.2–180.0 s after write), not at the write |
| E2 | Kill one daemon | Survivor erases at 174.2–174.4 s; tunnel stops 295.0–297.3 s after kill; 0 B logs |
| E3 | Block RP UDP port on ingress | Erase at 172.5–172.8 s; tunnel stops 294.5–295.0 s after block; 0 B logs |
| E4 | PSK write racing an in-flight WireGuard handshake | In-flight write costs one rekey timeout (6.73 s vs 1.42 s baseline; 10/10 extra retry) |
| E5 | Back-to-back `wg set` writes | Older value wins in 194/400 plain trials; 400/400 with a 50 ms delay |
| E6 | Stop both daemons | Tunnel forwards 480.4 s; PSKs unchanged; old OSK age 483.5 s; 0 B logs |
| E7 | Real daemon under logged packet loss | Clean/targeted validate two-stage order; long runs: 18/135 = 13.33% erased cycles (after 10 s completion merge), all in dual-initiation cycles; not a matched rate test |
| E8 | Restart into the sessionless state | Both restarted + 480 s block: tunnel forwards, old shared OSK ages, 0 B logs; release converges in 3.31 s; single restart does not erase in 480 s |
| E9 | External monitor + write-outcome patch | Precursor alerts at +10.3 s / +10.6 s; failed `wg set` recorded exit 1 and alerted in 0.33 s; false `SESSIONLESS` at +11.3 s in the failed-write run (`κ ≈ 12.8 s`, A's handshake completed and its write failed) |

## Repository layout

```text
paper/
  main.tex, main.pdf          TDSC two-column paper (16 pages)
  refs.bib                    29 cited references
  sections/                   abstract, introduction, background, semantics,
                              experiments, simulation, discussion, related,
                              conclusion
  generated/numbers.tex       every measured/derived number as a LaTeX macro
  tables/                     tab_*.tex + make_numbers.py, make_tables.py,
                              audit_v5.py; tab_sources.tex is supplementary
  figures/                    make_figures.py + PDF figures
supplement/
  main.tex, main.pdf          Tables S1–S4 + Appendix A (formal artefacts)
data/
  rp_model.py                 source-derived two-peer discrete-event model
  sim_v4.py                   Scenario A/B and sensitivity drivers
  run_single_initiator_control.py  single-initiator control arm
  test_semantics.py           60 scripted trajectory checks
  stats.py                    run-level statistics + self-test
  scenario_a_*.csv, scenario_b_runs.csv,
  sensitivity_v4_*.csv, sim_v4_summary.json,
  single_initiator_*.csv/json
experiments/
  e1_psk_swap.sh … e6_both_stop.sh, analyze_results.py
  e7_loss_relay.py, e7_long_launch.sh, analyze_e7.py
  e8_restart_sessionless.py, analyze_e8.py
  refmon.py, e9_refmon_demo.py, analyze_e9.py
  results/                    raw logs, telemetry and summaries for E1–E9
patches/
  rosenpass-v0.2.3-write-log.patch   post-write JSON record in output_key
  build_patched_rosenpass.sh         build/install instructions
proverif/                     query-sensitivity model, controls, transcripts
lean/                         Combiner.lean (129 lines, counting arithmetic)
tools/                        build_manifest.py, verify_manifest.py
claim_evidence.csv            claim → evidence → verification → risk/gap
paper.spec.yaml               revision specification and claims
manifest.json                 LF-normalised SHA-256 of every tracked file
REPRO.md, TESTING.md          reproduction and test documentation
README.md
```

## Reproduce

Prerequisites: Python 3.10+, `pdflatex`/`bibtex`, and the pinned Rosenpass
v0.2.3 source (`512fe426be9281366d92a910d391fe8ddd72bd10`) in
`../rosenpass-src` if you want to re-read or rebuild the patched binary. The
committed logs/telemetry are sufficient to regenerate every E7–E9 summary and
all paper numbers without a VM.

```bash
# 1) semantics and statistics self-tests
python data/test_semantics.py
python data/stats.py --self-test

# 2) E7/E8/E9 summaries from committed raw outputs (no VM needed)
python experiments/analyze_e7.py
python experiments/analyze_e8.py
python experiments/analyze_e9.py

# 3) numbers and tables (deterministic; 416 macros)
python paper/tables/make_numbers.py
python paper/tables/make_tables.py
python paper/tables/audit_v5.py

# 4) paper and supplement
cd paper
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
cd ../supplement
pdflatex -interaction=nonstopmode main.tex
cd ..

# 5) manifest (after any change)
python tools/build_manifest.py
python tools/verify_manifest.py
```

Full simulation (`data/sim_v4.py`, Scenario A/B) and E1–E9 VM runs are described
in [`REPRO.md`](REPRO.md) and [`TESTING.md`](TESTING.md). The current
`manifest.json` passes `501/501` entries; `test_semantics.py` passes 60/60
checks; `stats.py --self-test` passes 9/9.

## Evidence boundary

- **No deployed VPN is measured.** All experiments are single-host network
  namespaces with software WireGuard; E7–E9 use a userspace UDP relay with
  fixed 0.5 s delay. They establish event order and a handful of intervals, not
  a deployment distribution.
- **Simulation rates are model results.** The model assumes one in-flight
  handshake (simultaneous initiation suppressed), fixed latency, a pair-level
  WireGuard replay, and no data-plane loss or host reboot. Absolute rates are
  model-derived; E7 is not a matched rate check.
- **E7's long-run interval is discrete and indicative only.** Four instances,
  2,000 bootstrap resamples, 25 distinct resampled ratios.
- **E9 does not cover the healthy P2 domain.** It exercises a write-outcome
  patch and precursor alerts; it does not implement an age rule, provenance
  bit, or Definition 1(M) monitor for `κ > B2`.
- **Formal artefacts do not carry the claims.** ProVerif is a
  query-sensitivity check; Lean is finite counting arithmetic; the combiner is
  not proved IND-CCA (supplement Appendix A). The P2 proof sketch does not use
  either.

## Version history

- **v11 (2026-12-19, current):** post-review consistency revision of v10 — E7
  reframed as mechanism/order check with duplicate-completion merge and
  concurrency analysis; E9 reframed as precursor detector with false-alarm
  report and corrected shared-OSK ages; same-unit zero-cell statistics; P2
  proof sketch; single-initiator latch clarification; `info!`/biscuit wording;
  docs, claim map, spec and manifest aligned.
- **v10 (2026-12-18; M5-2 addendum 2026-12-19):** TDSC revision with
  single-initiator model arm, two-sided serial E7, E8 restart/sessionless
  experiment, E9 reference monitor + write-outcome patch; 16 pages.
- **v9 (2026-12-15):** sessionless P2, no-fallback P3, E7 real-binary logged
  loss, E1–E3 means removed, supplement split.
- **v8 (2026-12-14):** source-faithful rebuild, E1–E6 rerun, TDSC 18-page
  paper.

Point-by-point responses: [`REVISION-RESPONSE-v10.md`](REVISION-RESPONSE-v10.md)
(historical; see top note about v11 corrections),
[`REVISION-RESPONSE-v9.md`](REVISION-RESPONSE-v9.md),
[`REVISION-RESPONSE-v8.md`](REVISION-RESPONSE-v8.md).

## Version pinning

- Rosenpass v0.2.3, tag `v0.2.3`, commit
  `512fe426be9281366d92a910d391fe8ddd72bd10` (2026-08-03); source paths in the
  paper are relative to `rosenpass/src/`.
- Linux 6.8 WireGuard (VM: 6.8.0-155), `wireguard-tools` 1.0.20210914.
- E9 additionally uses a write-log patch built from the same commit
  (`patches/rosenpass-v0.2.3-write-log.patch`); the release binary is unchanged
  for E1–E8.

## Note on AI assistance

The source analysis, ProVerif/Lean artefacts, simulation/experiment code and
first draft were produced with large language models used as drafting and
coding tools. AI systems are not authors; the human authors are responsible for
every claim, number and citation.
