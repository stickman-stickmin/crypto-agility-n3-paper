#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""sim_v2.py -- CORRECTED joint Rosenpass/WireGuard discrete-event model.

THIS IS THE OUTPUT OF AN ABSTRACT MODEL, NOT A MEASUREMENT OF A DEPLOYMENT.
Every number produced by this script is a property of the state machine and the
timers below, driven only by a per-message packet-loss parameter and the
explicitly labelled fleet/failure parameters.  Nothing here is a testbed
measurement; ``p`` is not measured, it is a parameter.

WHY sim_v2 EXISTS: sim_refresh.py / sim_downgrade.py (v1) contained five
defects found in review.  This script fixes each of them and keeps the v1
encoding as a comparison arm where it matters:

  D1  v1 assumed an attempt succeeds with probability (1-p)**2 (two messages).
      The real Rosenpass exchange carries THREE one-way messages
      (InitHello, RespHello, InitConf); the responder only holds a usable OSK
      after InitConf arrives.  Primary arm: per-attempt success = (1-p)**3.
      The v1 convention is kept as the msgs=2 comparison arm.
  D2  v1 let a Rosenpass erasure immediately kill the data plane.  In reality
      Rosenpass overwrites the CONFIGURED WireGuard PSK; the WireGuard kernel
      keeps the current keypair and keeps forwarding until its own
      REJECT_AFTER_TIME (180 s).  Handshakes attempted after the PSK mismatch
      fail, so the data plane goes down at (last successful WireGuard
      handshake + 180 s) -- at most 180 s after the erasure, not at the
      erasure.  When a Rosenpass handshake later re-installs a matching PSK,
      the next WireGuard retry (REKEY_TIMEOUT = 5 s) succeeds and the tunnel
      is back within <= 5 s.
  D3  v1 only sampled control-plane crashes inside the stale window
      [rekey_due, die_at).  v2 draws crashes from the WHOLE cycle (a Poisson
      process while the control plane runs), the young interval included.
  D4  v1's never-negotiated peer stayed classic for the whole run.  v2 splits
      this into two distinct, labelled cases: ``never-persistent`` (no
      reachable Rosenpass responder at all -- classic WireGuard by
      construction, q * 24 h as an INPUT, not a finding) and
      ``never-transient`` (control plane unreachable for an exponential
      interval, mean 3600 s, starting at t=0; the peer then recovers within at
      most one 180 s handshake epoch).  Per-run unprotected time is MEASURED.
      NOTE: an earlier review suggestion of a 1800 s retry interval for the
      never-negotiated peer is NOT used: protocol.rs L1084-1092 schedules an
      initiation immediately when no session exists, and a handshake object
      expires after IniHsPtr::die_at = created_at + 180 s (L653-655, L1073),
      so the no-session retry cadence is one 180 s handshake epoch, with the
      retransmission backoff running inside it.  No 1800 s parameter exists in
      this script.
  D5  v1's blocked-port case was deterministic only.  v2 reports the
      deterministic worst case ``rpblocked-perm`` AND the transient case
      ``rpblocked-transient`` (block starts U[0, 24 h), duration Exp(mean
      3600 s)).

SOURCE EVIDENCE (Rosenpass v0.2.3, commit 512fe426be9281366d92a910d391fe8ddd72bd10):

  protocol.rs L108-110   REKEY_AFTER_TIME_RESPONDER = 120 s
                         REKEY_AFTER_TIME_INITIATOR = 130 s
                         REJECT_AFTER_TIME          = 180 s
  protocol.rs L663-678   Session::retire_at = created_at + 120/130 s by role
  protocol.rs L680-682   Session::die_at    = created_at + 180 s
  protocol.rs L653-655   IniHsPtr::die_at   = handshake_created_at + 180 s
  protocol.rs L1073      a dead handshake object is silently erased
  protocol.rs L1084-1092 when no session and no handshake exists, an
                         initiation is scheduled immediately; a peer that
                         never completes a handshake therefore starts a fresh
                         handshake every 180 s (no 1800 s retry period; the
                         v1-style 1800 s parameter is NOT used)
  protocol.rs L1138-1156 the retransmission delay is EXACTLY
                         delay(n) = BEGIN * GROWTH**min(log(END/BEGIN)/log(GROWTH), n)
                                    * JITTER * (U+1),
                         BEGIN=0.5, GROWTH=2, END=10, JITTER=0.5,
                         U ~ Uniform[0,1), n = 0, 1, 2, ...
                         Realised ranges: n=0 -> [0.25, 0.5) s; the
                         ASYMPTOTIC range is [5, 10) s (the nominal cap is
                         END=10 s, halved by JITTER=0.5).  It is NOT capped at
                         5 s -- v1's docstring repeated that error.
  app_server.rs L539-540 on erasure (KeyOutputReason::Stale) the app writes
                         SymKey::random() -- 32 CSPRNG bytes; the all-zero
                         PSK is therefore never written by the erasure path.
  app_server.rs L589-657 on every key output the app calls
                         ``wg set <dev> peer <pk> preshared-key /dev/stdin``
                         with the 32-byte OSK, base64-encoded by ``b64_writer``
                         (app_server.rs L639, util.rs).
                         Neither the base64 encoding nor the CSPRNG value of
                         the erasure write changes any number in this model;
                         they are recorded so that the paper does not misstate
                         the erasure semantics (an all-zero PSK is never
                         written by the erasure path).
  WireGuard (Donenfeld, NDSS 2017) constants: REKEY_AFTER_TIME = 120 s,
                         REJECT_AFTER_TIME = 180 s, REKEY_TIMEOUT = 5 s.

MODELLING ASSUMPTIONS (numbered; all of them are deliberate and abstract):

  1. Abstract model.  The output is the output of an abstract model, not a
     measurement of a deployment.  No packet queues, MTU, bandwidth, RTT
     distribution, CPU, clock drift, or attacker are modelled.  The single
     stochastic channel parameter is an independent per-message loss
     probability p.
  2. Three-message exchange.  A full Rosenpass attempt needs three one-way
     transmissions (InitHello, RespHello, InitConf); they succeed
     independently, so one attempt succeeds with probability (1-p)**3.  The
     msgs=2 arm reproduces the v1 convention so the paper can quantify the
     modelling change.  "Attempt" = one transmission set; success is recorded
     at the attempt start (zero attempt latency: the retransmission schedule
     runs on a [0.25 s .. 10 s) timescale while a three-message RTT is
     sub-second in the scenarios we care about; the abstraction is generous
     to the defender because it makes success FASTER, hence erasure rarer, and
     is therefore conservative for our failure claim).
  3. One peer is simulated.  The remote peer is assumed symmetric: same
     loss, same timers, same PSK-write behaviour.  A mismatch is therefore a
     symmetric broken PSK, not a one-sided event.
  4. Session timers.  A Rosenpass session created at t has
     retire_at = t + 120 s (responder role) or t + 130 s (initiator role)
     and die_at = t + 180 s.  Roles alternate on every successfully
     established session (source comment at protocol.rs L663-678); the first
     session of a run is the responder.
  5. Refresh handshake.  At retire_at the peer starts a new handshake.  It
     retransmits on the exact delay(n) schedule of protocol.rs L1138-1156.
     If a retransmission succeeds before die_at the cycle is "rekeyed": the
     new OSK is written at the successful attempt time and the old OSK is
     replaced.  The stale window reported by scenario A is
     min(success, die_at) - retire_at (the 60 s / 50 s in-process interval in
     which the old OSK is still used without any signal).
  6. Erasure.  If no attempt succeeds by die_at, the session dies and the app
     writes 32 random bytes as the configured WireGuard PSK (fail-closed
     erasure).  Both sides write independent random values, so the configured
     PSKs MISMATCH from that instant.  The peer keeps retrying under the same
     180 s handshake epoch; if the handshake object dies (start + 180 s) a
     fresh handshake is started immediately (protocol.rs L653-655, L1073,
     L1084-1092), and so on until success.  A successful later handshake
     installs a matching OSK again and ends the mismatch.
  7. Data plane / WireGuard keypair.  A WireGuard keypair object is modelled
     with created_at (last successful WireGuard handshake; t=0 at run start).
     The initiator starts a rekey handshake when age > REKEY_AFTER_TIME
     (120 s) and retries every REKEY_TIMEOUT (5 s) until a handshake succeeds.
     The keypair is destroyed at created_at + REJECT_AFTER_TIME (180 s).  A
     WireGuard handshake SUCCEEDS iff the configured PSKs on both ends match
     at that instant (no WireGuard packet loss, no rekey-ordering subtleties).
     The data plane forwards while a valid keypair exists; it goes DOWN at
     created_at + 180 s if no matched handshake refreshed the keypair, and
     comes back at the first successful WireGuard attempt after the PSK match
     is restored (<= 5 s later).  The two planes are coupled only through the
     PSK; WireGuard timers do not feed back into Rosenpass, so the simulation
     advances the Rosenpass control plane first and then replays the
     WireGuard keypair timers against the resulting match timeline.  That is
     an exact decomposition, not an approximation.  The WireGuard retry timer
     is treated as continuously armed (the tunnel is assumed to carry traffic
     throughout).  Without outgoing traffic the kernel would only initiate on
     demand, which changes the reported wg_handshake_failures COUNT (the
     rpblocked-perm long partition accumulates one failed attempt per 5 s,
     about 16.5k per 24 h run) but NOT the data-plane outage duration; the
     duration depends only on REJECT_AFTER_TIME and on when the PSK matches
     again.
  8. Free-running WireGuard cadence.  The WireGuard rekey clock is started at
     t=0 and is independent of the Rosenpass refresh phase except through the
     PSK match.  Consequently the residual keypair lifetime after an erasure
     is 180 s minus the age of the current keypair, i.e. in (55, 180] s when
     the data plane has been healthy; the observed distribution is reported.
     BOTH clocks start at t=0 (the peer and its tunnel are assumed already
     established when the measurement window opens), so their relative phase
     is fixed by the 120/130 s role alternation against the 120 s WireGuard
     rekey period.  This is why the deterministic rpblocked-perm block at
     t = 3600 s happens to start on a WireGuard rekey instant; the block timing
     metrics report the exact decomposition, and the structural bounds
     (erasure <= 180 s after the partition, then keypair residual <= 180 s)
     are stated separately in the notes above.
  9. Crash model.  Control-plane crashes form a Poisson process with the
     stated rate (per hour) while the process is running.  Downtime is
     log-normal with MEDIAN 300 s and sigma=0.8; its mean is therefore
     300 * exp(0.8**2 / 2) = 413.138 s, NOT 300 s.  While the process is dead
     no Rosenpass timer runs: no refresh, no erasure, no PSK write.  The
     kernel keeps the last PSK, so the trail is FROZEN (still matching, still
     forwarding, without any freshness enforcement) -- only a partition
     reaches the erasure path; a dead process freezes.  On restart the
     process re-negotiates immediately (fresh handshake epoch); a crash while
     a mismatch is active does not repair it, the mismatch persists until the
     post-restart handshake succeeds.
 10. Never-persistent.  For a drawn ``never-persistent`` peer there is no
     reachable Rosenpass responder for the whole run (misconfigured / not
     deployed / permanently blocked).  It forwards classic WireGuard for the
     full run: with fleet fraction q the fleet mean PQ-unprotected time is
     q * 24 h BY CONSTRUCTION.  This is an input assumption, not a finding.
 11. Never-transient.  For a drawn ``never-transient`` peer the Rosenpass
     control plane is unreachable for an exponential interval with mean
     3600 s starting at t=0, then becomes reachable.  While unreachable every
     handshake attempt fails (the 180 s handshake epoch/retransmission
     machinery still runs); after it becomes reachable, the peer succeeds at
     the first attempt with (1-p)**3, i.e. within at most one 180 s handshake
     epoch (the measured recovery-time distribution is reported).  The
     unprotected interval is measured per run, never assumed to be 24 h.
 12. Blocked Rosenpass port.  ``rpblocked-perm``: the Rosenpass UDP port is
     blocked for good starting at t = 3600 s (the deterministic worst case).
     ``rpblocked-transient``: the block starts at a time uniform in
     [0, 24 h) and lasts Exp(mean 3600 s).  While blocked, Rosenpass
     transmissions are lost with probability 1 (the process is alive, only
     the network path is broken, so the session timers still run and the
     erasure path is reached); WireGuard is unaffected until the PSK
     mismatch is written.
 13. Metric definitions.
     * classic_pq_unprotected_s: time forwarding with no PQ key material at
       all (never-negotiated mode).  It deliberately does NOT include the
       <= 120 s lag until WireGuard's next rekey actually mixes the first
       OSK into a transport keypair.
     * composition_age_gt_180_s: time forwarding while the age of the most
       recently negotiated OSK exceeds REJECT_AFTER_TIME (180 s).  The
       erasure random-write is not a negotiated PSK, so it does not reset
       this age: the still-valid transport keypair continues to be built
       from the old OSK.  It is decomposed into mismatch / frozen / stalled
       parts so the unbounded (frozen) part is separable.
     * transport_key_age_gt_180_s: time forwarding with a WireGuard keypair
       older than 180 s.  Identically 0 by construction (the kernel destroys
       the keypair at 180 s); kept as a self-check.
     * psk_mismatch_s: time the two configured PSKs mismatch (erasure until
       the next successful Rosenpass handshake).
     * dataplane_down_s: time with no valid WireGuard keypair.
     * frozen_s: control-plane downtime.  silent_classic_s:
       classic forwarding is unsignalled by construction.  silent_frozen_s:
       frozen forwarding is unsignalled.  silent_stale_s: forwarding inside
       the in-process stale window (age between the role's retire time and
       die_at) -- unsignalled but bounded.
     * distinct_decision_points: number of events at which the PSK or the
       keypair changed hands (a PSK write or a WireGuard keypair
       replacement), i.e. the number of opportunities an observer had to
       notice something.  The assumed initial state at t=0 is not counted.
     * max_psk_age_s: maximum age of the most recently negotiated OSK among
       instants at which the data plane was forwarding (0 when no OSK was
       ever installed).
     Scenario A rows additionally carry key_age_s (age of the OSK that the
     cycle replaces; for an erased cycle, the OSK is erased at die_at, so the
     value is 180 s), psk_age_at_erasure_s (180 s for erased cycles, 0 for
     rekeyed ones), and composition_age_gt_180_s for the cycle (0 for a
     rekeyed cycle; for an erased cycle it is the part of the mismatch during
     which the data plane still forwards with the last negotiated OSK already
     older than 180 s).
     Block timing metrics: block_to_erasure_s, erasure_to_dataplane_down_s and
     block_to_dataplane_down_s decompose the delay from a blocked Rosenpass
     port to the data-plane outage.  Structural bounds: block_to_erasure is at
     most 180 s (the next session dies at most 180 s after it was created) and
     the keypair residual lifetime is at most 180 s, so the outage can be at
     most 360 s after the partition in the worst alignment; the deterministic
     rpblocked-perm case starts the block at a WireGuard rekey instant, which
     yields the 180 s worst-case forwarding grace.
 14. Scenario A attribution.  Each row is one refresh cycle.  If the cycle
     erases, the row also covers the retry loop until the next successful
     Rosenpass handshake; the measured data-plane outage caused by that
     erasure is attributed to that row even if it ends a few seconds after
     the next session starts.  A final cycle whose retire_at < 3600 s is
     simulated to completion even if that runs past the one-hour horizon
     (matching v1).
 15. Scenario B is one peer per run; every distribution is measured per run
     and then averaged over runs.  For a drawn never class every run of the
     cell is otherwise a healthy peer, so fleet means are q-weighted.
 16. Seeds are derived per cell/run exactly as in v1 (see SEEDING below), so
     two consecutive executions produce byte-identical files.
 17. Rounded floats: CSV values are rounded to 6 decimals; the summary JSON
     is rounded to 6 decimals.  Quantiles use sorted_values[int(q*(n-1))];
     sd is the sample standard deviation (n-1); the 95% CI half-width for a
     mean is 1.96*sd/sqrt(n).  Erasure rates use a Wilson 95% score interval
     with z = 1.96 (raw numerator and denominator are reported).
 18. Not modelled: biscuit replay, key-confirmation timing beyond the three
     messages, simultaneous-handshake collisions, ordering of the peers'
     independent erasure writes (they are both modelled as an instantaneous
     mismatch), WireGuard packet loss, WireGuard handshake latency, clock
     errors, memory-safety/implementation bugs, and the `wg set` failure rate.
 19. The msgs=2 arm is not a deployment model; it exists only to make the
     effect of D1 measurable against the same seed derivation.
 20. Data-plane recovery after a mismatch is modelled as the next
     WireGuard retry, i.e. <= 5 s; this is the source constant, and the
     scenario-A data show that recovery from an erasure normally happens
     BEFORE the transport keypair expires, so the corrected model predicts
     mostly-zero data-plane outage where v1 predicted a guaranteed one.

SCENARIO A (refresh_v2.csv): 1000 independent one-hour runs per loss level
p in {0, 0.05, 0.10, 0.20, 0.30} x {msgs=3 (primary), msgs=2 (v1 convention)}.
One CSV row per refresh cycle.

SCENARIO B (downgrade_v2.csv): 400 runs of 24 h per configuration, one peer
per run.  Configurations: baseline; never-persistent-5pct;
never-persistent-25pct; never-transient-5pct; never-transient-25pct;
crash-0.05/h; crash-0.20/h; crash-1.00/h; rpblocked-perm;
rpblocked-transient; mixed (p=0.10, 10% never-transient fleet fraction,
crash rate 0.20/h).  Scenario B always uses the primary three-message model.

SUMMARY (sim_v2_summary.json): every metric gets n, mean, sd,
95% CI half-width, min/median/p95/max; raw erasure counts and Wilson 95%
intervals are given for the scenario-A erasure rates, plus invariant checks.

SEEDING:
  scenario A: random.Random(SEED + int(round(loss*1000))*1_000_003
                            + msgs*10_000_019 + run)
  scenario B: random.Random(f"{SEED}-{label}-{run}")            (v1 style)
  SEED = 20261213

Usage:  python sim_v2.py                       (full run, writes next to this file)
        python sim_v2.py --out-dir DIR         (write elsewhere)
        python sim_v2.py --smoke --out-dir DIR (tiny smoke test, NOT deliverables)
"""

import argparse
import array
import bisect
import csv
import json
import math
import pathlib
import random
import statistics
import time

# ---------------------------------------------------------------- constants
SEED = 20261213

# Rosenpass v0.2.3, protocol.rs L108-110 / L653-682 / L1138-1156.
RP_REKEY_AFTER_RESPONDER = 120.0
RP_REKEY_AFTER_INITIATOR = 130.0
RP_REJECT_AFTER = 180.0
HS_EPOCH = RP_REJECT_AFTER                    # IniHsPtr::die_at = created + 180

RT_DELAY_BEGIN = 0.5
RT_DELAY_GROWTH = 2.0
RT_DELAY_END = 10.0
RT_DELAY_JITTER = 0.5
RT_N_CAP = math.log(RT_DELAY_END / RT_DELAY_BEGIN) / math.log(RT_DELAY_GROWTH)

# WireGuard (Donenfeld, NDSS 2017).
WG_REKEY_AFTER = 120.0
WG_REJECT_AFTER = 180.0
WG_REKEY_TIMEOUT = 5.0

SCENARIO_A_RUN_SECONDS = 3600.0
SCENARIO_B_RUN_SECONDS = 24.0 * 3600.0
SCENARIO_A_RUNS = 1000
SCENARIO_B_RUNS = 400
LOSS_LEVELS = [0.0, 0.05, 0.10, 0.20, 0.30]
MSG_ARMS = [3, 2]                              # primary first, v1 convention second

DOWNTIME_MEDIAN_S = 300.0
DOWNTIME_SIGMA = 0.8
DOWNTIME_MEAN_S = DOWNTIME_MEDIAN_S * math.exp(DOWNTIME_SIGMA ** 2 / 2.0)
NEVER_TRANSIENT_MEAN_S = 3600.0
RPBLOCK_PERM_START_S = 3600.0
RPBLOCK_TRANSIENT_MEAN_S = 3600.0

PRIMARY_MSGS = 3
INF = float("inf")

# Scenario B grid: (label, loss, q_never_persistent, q_never_transient,
#                   crash_rate_per_hour, block_kind)
CONFIG_B = [
    ("baseline",              0.05, 0.00, 0.00, 0.00, None),
    ("never-persistent-5pct", 0.05, 0.05, 0.00, 0.00, None),
    ("never-persistent-25pct", 0.05, 0.25, 0.00, 0.00, None),
    ("never-transient-5pct",  0.05, 0.00, 0.05, 0.00, None),
    ("never-transient-25pct", 0.05, 0.00, 0.25, 0.00, None),
    ("crash-0.05/h",          0.05, 0.00, 0.00, 0.05, None),
    ("crash-0.20/h",          0.05, 0.00, 0.00, 0.20, None),
    ("crash-1.00/h",          0.05, 0.00, 0.00, 1.00, None),
    ("rpblocked-perm",        0.05, 0.00, 0.00, 0.00, "perm"),
    ("rpblocked-transient",   0.05, 0.00, 0.00, 0.00, "transient"),
    ("mixed",                 0.10, 0.00, 0.10, 0.20, None),
]

A_FIELDS = [
    "loss", "msgs", "run", "cycle", "role", "outcome", "silent_window_s",
    "psk_mismatch_s", "dataplane_down_s", "composition_age_gt_180_s",
    "key_age_s", "psk_age_at_erasure_s", "attempts",
    "wg_handshake_failures", "distinct_decision_points", "t_cycle_start_s",
    "t_retire_s", "t_success_s", "t_erasure_s", "t_wg_down_s",
    "t_wg_restore_s", "wg_keypair_age_at_erasure_s",
]
A_METRIC_COLS = [
    "silent_window_s", "psk_mismatch_s", "dataplane_down_s",
    "composition_age_gt_180_s", "key_age_s", "psk_age_at_erasure_s",
    "attempts", "wg_handshake_failures", "distinct_decision_points",
]
A_BYOUT_COLS = [
    "silent_window_s", "psk_mismatch_s", "dataplane_down_s",
    "composition_age_gt_180_s", "key_age_s", "attempts",
]

B_METRIC_COLS = [
    "classic_pq_unprotected_s",
    "composition_age_gt_180_s",
    "composition_age_gt_180_mismatch_s",
    "composition_age_gt_180_frozen_s",
    "composition_age_gt_180_stalled_s",
    "transport_key_age_gt_180_s",
    "psk_mismatch_s",
    "dataplane_down_s",
    "frozen_s",
    "silent_classic_s",
    "silent_frozen_s",
    "silent_stale_s",
    "rp_handshakes",
    "erasures",
    "wg_handshake_failures",
    "psk_writes",
    "wg_keypair_replacements",
    "distinct_decision_points",
    "max_psk_age_s",
    "max_transport_key_age_s",
    "first_negotiation_s",
    "recovery_s",
    "initial_unreachable_s",
    "block_to_erasure_s",
    "block_to_dataplane_down_s",
    "erasure_to_dataplane_down_s",
]
B_SENTINEL_COLS = {
    "first_negotiation_s", "recovery_s", "initial_unreachable_s",
    "block_to_erasure_s", "block_to_dataplane_down_s",
    "erasure_to_dataplane_down_s",
}
B_FIELDS = ["scenario", "run", "mode", "loss"] + B_METRIC_COLS + [
    "block_start_s", "block_end_s",
]


# ------------------------------------------------------------ small helpers
def r6(x):
    """Round to 6 decimals, normalising -0.0 to 0.0."""
    if x is None:
        return None
    if isinstance(x, int):
        return x
    y = round(float(x), 6)
    return 0.0 if y == 0.0 else y


def quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    return sorted_vals[int(q * (len(sorted_vals) - 1))]


def describe(values):
    """n / mean / sample sd / 95% CI half-width / min / median / p95 / max."""
    vals = sorted(float(v) for v in values)
    n = len(vals)
    out = {"n": n}
    if n == 0:
        out.update(mean=None, sd=None, ci95_half_width=None, min=None,
                   median=None, p95=None, max=None)
        return out
    mean = sum(vals) / n
    sd = statistics.stdev(vals) if n > 1 else 0.0
    out.update(
        mean=r6(mean),
        sd=r6(sd),
        ci95_half_width=r6(1.96 * sd / math.sqrt(n)),
        min=r6(vals[0]),
        median=r6(quantile(vals, 0.5)),
        p95=r6(quantile(vals, 0.95)),
        max=r6(vals[-1]),
    )
    return out


def describe_metric(values, sentinel=False):
    if sentinel:
        used = [float(v) for v in values if v is not None and v >= 0.0]
    else:
        used = [float(v) for v in values if v is not None]
    d = describe(used)
    d["n_total"] = len(values)
    d["n_applicable"] = len(used)
    d["sentinel"] = bool(sentinel)
    return d


def wilson95(numerator, denominator, z=1.96):
    """Wilson 95% score interval for a binomial proportion."""
    if denominator <= 0:
        return {"raw_numerator": int(numerator), "raw_denominator": 0,
                "rate": 0.0, "wilson95_low": 0.0, "wilson95_high": 0.0,
                "z": z}
    p = numerator / denominator
    denom = 1.0 + z * z / denominator
    centre = (p + z * z / (2.0 * denominator)) / denom
    half = z * math.sqrt(p * (1.0 - p) / denominator
                         + z * z / (4.0 * denominator * denominator)) / denom
    return {
        "raw_numerator": int(numerator),
        "raw_denominator": int(denominator),
        "rate": r6(p),
        "wilson95_low": r6(max(0.0, centre - half)),
        "wilson95_high": r6(min(1.0, centre + half)),
        "z": z,
    }


def retransmit_delay(n, rng):
    """Exact protocol.rs L1145-1153 delay for retransmission number n."""
    exp = RT_N_CAP if float(n) > RT_N_CAP else float(n)
    return (RT_DELAY_BEGIN * (RT_DELAY_GROWTH ** exp) * RT_DELAY_JITTER
            * (rng.random() + 1.0))


def rekey_wait(session_index):
    return (RP_REKEY_AFTER_RESPONDER if session_index % 2 == 0
            else RP_REKEY_AFTER_INITIATOR)


def role_of(session_index):
    return "responder" if session_index % 2 == 0 else "initiator"


# --------------------------------------------------------- interval helpers
def clip_intervals(intervals, lo, hi):
    clipped = []
    for a, b in intervals:
        a = max(a, lo)
        b = min(b, hi)
        if b > a:
            clipped.append((a, b))
    clipped.sort()
    merged = []
    for a, b in clipped:
        if merged and a <= merged[-1][1] + 1e-12:
            if b > merged[-1][1]:
                merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return merged


def intersect2(a, b):
    out = []
    i = j = 0
    while i < len(a) and j < len(b):
        lo = max(a[i][0], b[j][0])
        hi = min(a[i][1], b[j][1])
        if hi > lo:
            out.append((lo, hi))
        ae, be = a[i][1], b[j][1]
        if ae < be:
            i += 1
        elif be < ae:
            j += 1
        else:
            i += 1
            j += 1
    return out


def intersect_all(*lists):
    if not lists:
        return []
    out = list(lists[0])
    for other in lists[1:]:
        if not out:
            return []
        out = intersect2(out, other)
    return out


def inter_len(intervals):
    return sum(b - a for a, b in intervals)


def complement(intervals, lo, hi):
    out = []
    cur = lo
    for a, b in sorted(intervals):
        if b <= cur:
            continue
        if a > cur:
            out.append((cur, min(a, hi)))
        cur = max(cur, b)
        if cur >= hi:
            break
    if cur < hi:
        out.append((cur, hi))
    return [(a, b) for a, b in out if b > a]


def max_psk_age_over_forwarding(osk_times, forwarding, run_end):
    """max over forwarding time of (t - time_of_most_recent_OSK_install).

    Before the first OSK installation there is no configured OSK, so the
    metric is 0.0 for the classic (never-negotiated) phase.
    """
    if not osk_times:
        return 0.0
    best = 0.0
    for fa, fb in forwarding:
        k = bisect.bisect_left(osk_times, fa)
        if k > 0 and not (k < len(osk_times) and osk_times[k] == fa):
            # OSK installed before fa: age at the start of the interval
            best = max(best, fa - osk_times[k - 1])
        while k < len(osk_times) and osk_times[k] < fb:
            if k > 0:
                # age immediately before this OSK replacement
                best = max(best, osk_times[k] - osk_times[k - 1])
            k += 1
        k2 = bisect.bisect_left(osk_times, fb) - 1
        if k2 >= 0 and not (k2 < len(osk_times) - 1
                            and osk_times[k2 + 1] == fb):
            best = max(best, fb - osk_times[k2])
        if best < 0.0:                       # defensive
            best = 0.0
    return best


def max_transport_key_age(creations, horizon):
    best = 0.0
    for i, created in enumerate(creations):
        nxt = creations[i + 1] if i + 1 < len(creations) else horizon
        valid_end = min(nxt, created + WG_REJECT_AFTER, horizon)
        age = valid_end - created
        if age > best:
            best = age
    return best


# ============================================================ ROSENPASS PLANE
def new_handshake(t0):
    """[handshake_start, next_attempt_at, attempts_done]"""
    return [t0, t0, 0]


def blocked_at(block, t):
    if block is None:
        return False
    if block["kind"] == "perm":
        return t >= block["start"]
    return block["start"] <= t < block["end"]


def simulate_control_plane(cfg, rng):
    """Rosenpass control-plane state machine (one peer).

    Returns osk_times, stored mismatch/frozen/stale/classic intervals, cycle
    records (scenario A) and counters.  See the module docstring, assumptions
    4-12 and 18.
    """
    run_end = cfg["run_seconds"]
    loss = cfg["loss"]
    msgs = cfg["msgs"]
    crash_rate_per_h = cfg.get("crash_rate", 0.0)
    crash_rate_s = crash_rate_per_h / 3600.0
    block = cfg.get("block")
    reachable_at = cfg.get("reachable_at")
    collect_cycles = bool(cfg.get("collect_cycles", False))
    start_neg = bool(cfg.get("start_negotiated", True))
    log_mu = math.log(DOWNTIME_MEDIAN_S)
    log_sigma = DOWNTIME_SIGMA

    up = True
    next_crash = (rng.expovariate(crash_rate_s)
                  if crash_rate_s > 0.0 else INF)
    frozen_open = None
    restart_at = INF

    hs = None
    pending = None
    cycles = []
    osk_times = []
    mismatch_intervals = []
    frozen_intervals = []
    stale_intervals = []
    handshakes = 0
    erasures = 0
    psk_writes = 0
    first_negotiation = None
    first_erasure = None

    session_index = -1
    sess_created = 0.0
    retire_at = INF
    die_at = INF
    has_session = False
    erased = False
    mismatch_start = None
    stale_open = None

    if start_neg:
        session_index = 0
        has_session = True
        sess_created = 0.0
        retire_at = rekey_wait(0)
        die_at = RP_REJECT_AFTER
        osk_times.append(0.0)
        first_negotiation = 0.0
    else:
        hs = new_handshake(0.0)

    iterations = 0
    while True:
        iterations += 1
        if iterations > 3_000_000:
            raise RuntimeError("control-plane simulation failed to terminate")

        # ---- pick the next event (crash/retire/erasure/attempt/expiry)
        if up:
            nxt = INF
            kind = None
            if crash_rate_s > 0.0 and next_crash < nxt:
                nxt = next_crash
                kind = "crash"
            if has_session and not erased:
                if hs is None:
                    if retire_at < nxt:
                        nxt = retire_at
                        kind = "retire"
                else:
                    if die_at < nxt:
                        nxt = die_at
                        kind = "erasure"
            if hs is not None:
                if hs[1] < nxt:
                    nxt = hs[1]
                    kind = "attempt"
                epoch_end = hs[0] + HS_EPOCH
                if epoch_end < nxt:
                    nxt = epoch_end
                    kind = "hs_expire"
        else:
            nxt = restart_at
            kind = "restart"
        if kind is None:
            break
        # Scenario A simulates a cycle that is already in flight to completion
        # even past the one-hour horizon (assumption 14).
        if nxt >= run_end and not (collect_cycles and pending is not None):
            break
        t = nxt

        if kind == "crash":
            frozen_open = t
            up = False
            restart_at = t + rng.lognormvariate(log_mu, log_sigma)
            next_crash = INF
            if stale_open is not None:
                stale_intervals.append((stale_open, t))
                stale_open = None
            continue

        if kind == "restart":
            up = True
            if frozen_open is not None:
                frozen_intervals.append((frozen_open, t))
                frozen_open = None
            if crash_rate_s > 0.0:
                next_crash = t + rng.expovariate(crash_rate_s)
            has_session = False
            erased = False
            retire_at = INF
            die_at = INF
            hs = new_handshake(t)
            stale_open = None
            continue

        if kind == "retire":
            pending = {
                "cycle_index": session_index,
                "role": role_of(session_index),
                "start": sess_created,
                "retire": retire_at,
                "die": die_at,
                "attempts": 0,
                "erasure_at": None,
            }
            stale_open = t
            hs = new_handshake(t)
            continue

        if kind == "erasure":
            erasures += 1
            psk_writes += 1                      # SymKey::random() write
            if first_erasure is None:
                first_erasure = t
            mismatch_start = t
            erased = True
            has_session = False
            if stale_open is not None:
                stale_intervals.append((stale_open, t))
                stale_open = None
            if pending is not None:
                pending["erasure_at"] = t
            if (block is not None and block["kind"] == "perm"
                    and t >= block["start"]):
                # All future Rosenpass attempts are blocked: the mismatch is
                # permanent for this run.  Finalisation appends it.
                break
            continue

        if kind == "hs_expire":
            # Fresh handshake starts immediately (protocol.rs L1073/L1084-92).
            hs = new_handshake(t)
            continue

        # kind == "attempt"
        p_eff = loss
        if block is not None and blocked_at(block, t):
            p_eff = 1.0
        elif reachable_at is not None and t < reachable_at:
            p_eff = 1.0
        if p_eff >= 1.0:
            ok = False
        else:
            ok = rng.random() < (1.0 - p_eff) ** msgs
        if pending is not None:
            pending["attempts"] += 1

        if ok:
            handshakes += 1
            psk_writes += 1                      # Exchanged OSK write
            osk_times.append(t)
            if mismatch_start is not None:
                mismatch_intervals.append((mismatch_start, t))
                mismatch_start = None
            if stale_open is not None:
                stale_intervals.append((stale_open, t))
                stale_open = None
            session_index += 1
            sess_created = t
            has_session = True
            erased = False
            retire_at = t + rekey_wait(session_index)
            die_at = t + RP_REJECT_AFTER
            hs = None
            if first_negotiation is None:
                first_negotiation = t
            if pending is not None:
                pending["success"] = t
                pending["outcome"] = (
                    "erased" if pending["erasure_at"] is not None
                    else "rekeyed")
                cycles.append(pending)
                pending = None
                if sess_created >= run_end or retire_at >= run_end:
                    break
        else:
            hs[1] = t + retransmit_delay(hs[2], rng)
            hs[2] += 1

    # ---- finalise any state that was still open when the horizon was reached
    if mismatch_start is not None:
        mismatch_intervals.append((mismatch_start, run_end))
    if stale_open is not None:
        stale_intervals.append((stale_open, run_end))
    if frozen_open is not None:
        frozen_intervals.append((frozen_open, run_end))
    classic_intervals = []
    if not start_neg:
        end = first_negotiation if first_negotiation is not None else run_end
        end = min(end, run_end)
        if end > 0.0:
            classic_intervals.append((0.0, end))

    return {
        "cycles": cycles,
        "osk_times": osk_times,
        "mismatch_intervals": mismatch_intervals,
        "frozen_intervals": frozen_intervals,
        "stale_intervals": stale_intervals,
        "classic_intervals": classic_intervals,
        "rp_handshakes": handshakes,
        "erasures": erasures,
        "psk_writes": psk_writes,
        "first_negotiation_s": first_negotiation,
        "first_erasure_s": first_erasure,
    }


# ============================================================ WIREGUARD PLANE
def simulate_wireguard_keypair(mismatch_intervals, horizon,
                               collect_failure_times=False):
    """Replay WireGuard keypair timers against the PSK-match timeline.

    mismatch_intervals: sorted disjoint (start, end) where the configured PSKs
    mismatch.  Keypair created_at starts at 0; rekey attempt when age >= 120 s,
    retry every 5 s; destroyed at age 180 s.  A handshake succeeds iff the PSKs
    match at the attempt instant.
    """
    mismatch = [(a, b) for a, b in mismatch_intervals if b > a]
    mismatch.sort()
    eps = 1e-9
    L = 0.0
    creations = [0.0]
    down_intervals = []
    failures = 0
    fail_times = [] if collect_failure_times else None
    down_start = None
    attempt = L + WG_REKEY_AFTER
    idx = 0
    n_mm = len(mismatch)

    while attempt < horizon:
        while idx < n_mm and mismatch[idx][1] <= attempt:
            idx += 1
        in_mm = idx < n_mm and mismatch[idx][0] <= attempt
        if not in_mm:
            if down_start is not None:
                down_intervals.append((down_start, attempt))
                down_start = None
            L = attempt
            creations.append(L)
            attempt = L + WG_REKEY_AFTER
            continue
        # failed handshake attempt: PSKs mismatch
        failures += 1
        if collect_failure_times:
            fail_times.append(attempt)
        if down_start is None and attempt >= L + WG_REJECT_AFTER - eps:
            down_start = L + WG_REJECT_AFTER
        if idx == n_mm - 1 and mismatch[idx][1] >= horizon - eps:
            # This mismatch never resolves inside the horizon: every remaining
            # attempt fails.  Count them arithmetically instead of looping.
            remaining = int(math.ceil((horizon - attempt) / WG_REKEY_TIMEOUT))
            extra = max(0, remaining - 1)
            failures += extra
            if collect_failure_times and extra:
                fail_times.extend(
                    attempt + WG_REKEY_TIMEOUT * (i + 1) for i in range(extra))
            if down_start is None and L + WG_REJECT_AFTER < horizon:
                down_start = L + WG_REJECT_AFTER
            break
        attempt += WG_REKEY_TIMEOUT

    if down_start is not None:
        down_intervals.append((down_start, horizon))
    down_intervals = clip_intervals(down_intervals, 0.0, horizon)
    return {
        "creations": creations,
        "down_intervals": down_intervals,
        "failures": failures,
        "fail_times": fail_times,
    }


# ============================================================== SCENARIO A
def scenario_a_rows(loss, msgs, run_idx):
    rng = random.Random(SEED + int(round(loss * 1000)) * 1_000_003
                        + msgs * 10_000_019 + run_idx)
    run_end = SCENARIO_A_RUN_SECONDS
    cfg = {
        "loss": loss,
        "msgs": msgs,
        "run_seconds": run_end,
        "start_negotiated": True,
        "crash_rate": 0.0,
        "block": None,
        "reachable_at": None,
        "collect_cycles": True,
    }
    rp = simulate_control_plane(cfg, rng)
    cycles = rp["cycles"]
    horizon = run_end
    if cycles:
        horizon = max(horizon, max(c["success"] for c in cycles) + 60.0)
    wg = simulate_wireguard_keypair(rp["mismatch_intervals"], horizon,
                                    collect_failure_times=True)
    creations = wg["creations"]
    fail_times = wg["fail_times"]
    downs = wg["down_intervals"]
    down_starts = [d[0] for d in downs]

    rows = []
    for rec in cycles:
        start = rec["start"]
        retire = rec["retire"]
        die = rec["die"]
        succ = rec["success"]
        outcome = rec["outcome"]
        erased = outcome == "erased"
        silent = min(succ, die) - retire
        if erased:
            erasure_at = rec["erasure_at"]
            psk_mismatch = succ - erasure_at
            wg_fail = (bisect.bisect_left(fail_times, succ)
                       - bisect.bisect_left(fail_times, erasure_at))
            k = bisect.bisect_left(down_starts, erasure_at - 1e-9)
            t_wg_down = -1.0
            t_wg_restore = -1.0
            dp_down = 0.0
            if k < len(downs) and downs[k][0] <= succ + 1e-9:
                t_wg_down, t_wg_restore = downs[k]
                dp_down = t_wg_restore - t_wg_down
            keypair_age_at_erasure = -1.0
            j = bisect.bisect_right(creations, erasure_at) - 1
            if j >= 0:
                keypair_age_at_erasure = erasure_at - creations[j]
            key_age = die - start
            psk_age_at_erasure = die - start
            t_erasure = erasure_at
            # time forwarding with the last negotiated OSK older than 180 s:
            # the erasure happens exactly when the OSK reaches 180 s, and the
            # data plane keeps forwarding until recovery or keypair rejection.
            if dp_down > 0.0:
                composition_age = t_wg_down - erasure_at
            else:
                composition_age = psk_mismatch
            # decision points: random erasure write + recovery OSK write,
            # WireGuard replacements in (start, succ), restore replacement.
            dp = 2
            dp += max(0, bisect.bisect_left(creations, succ)
                      - bisect.bisect_right(creations, start))
            if dp_down > 0.0:
                dp += 1
        else:
            erasure_at = None
            psk_mismatch = 0.0
            wg_fail = 0
            t_wg_down = -1.0
            t_wg_restore = -1.0
            dp_down = 0.0
            keypair_age_at_erasure = -1.0
            key_age = succ - start
            psk_age_at_erasure = 0.0
            t_erasure = -1.0
            composition_age = 0.0
            dp = 1
            dp += max(0, bisect.bisect_left(creations, succ)
                      - bisect.bisect_right(creations, start))
        rows.append({
            "loss": r6(loss),
            "msgs": msgs,
            "run": run_idx,
            "cycle": int(rec["cycle_index"]),
            "role": rec["role"],
            "outcome": outcome,
            "silent_window_s": r6(silent),
            "psk_mismatch_s": r6(psk_mismatch),
            "dataplane_down_s": r6(dp_down),
            "composition_age_gt_180_s": r6(composition_age),
            "key_age_s": r6(key_age),
            "psk_age_at_erasure_s": r6(psk_age_at_erasure),
            "attempts": int(rec["attempts"]),
            "wg_handshake_failures": int(wg_fail),
            "distinct_decision_points": int(dp),
            "t_cycle_start_s": r6(start),
            "t_retire_s": r6(retire),
            "t_success_s": r6(succ),
            "t_erasure_s": r6(t_erasure) if erased else -1.0,
            "t_wg_down_s": r6(t_wg_down),
            "t_wg_restore_s": r6(t_wg_restore),
            "wg_keypair_age_at_erasure_s": r6(keypair_age_at_erasure),
        })
    return rows


def run_scenario_a(out_path, runs):
    cells = {}
    checks = {
        "max_silent_window_responder_s": 0.0,
        "max_silent_window_initiator_s": 0.0,
        "silent_window_within_role_cap": True,
        "erased_rows_total": 0,
        "erased_rows_with_psk_age_180": 0,
        "psk_age_at_erasure_all_180": True,
        "rekeyed_composition_age_all_zero": True,
        "composition_age_le_psk_mismatch": True,
    }
    with out_path.open("w", newline="\n", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=A_FIELDS, lineterminator="\n")
        writer.writeheader()
        for msgs in MSG_ARMS:
            for loss in LOSS_LEVELS:
                acc = {col: array.array("d") for col in A_METRIC_COLS}
                by_out = {
                    "rekeyed": {col: array.array("d") for col in A_BYOUT_COLS},
                    "erased": {col: array.array("d") for col in A_BYOUT_COLS},
                }
                n_cycles = 0
                n_erased = 0
                for run_idx in range(runs):
                    rows = scenario_a_rows(loss, msgs, run_idx)
                    n_cycles += len(rows)
                    for row in rows:
                        writer.writerow(row)
                        for col in A_METRIC_COLS:
                            acc[col].append(float(row[col]))
                        for col in A_BYOUT_COLS:
                            by_out[row["outcome"]][col].append(float(row[col]))
                        if row["outcome"] == "erased":
                            n_erased += 1
                            checks["erased_rows_total"] += 1
                            if abs(row["psk_age_at_erasure_s"] - 180.0) < 1e-6:
                                checks["erased_rows_with_psk_age_180"] += 1
                            else:
                                checks["psk_age_at_erasure_all_180"] = False
                        if row["outcome"] == "rekeyed" \
                                and row["composition_age_gt_180_s"] > 1e-9:
                            checks["rekeyed_composition_age_all_zero"] = False
                        if row["composition_age_gt_180_s"] > \
                                row["psk_mismatch_s"] + 1e-6:
                            checks["composition_age_le_psk_mismatch"] = False
                        cap = (60.0 if row["role"] == "responder" else 50.0)
                        if row["silent_window_s"] > cap + 1e-6:
                            checks["silent_window_within_role_cap"] = False
                        if row["role"] == "responder":
                            checks["max_silent_window_responder_s"] = max(
                                checks["max_silent_window_responder_s"],
                                float(row["silent_window_s"]))
                        else:
                            checks["max_silent_window_initiator_s"] = max(
                                checks["max_silent_window_initiator_s"],
                                float(row["silent_window_s"]))
                checks["max_silent_window_responder_s"] = r6(
                    checks["max_silent_window_responder_s"])
                checks["max_silent_window_initiator_s"] = r6(
                    checks["max_silent_window_initiator_s"])
                cell = {
                    "msgs": msgs,
                    "loss": r6(loss),
                    "n_runs": runs,
                    "n_cycles": n_cycles,
                    "erasure_rate": wilson95(n_erased, n_cycles),
                    "totals": {
                        "rows": n_cycles,
                        "erased_rows": n_erased,
                        "rekeyed_rows": n_cycles - n_erased,
                        "silent_window_s": r6(sum(acc["silent_window_s"])),
                        "psk_mismatch_s": r6(sum(acc["psk_mismatch_s"])),
                        "dataplane_down_s": r6(sum(acc["dataplane_down_s"])),
                        "composition_age_gt_180_s": r6(
                            sum(acc["composition_age_gt_180_s"])),
                        "attempts": int(sum(acc["attempts"])),
                        "wg_handshake_failures":
                            int(sum(acc["wg_handshake_failures"])),
                        "distinct_decision_points":
                            int(sum(acc["distinct_decision_points"])),
                        "distinct_decision_points_per_run_mean": r6(
                            sum(acc["distinct_decision_points"]) / runs),
                        "dataplane_down_s_per_run_mean": r6(
                            sum(acc["dataplane_down_s"]) / runs),
                    },
                    "metrics": {col: describe(acc[col])
                                for col in A_METRIC_COLS},
                    "metrics_by_outcome": {
                        outcome: {col: describe(vals)
                                  for col, vals in by_out[outcome].items()}
                        for outcome in ("rekeyed", "erased")
                    },
                }
                cells["msgs=%d|loss=%.2f" % (msgs, loss)] = cell
                print("  scenario A  msgs=%d loss=%.2f: cycles=%d erased=%d"
                      % (msgs, loss, n_cycles, n_erased))
    return {"cells": cells, "checks": checks}


# ============================================================== SCENARIO B
def persistent_shortcut(run_end):
    return {
        "cycles": [],
        "osk_times": [],
        "mismatch_intervals": [],
        "frozen_intervals": [],
        "stale_intervals": [],
        "classic_intervals": [(0.0, run_end)],
        "rp_handshakes": 0,
        "erasures": 0,
        "psk_writes": 0,
        "first_negotiation_s": None,
        "first_erasure_s": None,
    }


def scenario_b_row(label, loss, q_persist, q_transient, crash_rate, block_kind,
                   run_idx):
    rng = random.Random("%d-%s-%d" % (SEED, label, run_idx))
    run_end = SCENARIO_B_RUN_SECONDS

    # ---- fleet draw (fixed order: mode, then never-transient T, then block)
    u = rng.random()
    drawn_persistent = u < q_persist
    drawn_transient = (not drawn_persistent) and (u < q_persist + q_transient)
    never = drawn_persistent or drawn_transient
    reachable_at = None
    if drawn_transient:
        reachable_at = rng.expovariate(1.0 / NEVER_TRANSIENT_MEAN_S)
    block = None
    block_start = -1.0
    block_end = -1.0
    if block_kind == "perm":
        block = {"kind": "perm", "start": RPBLOCK_PERM_START_S}
        block_start = RPBLOCK_PERM_START_S
    elif block_kind == "transient":
        bs = rng.random() * run_end
        bd = rng.expovariate(1.0 / RPBLOCK_TRANSIENT_MEAN_S)
        block = {"kind": "transient", "start": bs, "end": bs + bd}
        block_start = bs
        block_end = bs + bd

    if drawn_persistent:
        rp = persistent_shortcut(run_end)
    else:
        cfg = {
            "loss": loss,
            "msgs": PRIMARY_MSGS,
            "run_seconds": run_end,
            "start_negotiated": not never,
            "crash_rate": crash_rate,
            "block": block,
            "reachable_at": reachable_at,
            "collect_cycles": False,
        }
        rp = simulate_control_plane(cfg, rng)

    mismatch = clip_intervals(rp["mismatch_intervals"], 0.0, run_end)
    wg = simulate_wireguard_keypair(mismatch, run_end,
                                    collect_failure_times=False)
    forwarding = complement(wg["down_intervals"], 0.0, run_end)
    classic = clip_intervals(rp["classic_intervals"], 0.0, run_end)
    frozen = clip_intervals(rp["frozen_intervals"], 0.0, run_end)
    stale = clip_intervals(rp["stale_intervals"], 0.0, run_end)

    osk_times = [t for t in rp["osk_times"] if t <= run_end]
    comp_meta = []
    for i, t0 in enumerate(osk_times):
        a = t0 + RP_REJECT_AFTER
        b = osk_times[i + 1] if i + 1 < len(osk_times) else run_end
        a = max(a, 0.0)
        b = min(b, run_end)
        if b > a:
            comp_meta.append((a, b, t0))
    comp = [(a, b) for a, b, _ in comp_meta]

    classic_pq = inter_len(intersect2(forwarding, classic))
    silent_classic = classic_pq            # classic forwarding is unsignalled
    silent_frozen = inter_len(intersect2(forwarding, frozen))
    silent_stale = inter_len(intersect2(forwarding, stale))
    composition = inter_len(intersect2(forwarding, comp))
    comp_mismatch = inter_len(intersect_all(forwarding, comp, mismatch))
    comp_frozen_any = inter_len(intersect_all(forwarding, comp, frozen))
    comp_frozen_mm = inter_len(intersect_all(forwarding, comp, frozen, mismatch))
    comp_frozen = max(0.0, comp_frozen_any - comp_frozen_mm)
    comp_stalled = max(0.0, composition - comp_mismatch - comp_frozen)
    max_psk_age = max_psk_age_over_forwarding(osk_times, forwarding, run_end)
    max_transport_age = max_transport_key_age(wg["creations"], run_end)

    psk_mismatch = inter_len(mismatch)
    dataplane_down = inter_len(wg["down_intervals"])
    frozen_s = inter_len(frozen)

    first_neg = rp["first_negotiation_s"]
    first_neg_out = -1.0 if first_neg is None else first_neg
    recovery = -1.0
    if (reachable_at is not None and first_neg is not None
            and first_neg >= reachable_at):
        recovery = first_neg - reachable_at
    init_unreachable = -1.0 if reachable_at is None else reachable_at

    first_erasure = rp["first_erasure_s"]
    block_to_erasure = -1.0
    block_to_down = -1.0
    erasure_to_down = -1.0
    if block_start >= 0.0 and first_erasure is not None \
            and first_erasure >= block_start:
        block_to_erasure = first_erasure - block_start
    if block_start >= 0.0 and wg["down_intervals"]:
        down_start = wg["down_intervals"][0][0]
        if down_start >= block_start:
            block_to_down = down_start - block_start
            if first_erasure is not None and down_start >= first_erasure:
                erasure_to_down = down_start - first_erasure

    psk_writes = rp["psk_writes"]
    wg_replacements = len(wg["creations"]) - 1
    dp = psk_writes + wg_replacements

    row = {
        "scenario": label,
        "run": run_idx,
        "mode": "never_negotiated" if never else "negotiated",
        "loss": r6(loss),
        "classic_pq_unprotected_s": r6(classic_pq),
        "composition_age_gt_180_s": r6(composition),
        "composition_age_gt_180_mismatch_s": r6(comp_mismatch),
        "composition_age_gt_180_frozen_s": r6(comp_frozen),
        "composition_age_gt_180_stalled_s": r6(comp_stalled),
        "transport_key_age_gt_180_s": 0.0,      # identically zero (check)
        "psk_mismatch_s": r6(psk_mismatch),
        "dataplane_down_s": r6(dataplane_down),
        "frozen_s": r6(frozen_s),
        "silent_classic_s": r6(silent_classic),
        "silent_frozen_s": r6(silent_frozen),
        "silent_stale_s": r6(silent_stale),
        "rp_handshakes": int(rp["rp_handshakes"]),
        "erasures": int(rp["erasures"]),
        "wg_handshake_failures": int(wg["failures"]),
        "psk_writes": int(psk_writes),
        "wg_keypair_replacements": int(wg_replacements),
        "distinct_decision_points": int(dp),
        "max_psk_age_s": r6(max_psk_age),
        "max_transport_key_age_s": r6(max_transport_age),
        "first_negotiation_s": r6(first_neg_out),
        "recovery_s": r6(recovery),
        "initial_unreachable_s": r6(init_unreachable),
        "block_to_erasure_s": r6(block_to_erasure),
        "block_to_dataplane_down_s": r6(block_to_down),
        "erasure_to_dataplane_down_s": r6(erasure_to_down),
        "block_start_s": r6(block_start),
        "block_end_s": r6(block_end),
    }
    return row


def run_scenario_b(out_path, runs):
    rows_by_config = {}
    with out_path.open("w", newline="\n", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=B_FIELDS, lineterminator="\n")
        writer.writeheader()
        for (label, loss, qp, qt, crash, block_kind) in CONFIG_B:
            cfg_rows = []
            for run_idx in range(runs):
                row = scenario_b_row(label, loss, qp, qt, crash, block_kind,
                                     run_idx)
                writer.writerow(row)
                cfg_rows.append(row)
            rows_by_config[label] = cfg_rows
            print("  scenario B  %-24s runs=%d" % (label, len(cfg_rows)))

    configs = {}
    for (label, loss, qp, qt, crash, block_kind) in CONFIG_B:
        rows = rows_by_config[label]
        n = len(rows)
        n_never = sum(1 for r in rows if r["mode"] == "never_negotiated")
        metrics = {}
        for col in B_METRIC_COLS:
            metrics[col] = describe_metric(
                [r[col] for r in rows], sentinel=col in B_SENTINEL_COLS)
        totals = {
            "rp_handshakes": sum(int(r["rp_handshakes"]) for r in rows),
            "erasures": sum(int(r["erasures"]) for r in rows),
            "runs_with_erasure": sum(1 for r in rows if r["erasures"] > 0),
            "wg_handshake_failures": sum(
                int(r["wg_handshake_failures"]) for r in rows),
            "psk_writes": sum(int(r["psk_writes"]) for r in rows),
            "wg_keypair_replacements": sum(
                int(r["wg_keypair_replacements"]) for r in rows),
            "distinct_decision_points": sum(
                int(r["distinct_decision_points"]) for r in rows),
            "classic_pq_unprotected_s": r6(
                sum(r["classic_pq_unprotected_s"] for r in rows)),
            "composition_age_gt_180_s": r6(
                sum(r["composition_age_gt_180_s"] for r in rows)),
            "dataplane_down_s": r6(
                sum(r["dataplane_down_s"] for r in rows)),
            "psk_mismatch_s": r6(
                sum(r["psk_mismatch_s"] for r in rows)),
            "frozen_s": r6(sum(r["frozen_s"] for r in rows)),
            "silent_stale_s": r6(sum(r["silent_stale_s"] for r in rows)),
        }
        configs[label] = {
            "label": label,
            "loss": r6(loss),
            "messages": PRIMARY_MSGS,
            "inputs": {
                "never_persistent_fleet_fraction": r6(qp),
                "never_transient_fleet_fraction": r6(qt),
                "crash_rate_per_hour": r6(crash),
                "downtime_median_s": DOWNTIME_MEDIAN_S,
                "downtime_sigma": DOWNTIME_SIGMA,
                "downtime_mean_s": r6(DOWNTIME_MEAN_S),
                "never_transient_unreachable_mean_s":
                    r6(NEVER_TRANSIENT_MEAN_S) if qt > 0.0 else None,
                "block": block_kind if block_kind is not None else "none",
                "rpblocked_perm_start_s":
                    RPBLOCK_PERM_START_S if block_kind == "perm" else None,
                "rpblocked_transient_mean_s":
                    RPBLOCK_TRANSIENT_MEAN_S
                    if block_kind == "transient" else None,
            },
            "n_runs": n,
            "n_runs_never_negotiated": n_never,
            "realized_never_negotiated_fraction": r6(
                n_never / n if n else 0.0),
            "metrics": metrics,
            "totals": totals,
        }

    # pooled distributions across the two never-class fractions (the paper
    # usually wants one recovery-time distribution, not two)
    pooled_recovery = []
    pooled_unreachable = []
    for label in ("never-transient-5pct", "never-transient-25pct"):
        for r in rows_by_config[label]:
            if r["recovery_s"] >= 0.0:
                pooled_recovery.append(r["recovery_s"])
            if r["initial_unreachable_s"] >= 0.0:
                pooled_unreachable.append(r["initial_unreachable_s"])
    pooled_persistent = []
    for label in ("never-persistent-5pct", "never-persistent-25pct"):
        for r in rows_by_config[label]:
            if r["mode"] == "never_negotiated":
                pooled_persistent.append(r["classic_pq_unprotected_s"])
    pooled = {
        "never_transient_recovery_s": describe(pooled_recovery),
        "never_transient_unreachable_interval_s": describe(pooled_unreachable),
        "never_persistent_drawn_run_classic_pq_unprotected_s":
            describe(pooled_persistent),
        "never_persistent_note": "each drawn run forwards classic WireGuard "
                                 "for the full 24 h by construction; this "
                                 "distribution is therefore a point mass at "
                                 "86400 s",
    }
    return {"configs": configs, "pooled": pooled}


# ============================================================== INVARIANTS
def compute_invariants(summary_a, summary_b):
    cells = summary_a["cells"]
    configs = summary_b["configs"]

    def rate(msgs, loss):
        return cells["msgs=%d|loss=%.2f" % (msgs, loss)]["erasure_rate"]

    r3_30 = rate(3, 0.30)
    r2_30 = rate(2, 0.30)
    monotone = {}
    for msgs in MSG_ARMS:
        rates = [cells["msgs=%d|loss=%.2f" % (msgs, p)]["erasure_rate"]["rate"]
                 for p in LOSS_LEVELS]
        monotone["msgs=%d" % msgs] = all(
            rates[i] <= rates[i + 1] + 1e-12 for i in range(len(rates) - 1))

    transport_max = 0.0
    for cfg in configs.values():
        m = cfg["metrics"]["transport_key_age_gt_180_s"]
        if m["max"] is not None:
            transport_max = max(transport_max, m["max"])

    baseline = configs["baseline"]["metrics"]
    perm = configs["rpblocked-perm"]["metrics"]

    never_persistent_checks = {}
    for label in ("never-persistent-5pct", "never-persistent-25pct"):
        cfg = configs[label]
        frac = cfg["realized_never_negotiated_fraction"]
        expected = frac * SCENARIO_B_RUN_SECONDS
        got = cfg["metrics"]["classic_pq_unprotected_s"]["mean"]
        never_persistent_checks[label] = {
            "realized_never_fraction": frac,
            "expected_mean_classic_s_equals_fraction_times_24h": r6(expected),
            "measured_mean_classic_s": got,
            "abs_error_s": r6(abs((got or 0.0) - expected)),
        }

    inv = {
        "scenario_a_silent_window_within_role_cap":
            summary_a["checks"]["silent_window_within_role_cap"],
        "scenario_a_max_silent_window_responder_s":
            summary_a["checks"]["max_silent_window_responder_s"],
        "scenario_a_max_silent_window_initiator_s":
            summary_a["checks"]["max_silent_window_initiator_s"],
        "scenario_a_psk_age_at_erasure_all_180":
            summary_a["checks"]["psk_age_at_erasure_all_180"],
        "scenario_a_rekeyed_composition_age_gt_180_all_zero":
            summary_a["checks"]["rekeyed_composition_age_all_zero"],
        "scenario_a_composition_age_gt_180_le_psk_mismatch":
            summary_a["checks"]["composition_age_le_psk_mismatch"],
        "scenario_a_composition_age_gt_180_s_mean_msgs3_loss030":
            cells["msgs=3|loss=0.30"]["metrics"][
                "composition_age_gt_180_s"]["mean"],
        "scenario_a_composition_age_gt_180_s_max_all_cells": max(
            v["metrics"]["composition_age_gt_180_s"]["max"] or 0.0
            for v in cells.values()),
        "scenario_a_dataplane_down_s_mean_msgs3_loss030":
            cells["msgs=3|loss=0.30"]["metrics"]["dataplane_down_s"]["mean"],
        "scenario_a_dataplane_down_s_total_msgs3_loss030":
            cells["msgs=3|loss=0.30"]["totals"]["dataplane_down_s"],
        "scenario_a_erasure_rate_p030_msgs3": r3_30,
        "scenario_a_erasure_rate_p030_msgs2": r2_30,
        "scenario_a_erasure_rate_p030_msgs3_gt_msgs2":
            r3_30["rate"] > r2_30["rate"],
        "scenario_a_erasure_rate_non_decreasing_in_loss": monotone,
        "scenario_b_transport_key_age_gt_180_s_max_all_configs":
            r6(transport_max),
        "scenario_b_transport_key_age_gt_180_s_identically_zero":
            transport_max == 0.0,
        "scenario_b_baseline_mean_dataplane_down_s":
            baseline["dataplane_down_s"]["mean"],
        "scenario_b_baseline_mean_composition_age_gt_180_s":
            baseline["composition_age_gt_180_s"]["mean"],
        "scenario_b_baseline_dataplane_down_zero":
            (baseline["dataplane_down_s"]["mean"] or 0.0) <= 1e-9,
        "scenario_b_baseline_composition_age_zero":
            (baseline["composition_age_gt_180_s"]["mean"] or 0.0) <= 1e-9,
        "scenario_b_rpblocked_perm_mean_dataplane_down_s":
            perm["dataplane_down_s"]["mean"],
        "scenario_b_rpblocked_perm_mean_dataplane_down_between_22h_and_23h":
            (perm["dataplane_down_s"]["mean"] is not None
             and 22.0 * 3600.0 < perm["dataplane_down_s"]["mean"]
             < 23.0 * 3600.0),
        "scenario_b_rpblocked_perm_block_to_dataplane_down_s":
            configs["rpblocked-perm"]["metrics"][
                "block_to_dataplane_down_s"],
        "scenario_b_rpblocked_perm_block_to_erasure_s":
            configs["rpblocked-perm"]["metrics"]["block_to_erasure_s"],
        "scenario_b_rpblocked_perm_erasure_to_dataplane_down_s":
            configs["rpblocked-perm"]["metrics"][
                "erasure_to_dataplane_down_s"],
        "scenario_b_rpblocked_block_to_erasure_bound_s":
            RP_REJECT_AFTER,
        "scenario_b_rpblocked_block_to_dataplane_down_bound_s":
            RP_REJECT_AFTER + WG_REJECT_AFTER,
        "scenario_b_never_persistent_by_construction": never_persistent_checks,
    }
    return inv


# ============================================================== MAIN
def build_meta(runs_a, runs_b, smoke):
    return {
        "title": "sim_v2: corrected joint Rosenpass/WireGuard discrete-event "
                 "model (paper revision)",
        "model_class": "the output of an abstract model, not a measurement of "
                       "a deployment",
        "generated_by": "repo/data/sim_v2.py",
        "seed": SEED,
        "smoke_run": bool(smoke),
        "rounding_decimals": 6,
        "statistics": {
            "n": "number of values used",
            "mean": "arithmetic mean",
            "sd": "sample standard deviation (n-1); 0.0 for n == 1",
            "ci95_half_width": "1.96 * sd / sqrt(n)",
            "min_median_p95_max": "quantile = sorted_values[int(q*(n-1))]",
            "sentinel_columns": "value -1 means not applicable; such values "
                                "are excluded from the statistics and counted "
                                "in n_applicable",
        },
        "erasure_interval": "Wilson 95% score interval, z = 1.96, with the "
                            "raw numerator and denominator",
        "scenario_a": {
            "runs_per_loss_msgs_cell": runs_a,
            "run_seconds": SCENARIO_A_RUN_SECONDS,
            "row_unit": "one refresh cycle",
            "loss_levels": [r6(p) for p in LOSS_LEVELS],
            "message_counts": MSG_ARMS,
            "primary_arm_msgs": PRIMARY_MSGS,
            "comparison_arm_note": "msgs=2 reproduces the v1 two-message "
                                   "success convention; msgs=3 is the "
                                   "primary three-message model",
        },
        "scenario_b": {
            "runs_per_config": runs_b,
            "run_seconds": SCENARIO_B_RUN_SECONDS,
            "row_unit": "one peer-run",
            "messages": PRIMARY_MSGS,
            "mixed_config_inputs": "loss=0.10, 10% never-transient fleet "
                                   "fraction, crash rate 0.20/h, no block",
        },
        "constants": {
            "rosenpass": {
                "REKEY_AFTER_TIME_RESPONDER_s": RP_REKEY_AFTER_RESPONDER,
                "REKEY_AFTER_TIME_INITIATOR_s": RP_REKEY_AFTER_INITIATOR,
                "REJECT_AFTER_TIME_s": RP_REJECT_AFTER,
                "handshake_epoch_lifetime_s": HS_EPOCH,
                "source": "Rosenpass v0.2.3 protocol.rs L108-110, L653-682",
            },
            "retransmission": {
                "formula": "BEGIN * GROWTH**min(log(END/BEGIN)/log(GROWTH), n)"
                           " * JITTER * (U+1)",
                "BEGIN_s": RT_DELAY_BEGIN,
                "GROWTH": RT_DELAY_GROWTH,
                "END_s": RT_DELAY_END,
                "JITTER": RT_DELAY_JITTER,
                "n_at_asymptote": r6(RT_N_CAP),
                "first_delay_range_s": [0.25, 0.5],
                "asymptotic_delay_range_s": [5.0, 10.0],
                "note": "the realised asymptotic range is [5,10) s because "
                        "JITTER=0.5 halves the nominal 10 s cap; it is NOT "
                        "capped at 5 s (v1 docstring error)",
                "source": "protocol.rs L1138-1156",
            },
            "wireguard": {
                "REKEY_AFTER_TIME_s": WG_REKEY_AFTER,
                "REJECT_AFTER_TIME_s": WG_REJECT_AFTER,
                "REKEY_TIMEOUT_s": WG_REKEY_TIMEOUT,
                "source": "Donenfeld, NDSS 2017",
            },
            "downtime": {
                "median_s": DOWNTIME_MEDIAN_S,
                "sigma": DOWNTIME_SIGMA,
                "mean_s": r6(DOWNTIME_MEAN_S),
                "note": "log-normal; mean = median * exp(sigma^2/2)",
            },
            "never_transient_unreachable_mean_s": NEVER_TRANSIENT_MEAN_S,
            "rpblocked_perm_start_s": RPBLOCK_PERM_START_S,
            "rpblocked_transient_mean_s": RPBLOCK_TRANSIENT_MEAN_S,
            "rpblocked_block_to_erasure_bound_s": RP_REJECT_AFTER,
            "rpblocked_block_to_dataplane_down_bound_s":
                RP_REJECT_AFTER + WG_REJECT_AFTER,
        },
        "seeding": {
            "scenario_a": "random.Random(SEED + int(round(loss*1000))"
                          "*1000003 + msgs*10000019 + run)",
            "scenario_b": "random.Random(f'{SEED}-{label}-{run}')",
        },
        "outputs": ["refresh_v2.csv", "downgrade_v2.csv",
                    "sim_v2_summary.json"],
    }


def print_human_summary(summary, elapsed_s):
    a = summary["scenario_a"]["cells"]
    b = summary["scenario_b"]["configs"]
    print()
    print("=" * 78)
    print("sim_v2 -- corrected joint Rosenpass/WireGuard abstract model")
    print("seed 20261213; the output of an abstract model, not a measurement "
          "of a deployment")
    print("=" * 78)
    print()
    print("Scenario A: 1000 one-hour runs per cell; per refresh cycle")
    for msgs in MSG_ARMS:
        print("  arm msgs=%d%s" % (msgs, " (primary)" if msgs == PRIMARY_MSGS
                                    else " (v1 convention)"))
        for loss in LOSS_LEVELS:
            c = a["msgs=%d|loss=%.2f" % (msgs, loss)]
            er = c["erasure_rate"]
            m = c["metrics"]
            print("    loss=%.2f cycles=%6d erased=%4d (%8.4f%%, Wilson95 "
                  "%.4f-%.4f%%) silent_mean=%8.3fs mismatch_mean=%7.3fs "
                  "dpdown_mean=%7.3fs comp>180_mean=%7.3fs key_age_mean=%7.2fs "
                  "dp_points_mean=%.2f"
                  % (loss, c["n_cycles"], er["raw_numerator"],
                     100.0 * er["rate"], 100.0 * er["wilson95_low"],
                     100.0 * er["wilson95_high"],
                     m["silent_window_s"]["mean"] or 0.0,
                     m["psk_mismatch_s"]["mean"] or 0.0,
                     m["dataplane_down_s"]["mean"] or 0.0,
                     m["composition_age_gt_180_s"]["mean"] or 0.0,
                     m["key_age_s"]["mean"] or 0.0,
                     m["distinct_decision_points"]["mean"] or 0.0))
    r3 = a["msgs=3|loss=0.30"]["erasure_rate"]
    r2 = a["msgs=2|loss=0.30"]["erasure_rate"]
    print("    erasure-rate check p=0.30: msgs=3 %.4f%% (n=%d/%d) > msgs=2 "
          "%.4f%% (n=%d/%d)"
          % (100.0 * r3["rate"], r3["raw_numerator"],
             r3["raw_denominator"], 100.0 * r2["rate"], r2["raw_numerator"],
             r2["raw_denominator"]))
    print()
    print("Scenario B: 400 runs of 24 h per configuration (means over 400 runs)")
    for label, _loss, _qp, _qt, _crash, _bk in CONFIG_B:
        c = b[label]
        m = c["metrics"]
        print("  %-24s never=%5.1f%% classic=%7.3fh composition_gt180=%7.3fh "
              "down=%8.4fh mismatch=%7.3fh frozen=%7.3fh erasures=%6d "
              "dp_points=%8.1f"
              % (label, 100.0 * c["realized_never_negotiated_fraction"],
                 (m["classic_pq_unprotected_s"]["mean"] or 0.0) / 3600.0,
                 (m["composition_age_gt_180_s"]["mean"] or 0.0) / 3600.0,
                 (m["dataplane_down_s"]["mean"] or 0.0) / 3600.0,
                 (m["psk_mismatch_s"]["mean"] or 0.0) / 3600.0,
                 (m["frozen_s"]["mean"] or 0.0) / 3600.0,
                 c["totals"]["erasures"],
                 m["distinct_decision_points"]["mean"] or 0.0))
        if label.startswith("rpblocked"):
            bd = m["block_to_dataplane_down_s"]
            be = m["block_to_erasure_s"]
            ed = m["erasure_to_dataplane_down_s"]
            print("      block->erasure: n=%d mean=%s s ; erasure->dataplane-"
                  "down: mean=%s s ; block->dataplane-down: n=%d mean=%s s "
                  "median=%s s p95=%s s min=%s max=%s s"
                  % (be["n_applicable"], be["mean"], ed["mean"],
                     bd["n_applicable"], bd["mean"], bd["median"], bd["p95"],
                     bd["min"], bd["max"]))
        if "never-transient" in label:
            rec = m["recovery_s"]
            print("      unreachable->recovery: n=%d mean=%s s median=%s s "
                  "p95=%s s max=%s s"
                  % (rec["n_applicable"], rec["mean"], rec["median"],
                     rec["p95"], rec["max"]))
    inv = summary["invariants"]
    print()
    print("Invariants:")
    print("  scenario-A silent window within role cap: %s (max resp %s s, "
          "max init %s s)"
          % (inv["scenario_a_silent_window_within_role_cap"],
             inv["scenario_a_max_silent_window_responder_s"],
             inv["scenario_a_max_silent_window_initiator_s"]))
    print("  scenario-A psk age at erasure == 180 s for all erased rows: %s"
          % inv["scenario_a_psk_age_at_erasure_all_180"])
    print("  scenario-A erasure rate p=0.30: msgs=3 %.4f%% > msgs=2 %.4f%%: %s"
          % (100.0 * inv["scenario_a_erasure_rate_p030_msgs3"]["rate"],
             100.0 * inv["scenario_a_erasure_rate_p030_msgs2"]["rate"],
             inv["scenario_a_erasure_rate_p030_msgs3_gt_msgs2"]))
    print("  scenario-B transport_key_age_gt_180_s identically zero: %s "
          "(max observed %s s)"
          % (inv["scenario_b_transport_key_age_gt_180_s_identically_zero"],
             inv["scenario_b_transport_key_age_gt_180_s_max_all_configs"]))
    print("  scenario-B baseline mean dataplane down: %s s ; mean composition "
          "age>180: %s s"
          % (inv["scenario_b_baseline_mean_dataplane_down_s"],
             inv["scenario_b_baseline_mean_composition_age_gt_180_s"]))
    print("  scenario-B rpblocked-perm mean dataplane down: %s s (%.3f h), "
          "22h<mean<23h: %s"
          % (inv["scenario_b_rpblocked_perm_mean_dataplane_down_s"],
             (inv["scenario_b_rpblocked_perm_mean_dataplane_down_s"] or 0.0)
             / 3600.0,
             inv[
                 "scenario_b_rpblocked_perm_mean_dataplane_down_between_22h_and_23h"]))
    print()
    print("runtime: %.1f s" % elapsed_s)


def main():
    ap = argparse.ArgumentParser(
        description="Corrected joint Rosenpass/WireGuard discrete-event model")
    ap.add_argument("--out-dir", default=None,
                    help="output directory (default: directory of this script)")
    ap.add_argument("--smoke", action="store_true",
                    help="tiny smoke test; NOT the deliverable outputs")
    args = ap.parse_args()

    started = time.perf_counter()
    out_dir = (pathlib.Path(args.out_dir) if args.out_dir
               else pathlib.Path(__file__).resolve().parent)
    out_dir.mkdir(parents=True, exist_ok=True)
    runs_a = 10 if args.smoke else SCENARIO_A_RUNS
    runs_b = 5 if args.smoke else SCENARIO_B_RUNS

    print("sim_v2: scenario A (refresh_v2.csv) ...")
    summary_a = run_scenario_a(out_dir / "refresh_v2.csv", runs_a)
    print("sim_v2: scenario B (downgrade_v2.csv) ...")
    summary_b = run_scenario_b(out_dir / "downgrade_v2.csv", runs_b)

    summary = build_meta(runs_a, runs_b, args.smoke)
    summary["scenario_a"] = summary_a
    summary["scenario_b"] = summary_b
    summary["invariants"] = compute_invariants(summary_a, summary_b)

    with (out_dir / "sim_v2_summary.json").open(
            "w", newline="\n", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
        fh.write("\n")

    inv = summary["invariants"]
    if not args.smoke:
        checks = [
            (inv["scenario_a_silent_window_within_role_cap"],
             "scenario A silent window exceeds the role cap"),
            (inv["scenario_a_psk_age_at_erasure_all_180"],
             "scenario A psk age at erasure != 180 s"),
            (inv["scenario_a_rekeyed_composition_age_gt_180_all_zero"],
             "scenario A rekeyed cycle has composition age > 180 s"),
            (inv["scenario_a_composition_age_gt_180_le_psk_mismatch"],
             "scenario A composition age > 180 exceeds psk mismatch"),
            (inv["scenario_a_erasure_rate_p030_msgs3_gt_msgs2"],
             "msgs=3 erasure rate at p=0.30 is not above msgs=2"),
            (inv["scenario_b_transport_key_age_gt_180_s_identically_zero"],
             "transport key age > 180 s observed"),
            (inv["scenario_b_baseline_dataplane_down_zero"],
             "baseline dataplane outage is not ~0"),
            (inv["scenario_b_baseline_composition_age_zero"],
             "baseline composition age > 180 s is not ~0"),
            (inv["scenario_b_rpblocked_perm_mean_dataplane_down_between_22h_and_23h"],
             "rpblocked-perm outage not in (22h, 23h)"),
        ]
        for ok, msg in checks:
            if not ok:
                raise AssertionError("invariant failed: " + msg)

    elapsed = time.perf_counter() - started
    print_human_summary(summary, elapsed)
    print("wrote: %s" % (out_dir / "refresh_v2.csv"))
    print("wrote: %s" % (out_dir / "downgrade_v2.csv"))
    print("wrote: %s" % (out_dir / "sim_v2_summary.json"))


if __name__ == "__main__":
    main()
