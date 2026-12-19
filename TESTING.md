# Testing and running the experiments (v10)

This revision keeps the simulation outputs in `data/`, E1–E6 in
`experiments/results/`, E7 in `experiments/results/e7/` (clean repeats,
five repeats per targeted first-packet drop, four serial 80-min two-sided burst
runs with load/steal logging), E8 in `experiments/results/e8/` (restart and
sessionless state), and E9 in `experiments/results/e9/` (reference-monitor and
write-outcome-patch demonstration, using a patched build of v0.2.3 from
`patches/`). The paper (16 pages) and supplement build from them. No timing
experiment is pending; the old 2026-12-13 logs were superseded and removed.

## 0. Prerequisites

- Host: Windows 11 with MiKTeX 25.12 and Python 3.14; the simulation, statistics
  and generators use only the standard library; figures need matplotlib/numpy.
- VM: `ubuntu-2404` at `lab@127.0.0.1:2222`; use your local lab VM wrapper
  `<VM_WRAPPER>` from Git Bash (the host sandbox must be off because it blocks
  loopback). The wrapper is a local rerun tool only: it is not needed to
  recompute any committed number from the artefacts. Check first:

```bash
bash <VM_WRAPPER> doctor
bash <VM_WRAPPER> ssh 'cat /proc/loadavg; pgrep -af "exchange-config"'
```

Expected: `sudo NOPASSWD`, `wireguard loaded`, `wg-tools 1.0.20210914`,
`rosenpass 0.2.3`, `iptables`, `netem ok`, empty netns, 0 daemons. If Rosenpass
is missing, reinstall per the wrapper guide §5 (offline tarball in `~/dist/`).
E9 also needs `/usr/local/bin/rosenpass-patched`, built from a v0.2.3 checkout
with `patches/build_patched_rosenpass.sh` (build prerequisites: `build-essential
cmake pkg-config libssl-dev libsodium-dev` and a Rust toolchain; on the lab VM
Rust was installed from rsproxy.cn and cargo used the sparse mirror
`https://rsproxy.cn/index/`, with `BINDGEN_EXTRA_CLANG_ARGS` pointing at gcc's
include directory). The release binary is used by E1–E8 and stays untouched.

## 1. Rules for timing runs

1. **Exclusive.** The VM is shared. Do not run two timing experiments at once;
   check load and that no `e[1-9]_` script or `exchange-config` is running.
2. **No snapshots/savestate while running.** WireGuard and Rosenpass use the
   monotonic clock; restoring a snapshot stretches time and invalidates every
   "seconds after" interval. Either power off for a snapshot or wait.
3. **Clean up.** Each script deletes its own netns/veth at exit and at start.
   If a run is killed, remove leftovers (`ip netns del ...`, `pkill -9 -f
   'rosenpass exchange-config'`) before the next run. Scripts use `e1-`, `e2-`,
   ... prefixed names.
4. **Non-interactive.** Scripts use `timeout`, `sudo -n`, and no prompts;
   `vm.sh run` uploads and runs with `VM_TIMEOUT` (default 900 s; E2/E3 need
   ~600 s, E6 ~1000 s).
5. Collect the output before the next run: `tar` the outdir inside the VM and
   `vm.sh get` it, then extract under `experiments/results/<eN>/`.

## 2. Experiments

| id | script | what it measures | ~wall time | repeats |
| --- | --- | --- | --- | --- |
| E1 | `e1_psk_swap.sh` | write a PSK one side does not share; both-end handshake ages/PSK fingerprints; first stop; recovery on restoring shared PSK | 3.3 min/run | 3 |
| E2 | `e2_kill_one.sh` | `SIGKILL` one daemon; survivor erases; both-end PSK fingerprints; outage at keypair rejection; log bytes | 5–6 min/run | 2 |
| E3 | `e3_block_port.sh` | drop RP UDP/9999 on **ingress** in both namespaces; erasure, mismatch, outage, last handshake; unblock; recovery; log bytes | 5–6 min/run | 2 |
| E4 | `e4_psk_race.sh` | PSK write at pre/inflight/post offsets in both initiation directions; both-end handshakes; 3-ping probes; final tunnel check | 7–8 min | 2 directions × {baseline 10, pre 5, inflight 5, post 5} = 50 trials |
| E5 | `e5_wgset_order.sh` | two back-to-back `wg set ... preshared-key /dev/stdin` writes: plain, first delayed 50 ms, first delayed 200 ms; read-back | 5–6 min | 4 blocks × 100 trials × 3 variants = 1,200 |
| E6 | `e6_both_stop.sh` | kill both daemons after a refresh; 480 s observation: ping, both PSKs, both handshake epochs; pre-kill refresh log | 10–11 min | 1 |
| E7 | `e7_loss_relay.py`, `e7_long_launch.sh` | real daemons behind a logging UDP relay (fixed 0.5 s delay), two-sided configuration: clean two-handshake cycle (3 runs), first-occurrence drop of each message type (5 runs each), four serial 80-min burst runs (p=30%, beta=80 s, load/steal logged); launcher's 4th argument resumes from instance START and copies each finished instance to `/root/e7-out` (persistent; `/tmp` is cleared on VM boot) | ~2 min clean, ~2 min targeted, 4 × 80 min serial long | clean 3, targeted 20, long 4 |
| E8 | `e8_restart_sessionless.py` | (a) both daemons restarted together while the relay drops all RP datagrams for 480 s, then released (simultaneous initiation); (b) both stopped, only A restarted, B dead (sessionless survivor) | ~13 min per scenario | 1 per scenario |
| E9 | `refmon.py`, `e9_refmon_demo.py` (needs `rosenpass-patched`) | external monitor (0.5 s poll of PSK fingerprints, handshake epochs, daemon PIDs) + patched `wg set` outcome log: both daemons stopped (210 s); single restart with B dead (210 s); `wg0` deleted then A restarted (12 s) | ~3.7 min both_stop, ~3.7 min sessionless, ~20 s writefail | 1 per scenario |

Each script writes a human-readable `.log` (with a UTC timestamp, kernel, wg and
Rosenpass versions, loadavg, config, and event markers) and a per-poll or
per-trial CSV telemetry file. Only truncated SHA-256 PSK fingerprints are
recorded; no key material is written. E2, E3 and E6 use a **single-initiator**
configuration (one peer has no endpoint) to avoid simultaneous initiation;
E7–E9 use the **two-sided** configuration (both peers have endpoints), with a
startup stagger in E7 and a deliberate simultaneous restart in E8(a). E4 and E5
have no Rosenpass daemon; the daemon-log claim is E2/E3/E6/E8/E9 only. E3's
egress-drop negative control is kept under `experiments/results/e3/negative/`.

After all runs:

```bash
python experiments/analyze_results.py
python experiments/analyze_e7.py
python experiments/analyze_e8.py
python experiments/analyze_e9.py
```

These parse the logs/CSV into `experiments/results/summary.json`,
`experiments/results/e7/summary.json`, `experiments/results/e8/summary.json`
and `experiments/results/e9/summary.json`. All four are inputs read by
`paper/tables/make_numbers.py`. Verify: `e1.runs` has 3 entries, `e2` 2, `e3`
2, `e4.trials` 50, `e5` 400 per variant, `e6` 1; E7 has `clean` (3 runs),
`targeted` (5 runs per type) and `long` (4 instances); E8 has `a` and `b`; E9
has `both_stop`, `sessionless`, `writefail` (each `present: true`, baseline
writes exit 0, BOTH_STOPPED/SESSIONLESS/WRITE_FAILED alerts present). E7/E8/E9
scripts must be uploaded with `vm.sh put` before running; collect `/tmp/e7-*`,
`/tmp/e8-*` and `/root/e9-out/*` into `experiments/results/e7/`,
`experiments/results/e8/` and `experiments/results/e9/`.

## 3. Simulation and statistics checks

```bash
cd data
python test_semantics.py          # 60 checks, ALL PASS (scripted L=0 trajectories)
python run_single_initiator_control.py   # matched single-initiator model arm (~3 min)
python sim_v4.py --smoke          # ~8 s sanity run into sim_v4_smoke/
python sim_v4.py                  # full run; writes committed CSVs/JSON
python stats.py --self-test       # 9/9
```

Expected: `test_semantics.py` exits 0; `run_single_initiator_control.py` writes
`single_initiator_{runs,cycles}.csv` and `single_initiator_summary.json`;
`sim_v4.py` prints the checks (no transport keypair >180 s, paired frozen ==
one_stopped, five 24 h segments sum to 86,400 s, stuck mismatch <= total, no
non-finite values); two full runs produce byte-identical CSV files. The cycle
CSV is intentionally reduced to the cells the paper uses; `--all-cycles`
produces the full per-cycle file. The summary JSON differs between runs only in
`elapsed_s`.

## 4. Paper and manifest

```bash
cd paper
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
cd ..
python tools/build_manifest.py
python tools/verify_manifest.py   # expected: 0 failed
```

Expected: PDF 16 pages (fixed limit 16), no unresolved references, no overfull
boxes (one 1.3 pt overfull vbox warning on the last page is harmless). The supplement (`supplement/main.tex`) builds Tables S1–S4 plus
supplementary Appendix A (formal artefacts) with one `pdflatex` pass. Check for
stale strings before committing:

```bash
grep -rnE 'structurally unreachable|four experiments|No testbed|v7|25 页|Table IX|14\.55|Wilson 7\.56|parallel burst|All six|E1--E7' \
  README.md REPRO.md TESTING.md paper/sections/*.tex
```

`claim_evidence.csv` and `paper.spec.yaml` are updated for v10;
`manifest.json` is rebuilt last.

## 5. Deliverables checklist

- [x] `paper/main.tex` (IEEEtran journal, 16 pp) + `paper/main.pdf` + `supplement/main.pdf`
- [x] `paper/refs.bib` (verified entries, `% verified:` notes)
- [x] `data/rp_model.py`, `data/sim_v4.py`, `data/run_single_initiator_control.py`,
      `data/test_semantics.py`, `data/stats.py`
- [x] `data/scenario_a_{runs,cycles}.csv`, `scenario_b_runs.csv`,
      `sensitivity_v4_{runs,latency}.csv`, `sim_v4_summary.json`,
      `single_initiator_{runs,cycles}.csv`, `single_initiator_summary.json`
- [x] `experiments/e1..e6`, `e7_loss_relay.py`, `e7_long_launch.sh`,
      `e8_restart_sessionless.py`, `refmon.py`, `e9_refmon_demo.py`,
      `analyze_results.py`, `analyze_e7.py`, `analyze_e8.py`, `analyze_e9.py`,
      logs + telemetry + `summary.json`, `results/e7/`, `results/e8/`, `results/e9/`
- [x] `patches/rosenpass-v0.2.3-write-log.patch`, `patches/build_patched_rosenpass.sh`
- [x] `paper/generated/numbers.tex`, `paper/tables/tab_*.tex`,
      `paper/figures/{refresh_timeline,downgrade_paths}.pdf`
- [x] `README.md`, `REPRO.md`, `TESTING.md`, `claim_evidence.csv`, `paper.spec.yaml`,
      `REVISION-RESPONSE-v8.md`, `REVISION-RESPONSE-v9.md`, `REVISION-RESPONSE-v10.md`
- [x] `lean/`, `proverif/` headers aligned with the paper; manifest rebuilt

## 6. Known traps (see also the wrapper guide §7)

- `wg set` does not install routes; add routes after the interface is up.
- `listen-port` is an interface setting and must precede `peer`.
- Wait for the first handshake by polling `latest-handshakes`; a fixed `sleep 2`
  misjudges.
- Dropping RP's port on **egress** makes `sendto` return `EPERM`, which
  Rosenpass treats as fatal; E3 drops on ingress only.
- For the E4 race, write the same value to **both** ends; a one-sided write is a
  mismatch, not a race.
- A short 3-ping window immediately after a forced re-initiation can lose probes
  even in the baseline; E4 reports these separately and does not claim "no
  half-open state" from them.
- Do not suspend/savestate the VM while a long run is in progress; the guest
  clock jumps and the load/steal series gets a gap (a suspended E7 run must be
  repeated).
- E9 needs the patched binary (`/usr/local/bin/rosenpass-patched`); without it
  `e9_refmon_demo.py` fails at daemon start, and without `ROSENPASS_WRITE_LOG`
  the write-outcome records are not written (the release binary ignores the
  variable). If a run dir is reused, old `a_writes.jsonl`/`b_writes.jsonl` are
  removed by the script before the baseline.
- On the lab VM the Rust build needs `BINDGEN_EXTRA_CLANG_ARGS="-I$(gcc
  -print-file-name=include)"`, otherwise `oqs-sys` fails in bindgen with
  `'limits.h' file not found`.
