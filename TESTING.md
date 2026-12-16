# Testing and running the experiments (v9)

This revision keeps the simulation outputs in `data/`, E1–E6 in
`experiments/results/`, and adds E7 in `experiments/results/e7/` (clean cycle,
four targeted first-packet drops, four burst runs (36.3 min each in the committed run)). The paper (16 pages)
and supplement build from them. No timing experiment is pending; the old
2026-12-13 logs were superseded and removed.

## 0. Prerequisites

- Host: Windows 11 with MiKTeX 25.12 and Python 3.14; the simulation, statistics
  and generators use only the standard library; figures need matplotlib/numpy.
- VM: `ubuntu-2404` at `lab@127.0.0.1:2222`, wrapper the local VM wrapper (run from
  Git Bash; the host sandbox must be off because it blocks loopback). The VM
  guide is the local VM wrapper. Check first:

```bash
bash /e/vmware/vm.sh doctor
bash /e/vmware/vm.sh ssh 'cat /proc/loadavg; pgrep -af "exchange-config"'
```

Expected: `sudo NOPASSWD`, `wireguard loaded`, `wg-tools 1.0.20210914`,
`rosenpass 0.2.3`, `iptables`, `netem ok`, empty netns, 0 daemons. If Rosenpass
is missing, reinstall per the local VM wrapper §5 (offline tarball in `~/dist/`).

## 1. Rules for timing runs

1. **Exclusive.** The VM is shared. Do not run two timing experiments at once;
   check load and that no `e[1-6]_` script or `exchange-config` is running.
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
| E7 | `e7_loss_relay.py`, `e7_long_launch.sh` | real daemons behind a logging UDP relay (fixed 0.5 s delay): clean two-handshake cycle, first-occurrence drop of each message type, and 4 parallel burst runs (36.3 min, p=30%, beta=80 s); packet, PSK and Verbose event logs | ~5 min + ~36 min committed (launcher default 80 min) | clean 1, targeted 4, long 4 |

Each script writes a human-readable `.log` (with a UTC timestamp, kernel, wg and
Rosenpass versions, loadavg, config, and event markers) and a per-poll or
per-trial CSV telemetry file. Only truncated SHA-256 PSK fingerprints are
recorded; no key material is written. E2, E3 and E6 use a **single-initiator**
configuration (one peer has no endpoint) to avoid simultaneous initiation; the
logs say so. E4 and E5 have no Rosenpass daemon; the daemon-log claim is E2/E3/E6
only. E3's egress-drop negative control is kept under
`experiments/results/e3/negative/`.

After all runs:

```powershell
python experiments/analyze_results.py
```

This parses the logs/CSV into `experiments/results/summary.json`; E7 is parsed
by `python experiments/analyze_e7.py` into `experiments/results/e7/summary.json`.
Both are inputs read by `paper/tables/make_numbers.py`. Verify: `e1.runs` has 3
entries, `e2` 2, `e3` 2, `e4.trials` 50, `e5` 400 per variant, `e6` 1; E7 has
clean/targeted/long sections. E7 scripts must be uploaded with `vm.sh put`
before running; collect `/tmp/e7-*` into `experiments/results/e7/`.

## 3. Simulation and statistics checks

```powershell
cd data
python test_semantics.py          # 57 checks, ALL PASS (scripted L=0 trajectories)
python sim_v4.py --smoke          # ~8 s sanity run into sim_v4_smoke/
python sim_v4.py                  # full run; writes committed CSVs/JSON
python stats.py --self-test       # 9/9
```

Expected: `test_semantics.py` exits 0; `sim_v4.py` prints the checks (no
transport keypair >180 s, paired frozen == one_stopped, five 24 h segments sum to
86,400 s, stuck mismatch <= total, no non-finite values); two full runs produce
byte-identical CSV files. The cycle CSV is intentionally reduced to the cells
the paper uses; `--all-cycles` produces the full per-cycle file. The summary JSON
differs between runs only in `elapsed_s`.

## 4. Paper and manifest

```powershell
cd paper
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
cd ..
python tools/build_manifest.py
python tools/verify_manifest.py   # expected: 0 failed
```

Expected: PDF 16 pages (hard limit 20), no unresolved references, no overfull
boxes. The supplement (`supplement/main.tex`) builds Tables S1–S4 with one
`pdflatex` pass. Check for stale strings before committing:

```powershell
Select-String -Path README.md,REPRO.md,TESTING.md,paper\sections\*.tex `
  -Pattern 'structurally unreachable|four experiments|No testbed|E3/E4 未运行|v7|25 页|Table IX'
```

Legitimate hits such as "the port becomes unreachable" or "reported ... rather
than called unreachable" are expected; the old claims (`four experiments`,
`No testbed`, `E3/E4 未运行`) are gone. `claim_evidence.csv` and
`paper.spec.yaml` are updated for v9; `manifest.json` is rebuilt last.

## 5. Deliverables checklist

- [x] `paper/main.tex` (IEEEtran journal, 16 pp) + `paper/main.pdf` + `supplement/main.pdf`
- [x] `paper/refs.bib` (verified entries, `% verified:` notes)
- [x] `data/rp_model.py`, `data/sim_v4.py`, `data/test_semantics.py`, `data/stats.py`
- [x] `data/scenario_a_{runs,cycles}.csv`, `scenario_b_runs.csv`,
      `sensitivity_v4_{runs,latency}.csv`, `sim_v4_summary.json`
- [x] `experiments/e1..e6`, `e7_loss_relay.py`, `e7_long_launch.sh`, `analyze_results.py`,
      `analyze_e7.py`, logs + telemetry + `summary.json`, `results/e7/`
- [x] `paper/generated/numbers.tex`, `paper/tables/tab_*.tex`,
      `paper/figures/{refresh_timeline,downgrade_paths}.pdf`
- [x] `README.md`, `REPRO.md`, `TESTING.md`, `claim_evidence.csv`, `paper.spec.yaml`,
      `REVISION-RESPONSE-v8.md`, `REVISION-RESPONSE-v9.md`
- [x] `lean/`, `proverif/` headers aligned with the paper; manifest rebuilt

## 6. Known traps (see also the local VM wrapper §7)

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
