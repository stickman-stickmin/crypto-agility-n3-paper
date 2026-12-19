# Experiments E1–E9

Raw evidence for the single-host experiment section of the paper. Everything
here is measured on one Linux host (one VM, two network namespaces joined by a
veth pair, one WireGuard interface per namespace; E7–E9 add a third relay
namespace); it is **not** a two-host or deployment measurement. The environment is recorded at the top of every log and
again in `results/summary.json` (`_meta.environment`).

## Layout

| Path | What it is |
| --- | --- |
| `e1_psk_swap.sh` | E1: write a mismatched PSK to one side; both-end telemetry until the tunnel stops at the keypair rejection deadline; restore and time recovery. 3 runs. |
| `e2_kill_one.sh` | E2: `SIGKILL` one Rosenpass daemon; survivor erases, tunnel forwards while the PSKs disagree, then stops at the keypair deadline. 2 runs. |
| `e3_block_port.sh` | E3: ingress-only DROP of the Rosenpass UDP port in both namespaces; both daemons stay alive, both erase to different values, outage one keypair later, recovery after unblocking. 2 runs. |
| `e3_negative_egress.sh` | Optional negative control for E3: DROP on OUTPUT makes `sendto` return EPERM and the initiator exits; kept to show why E3 drops on ingress only. 1 run. |
| `e4_psk_race.sh` | E4: PSK write racing an in-flight WireGuard handshake under `tc netem` (700 ms each way). 2 directions x {baseline, pre +0.2 s, inflight +0.9 s, post +2.3 s}; 50 trials, shuffled order, both-end handshakes + ping checks. |
| `e5_wgset_order.sh` | E5: two back-to-back `wg set ... preshared-key /dev/stdin` writes on one peer; read-back after both children exit. 400 trials per variant (`plain`, `delayed` 50 ms, `delayed200` 200 ms) in 4 interleaved blocks of 100. |
| `e6_both_stop.sh` | E6: wait for a normal PSK refresh, then `SIGKILL` both daemons; observe 480 s (tunnel forwarding, PSK unchanged, WG rekeying under the same OSK, OSK age > 180 s, daemon logs 0 bytes). 1 run. |
| `e7_loss_relay.py` | E7/E8: real Rosenpass 0.2.3 daemons behind a logging userspace UDP relay (`clean`, `targeted`, `indep`, `burst`, `block` modes); two-sided configuration by default (both peers have an endpoint; startup stagger via the relay), `--single-initiator` for the legacy one-sided config. Records packets, PSK/handshake telemetry and Verbose daemon events. |
| `e7_long_launch.sh` | Launches E7 burst instances **serially** inside the VM (default 4 x 4800 s, p=30%, beta=80 s, distinct seeds), one at a time; optional 4th argument START resumes from instance START, and each finished instance is copied to `/root/e7-out` (persistent across VM reboots; `/tmp` is cleared on boot). |
| `e8_restart_sessionless.py` | E8: (a) both daemons SIGKILLed and restarted together while the relay drops all RP datagrams for 480 s, then released; (b) both stopped, only A restarted, B dead. Default verbosity, no outfile. |
| `refmon.py` | E9 external reference monitor (separate process): polls `wg show` PSK fingerprints and handshake epochs plus daemon PIDs per namespace every 0.5 s, tracks the last shared OSK and PID generations, raises BOTH_STOPPED / SESSIONLESS / PSK_MISMATCH / WRITE_FAILED alerts with grace periods, and tails the patched write-outcome log. Outputs `refmon_{samples,alerts,writes}.csv`, `refmon.log`, `refmon_meta.json`. |
| `e9_refmon_demo.py` | E9: same topology/relay as E8 with the patched `rosenpass-patched` binary (`ROSENPASS_WRITE_LOG` set) and `refmon.py` running alongside; scenarios `both_stop` (210 s, both daemons killed), `sessionless` (210 s, only A restarted, B dead) and `writefail` (12 s, `wg0` deleted in A before restart). Default `Quiet` verbosity, no outfile, two-sided. |
| `analyze_e7.py` | Parses `results/e7/` (clean/rep*, targeted/<Msg>/rep*, long/inst*) into `results/e7/summary.json`. |
| `analyze_e8.py` | Parses `results/e8/` (restart_blocked, single_restart) into `results/e8/summary.json`. |
| `analyze_e9.py` | Parses `results/e9/` (both_stop, sessionless, writefail) into `results/e9/summary.json` (alert delays, old-OSK ages, ping polls, log bytes, write records, baseline checks). |
| `jitter_diagnostic.sh` | Harness diagnostic (not a protocol experiment): measures the VM's `sleep` overshoot and ping stalls that explain E4's late post-offset writes and transient probe losses. One run; no root needed. |
| `precheck.sh` | Prerequisite check (kernel WireGuard, root, `ip`/`wg`/`ping`/`awk`/`sha256sum`/`tc`/`iptables`/`rosenpass`, netns/veth/netem/iptables inside a namespace, leftover netns/daemons, load) + wall-clock estimate. |
| `analyze_results.py` | Parses the raw `.log`/`.csv` files under `results/<eN>/` into `results/summary.json` and cross-checks the CSV-derived intervals against the scripts' `RUN_SUMMARY` lines. No value is hand-typed. |
| `results/e1/` ... `results/e6/` | Raw evidence: human-readable `.log` (environment header, event timestamps, `RUN_SUMMARY` lines, VERDICT) and per-poll/per-trial `.csv` telemetry (timestamps, latest-handshake epochs, 16-hex PSK fingerprints, ping/reachability, event markers). No key material. |
| `results/e3/negative/` | Negative-control log/CSV for `e3_negative_egress.sh`: the initiator exits with EPERM at +126.1 s, the responder erases at +177.2 s, down at +296.5 s, no recovery. |
| `results/jitter/` | Harness-diagnostic log/CSV for `jitter_diagnostic.sh` (sleep overshoot / ping-stall evidence behind E4's probe losses; not protocol evidence). |
| `results/summary.json` | Machine-readable summary generated by `analyze_results.py` (per-run/per-trial values, aggregates, definitions, checks, deviations). |
| `results/e7/` | E7 raw outputs: `clean/rep0..2`, `targeted/{InitHello,RespHello,InitConf,EmptyData}/rep0..4`, `long/inst0..3` (four serial 80-min two-sided runs, load/steal logged), parsed by `analyze_e7.py` into `results/e7/summary.json`. |
| `results/e8/` | E8 raw outputs: `restart_blocked/` (scenario a) and `single_restart/` (scenario b), parsed by `analyze_e8.py` into `results/e8/summary.json`. |
| `results/e9/` | E9 raw outputs: `both_stop/`, `sessionless/`, `writefail/` (each with `refmon/`, `a_writes.jsonl`, `b_writes.jsonl`, packet/PSK/ping telemetry) parsed by `analyze_e9.py` into `results/e9/summary.json`. |
| `results/legacy/` | The superseded 2026-12-13 logs (v4 scripts). Kept for reference only; not used as evidence. |

## Running on the lab VM

From Git Bash on the host (VM is shared: run timing experiments **exclusively**;
check `doctor`, netns empty and daemons 0 first). `<VM_WRAPPER>` is your local
lab VM wrapper (a local rerun tool only; it is not needed to recompute any
committed number from the artefacts):

```bash
bash <VM_WRAPPER> doctor
bash <VM_WRAPPER> ssh 'cat /proc/loadavg; ip netns list; pgrep -af exchange-config || true'

# E5 (~3-5 min), then E4 (~6-10 min), then E1/E2/E3/E6 (~10-13 min each)
VM_TIMEOUT=480  bash <VM_WRAPPER> run <REPO>/experiments/e5_wgset_order.sh /tmp/e5-out
VM_TIMEOUT=700  bash <VM_WRAPPER> run <REPO>/experiments/e4_psk_race.sh    /tmp/e4-out
VM_TIMEOUT=1200 bash <VM_WRAPPER> run <REPO>/experiments/e1_psk_swap.sh    /tmp/e1-out
VM_TIMEOUT=900  bash <VM_WRAPPER> run <REPO>/experiments/e2_kill_one.sh    /tmp/e2-out
VM_TIMEOUT=900  bash <VM_WRAPPER> run <REPO>/experiments/e3_block_port.sh  /tmp/e3-out
VM_TIMEOUT=1000 bash <VM_WRAPPER> run <REPO>/experiments/e6_both_stop.sh   /tmp/e6-out
VM_TIMEOUT=600  bash <VM_WRAPPER> run <REPO>/experiments/e3_negative_egress.sh /tmp/e3-neg-out
VM_TIMEOUT=120  bash <VM_WRAPPER> run <REPO>/experiments/jitter_diagnostic.sh /tmp/jitter-out
```

The scripts write logs/CSV as root (mode 600, since they run under `sudo`), so
tar the `.log`/`.csv` as root and fetch the archive (never fetch `work/`, which
holds ephemeral test keys):

```bash
bash <VM_WRAPPER> sudo 'tar -C /tmp/e5-out -czf /tmp/e5-out-fetch.tgz e5_20261214T141819Z.log e5_20261214T141819Z.csv'
bash <VM_WRAPPER> sudo 'chmod 644 /tmp/e5-out-fetch.tgz'
bash <VM_WRAPPER> get /tmp/e5-out-fetch.tgz <REPO>/experiments/results/e5/fetch.tgz
cd <REPO>/experiments/results/e5 && tar -xzf fetch.tgz && rm fetch.tgz
```

(Use a fresh remote archive name each time: `/tmp` is sticky and root cannot
overwrite a lab-owned file there because of `fs.protected_regular`.)

Regenerate the summaries from the committed raw files:
`python3 experiments/analyze_results.py`, `python3 experiments/analyze_e7.py`,
`python3 experiments/analyze_e8.py`, `python3 experiments/analyze_e9.py`.

E9 needs the patched binary, built once from a v0.2.3 checkout with
`patches/build_patched_rosenpass.sh` and installed as
`/usr/local/bin/rosenpass-patched`; then upload `refmon.py`,
`e9_refmon_demo.py` and `e7_loss_relay.py` to `/tmp/` and run the three
scenarios (about 8 min total), collecting `/root/e9-out/*` into
`results/e9/`.

## Configuration disclosures (also in each log)

- **E1, E4, E5** run no Rosenpass daemon; they manipulate WireGuard / `wg set`
  directly. Only E2, E3, E6, E8 and E9 can speak to the daemon-log claim.
- **E2, E3, E6** use a **single-initiator** Rosenpass configuration: B has no
  initial endpoint. The missing endpoint alone would not lock B out (after an
  exchange `current_endpoint` is learned for both roles), but B's startup
  initiation request sets `initiation_requested`, cleared only by
  `InitiatorHandshake::insert`, so B never sends `InitHello`; only A initiates
  and this avoids simultaneous initiation. They run the daemons at
  `verbosity = "Quiet"` (the default emitted by `rosenpass gen-config`) with no
  outfile and no `exchange_command` override.
- **E7** runs the real daemons at `Verbose` with `RUST_LOG=info` as
  instrumentation (not the default-verbosity claim) and uses the **two-sided**
  configuration (both peers have endpoints). The relay drops B->A `InitHello`
  until the first shared OSK is observed (startup stagger), so only the first
  handshake is single-initiated; thereafter both peers can initiate and do so
  concurrently under loss, a path the model suppresses. Clean, targeted and
  long runs are two-sided; `--single-initiator` keeps the legacy one-sided mode.
- **E8** uses the two-sided configuration, default `Quiet` verbosity, no
  `outfile`. In scenario (a) both daemons are SIGKILLed and restarted together
  while the relay drops all RP datagrams for 480 s, so both sessionless peers
  initiate at once after release; in (b) both are stopped and only A restarted.
- **E9** uses the two-sided configuration, default `Quiet` verbosity, no
  `outfile`, and the **patched** v0.2.3 binary (`patches/rosenpass-v0.2.3-write-log.patch`)
  with `ROSENPASS_WRITE_LOG` set for both daemons: every completed `wg set`
  appends `{t, peer, reason, dev, exit_code}` to the side's write log. The
  monitor `refmon.py` runs as a separate process, polling every 0.5 s with
  stop/restart grace 10 s and mismatch grace 5 s. One run per scenario.
- **E1, E2, E3, E6** force a fresh WireGuard handshake under the shared OSK
  before the timed phase, so the installed keypair is PSK-protected.
- **E4** writes the same new PSK to both ends in every write trial; a write to
  one end alone is a mismatch, not a race. Its in-flight window is manufactured
  with `tc netem` 700 ms each way (~1.4 s RTT); it bounds the cost of a lost
  handshake, not how often such a window occurs. The first script version's
  `mid-pre`/`mid-win` labels were replaced by `pre`/`inflight`/`post` at
  +0.2/+0.9/+2.3 s.
- **E5** is a micro-benchmark of two overlapping `wg set` calls on one peer, not
  a rate for real rotations. The plain variant is not a floor and not a
  maximally overlapping schedule.
- **E3 negative control** (`e3_negative_egress.sh`) drops the RP port on OUTPUT;
  on this kernel `sendto` then returns EPERM and the initiator exits, so the run
  measures the trigger (a fatal send error), not a blocked port. It is kept
  only to show why E3 drops on ingress only.
- **`jitter_diagnostic.sh`** is a harness diagnostic (sequential `sleep 2.3`
  overshoots, a 20 ms loop, staggered children) run once on the idle guest; it
  supports the interpretation of E4's strict-timeout ping losses and
  post-offset write delays and is not protocol evidence.
- Health pings: E4 uses `-W 2` at ~1.4 s RTT (strict; see `_meta.notes` on VM
  scheduling jitter and the resulting transient ping losses). E1/E2/E3/E6 use
  `-W 3` at sub-millisecond veth RTT and count an outage only after two
  consecutive failed probes, with a transient-failure reset.
- Stops are bracketed: the reported outage/down time is the launch time of the
  first failed probe; the last successful probe and the confirming probe are
  also recorded. Latest-handshake epochs are integer seconds, so
  `last_hs_to_down_s` carries a +-1 s quantisation.

## What cannot be concluded

One host, two namespaces, one pinned Rosenpass release, four vCPUs. There is no
deployed or two-host measurement and no channel-loss measurement here; E4's
window is manufactured, E2/E3 are single-crash runs without scheduled restarts,
E5 gives no real-rotation frequency, and E6 is one frozen window. Intervals in
E1/E2/E3/E6 are single observations per run (n=3/2/2/1); E5's trial-level Wilson
intervals should be read with its block-to-block spread. The full limitations and deviations are in
`results/summary.json` (`_meta.deviations`, `_meta.notes`) and in the paper's
Limitations section. E7 adds a userspace relay (fixed 0.5 s delay, two-sided
configuration with startup stagger, Verbose instrumentation), four serial long
burst runs and five repeats per targeted loss position; it checks retransmission
order and the erasure path, and shows concurrent initiation under loss (every
erased cycle lies in a dual-initiation cycle), so it is not a matched model rate
or a deployment erasure rate. E8 is one run per scenario (state reachability,
not a rate) and does not bound timing-dependent crossed exchanges after a
simultaneous restart. E9 is one run per scenario: the alert delays include the
0.5 s poll and the grace periods; the monitor is a precursor detector, not a
Definition 1(M) monitor for kappa>B2, and its failed-write run also produced a
false SESSIONLESS alert (A had no `wg0`). It reads PSK fingerprints, handshake
epochs and daemon PIDs; it keeps `since_change` (first-seen time of the current
shared fingerprint), so a continuously running instance could estimate kappa
within poll+D under provenance and cold-start assumptions, but E9 did not
exercise an age rule. The write-outcome patch records completed `wg set` calls
only, and records nothing in the both-stopped and sessionless windows because
no daemon is running to write them.
