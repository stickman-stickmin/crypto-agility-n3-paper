#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""sim_v3.py -- two-sided, stage-accurate joint Rosenpass/WireGuard model.

THIS IS THE OUTPUT OF AN ABSTRACT MODEL, NOT A MEASUREMENT OF A DEPLOYMENT.

WHY sim_v3 EXISTS.  A review of v2 (which descends from v1) found two
abstractions that do not match the pinned source, and both carry quantitative
conclusions:

  F1  "One attempt = three messages, one backoff schedule."
      v2 lets an attempt succeed with probability (1-p)**msgs and lets the
      backoff index grow monotonically across the whole handshake epoch.
      The source does neither.  protocol.rs L1117-1127
      (store_msg_for_retransmission) copies the CURRENT STAGE's single message
      into ih.tx_buf, sets ih.tx_count = 0 and registers a retransmission;
      apply_retransmission (L1129-1134) resends that one message;
      register_retransmission (L1138-1156) indexes the backoff by the
      stage-local tx_count.  Call sites L740 (InitHello sent) and L812
      (InitConf sent) therefore restart the backoff at [0.25, 0.5) s at every
      stage transition, and a partly delivered handshake keeps its progress.
      sim_v3 models this: stage in {0,1,2} = {InitHello, RespHello, InitConf},
      one message per stage, per-stage tx_count, per-stage backoff restart,
      delivery probability (1-p) per message.  The v2 convention is kept as the
      `epoch` arm so that the size of the modelling error is measurable.

  F2  "One peer, symmetric failure."
      v2 draws one control plane and treats a crash as a global freeze: during
      the crash no timer runs anywhere, so the configured PSKs keep matching
      and availability is unaffected.  In a real pair the OTHER peer keeps
      running, reaches its own Trej, erases its PSK and writes 32 random bytes
      (app_server.rs L539-540).  The two configured values then disagree, the
      next WireGuard handshake fails, and the tunnel goes down at the installed
      keypair's rejection deadline.  sim_v3 models TWO control planes with
      independent session timers, independent crash processes (or a paired
      crash, see below), independent PSK fields, and derives the mismatch from
      the two PSK values rather than assuming it.

  A consequence of F2 that the paper now reports: freezing is a property of the
  PAIR, not of one peer.  A single-peer crash is repaired/loudened by the
  survivor's erasure within ~180 s; only a crash that takes BOTH daemons down
  (a fleet action: package upgrade, config push, orchestrator restart) leaves
  both PSKs matching, both processes silent, and kappa unbounded.  Hence the
  `crash_mode` axis: "independent" (one peer at a time) vs "paired" (both).

SOURCE EVIDENCE (Rosenpass v0.2.3, commit 512fe426be9281366d92a910d391fe8ddd72bd10):

  protocol.rs L108-110    REKEY_AFTER_TIME_RESPONDER = 120 s
                          REKEY_AFTER_TIME_INITIATOR = 130 s
                          REJECT_AFTER_TIME          = 180 s
  protocol.rs L653-655    IniHsPtr::die_at = handshake_created_at + 180 s
  protocol.rs L663-678    Session::retire_at = created_at + 120 s (responder)
                                             / 130 s (initiator)
  protocol.rs L680-682    Session::die_at    = created_at + 180 s
  protocol.rs L1073       a dead handshake object is silently erased
  protocol.rs L1084-1092  with no session and no handshake, an initiation is
                          scheduled immediately -> a peer that never completes
                          a handshake starts a fresh one every 180 s epoch
  protocol.rs L1117-1127  store_msg_for_retransmission: stage message -> tx_buf,
                          tx_count := 0, register_retransmission   [F1]
  protocol.rs L1129-1134  apply_retransmission: resend the stored message
  protocol.rs L1138-1156  delay(n) = BEGIN * GROWTH**min(log_G(END/BEGIN), n)
                                    * JITTER * (U+1),
                          BEGIN=0.5, GROWTH=2, END=10, JITTER=0.5,
                          U ~ Uniform[0,1).  n=0 -> [0.25,0.5) s; realised
                          ceiling [5,10) s (NOT 5 s).
  app_server.rs L539-540  on erasure the app writes SymKey::random() -- 32
                          CSPRNG bytes, independently on each side, so two
                          erasures never agree                        [F2]
  app_server.rs L589-657  every key output goes through
                          ``wg set <dev> peer <pk> preshared-key /dev/stdin``

  WireGuard: REKEY_AFTER_TIME = 120 s, REJECT_AFTER_TIME = 180 s,
             REKEY_TIMEOUT = 5 s (Donenfeld, NDSS 2017).

MODELLING ASSUMPTIONS (all deliberate; the paper states the ones that matter):

  1. Abstract model, not a measurement.  No queues, MTU, RTT, CPU, clock
     drift or cryptographic adversary.  The stochastic channel is a per-message
     loss probability p, delivered either independently or in bursts.
  2. Two peers.  Each has its own session timers, its own crash process, its
     own configured PSK field.  A handshake advances only when the message
     crosses the wire, so it requires BOTH processes alive; a message sent to a
     dead peer is lost.
  3. Stage semantics (F1).  A handshake has three stages; stage s is carried by
     exactly one message; a stage's retransmission backoff starts at
     [0.25,0.5) s and is indexed by that stage's own tx_count; a delivered
     stage advances the handshake and keeps the progress already made.
  4. Roles are DERIVED, not assumed.  Whichever peer's session retires first
     initiates; the other becomes the responder for that handshake.  Because
     retire_at is 120 s for the responder and 130 s for the initiator of the
     PREVIOUS handshake, the 10 s asymmetry of protocol.rs L664-669 reproduces
     the role alternation the source comment describes.  v2 imposed alternation
     by index; sim_v3 does not.
  5. One handshake object at a time.  If both peers want to initiate, the first
     one wins and the second waits for the epoch to end.  This is a
     simplification of Rosenpass's collision handling and it is the only place
     where the model is deliberately less optimistic than the code.
  6. Erasure.  At die_at the session is deleted and the peer writes its own
     random PSK; it then has no session and initiates immediately
     (L1073, L1084-1092).  Two peers that erase independently never agree.
  7. Configured PSK of 0 means "no PSK set": the peer runs classic WireGuard.
     This is the never-negotiated state, and it is a MATCH (both sides have no
     PSK), so the data plane forwards while carrying no post-quantum material.
  8. Data plane.  A keypair is created by a successful WireGuard handshake
     (i.e. at instants where the two configured PSKs agree), rekey is attempted
     at 120 s, retried every 5 s, destroyed at 180 s; the tunnel is down when no
     valid keypair exists.  Replayed against the mismatch timeline; this is an
     exact decomposition, since WireGuard timers never feed back into Rosenpass.
  9. Crash.  `crash_mode = "independent"`: each peer crashes as a Poisson
     process of the stated rate and restarts after a log-normal downtime
     (median 300 s, sigma 0.8, mean 413 s).  `crash_mode = "paired"`: one clock,
     both peers go down and come back together.  While a peer is down none of
     its timers run; its kernel keeps the last PSK value, which is exactly what
     makes the two configured values disagree when the survivor erases.
 10. Blocked control port.  Rosenpass's own UDP port is unreachable: messages
     are lost with probability 1 while the block is in force, but both
     processes keep running, so the erasure path is still reached.
 11. Metrics are per run and per interval; time is measured in seconds and
     reported in hours only by the generators.  `kappa` is the age of the shared
     negotiated OSK; it is defined only while the two PSK values agree, because
     after an independent erasure there is no negotiated value on both sides and
     the composition is broken rather than merely old.
 12. Not modelled: biscuit replay, handshake collisions beyond assumption 5,
     WireGuard packet loss, handshake latency, `wg set` failure, clock errors.

ARMS (Scenarios A): `stage` (correct semantics, independent loss), `burst`
(same, but loss arrives in bursts with a stated mean length -- the regime in
which a whole stale window can be covered), `epoch` (the v2 abstraction, kept
only so the modelling error can be quantified).

SCENARIO A: 1000 x 1 h runs per cell, one row per refresh cycle.
SCENARIO B: 400 x 24 h runs per configuration, one peer pair per run.

SEEDING:  scenario A: Random(SEED + loss_permille*1_000_003 + arm_id*10_000_019
                              + run)
          scenario B: Random(f"{SEED}-{label}-{run}")
          SEED = 20261213

Usage:  python sim_v3.py                    (full run, writes next to this file)
        python sim_v3.py --smoke            (tiny run, NOT deliverables)
        python sim_v3.py --out-dir DIR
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

RP_REKEY_AFTER_RESPONDER = 120.0
RP_REKEY_AFTER_INITIATOR = 130.0
RP_REJECT_AFTER = 180.0
HS_EPOCH = RP_REJECT_AFTER                     # IniHsPtr::die_at

RT_DELAY_BEGIN = 0.5
RT_DELAY_GROWTH = 2.0
RT_DELAY_END = 10.0
RT_DELAY_JITTER = 0.5
RT_N_CAP = math.log(RT_DELAY_END / RT_DELAY_BEGIN) / math.log(RT_DELAY_GROWTH)

WG_REKEY_AFTER = 120.0
WG_REJECT_AFTER = 180.0
WG_REKEY_TIMEOUT = 5.0

SCENARIO_A_RUN_SECONDS = 3600.0
SCENARIO_B_RUN_SECONDS = 24.0 * 3600.0
SCENARIO_A_RUNS = 1000
SCENARIO_B_RUNS = 400

LOSS_LEVELS = [0.0, 0.05, 0.10, 0.20, 0.30]
LOSS_LEVELS_EXT = [0.40, 0.50]
# (name, id).  "src" is the source-accurate message machine; "burst" is the
# same machine on a two-state channel; "perstage" and "epoch" are the two
# coarser retransmission abstractions kept as comparison arms.
ARMS = [("src", 0), ("burst", 1), ("perstage", 2), ("epoch", 3)]
BURST_MEAN_S = 10.0

DOWNTIME_MEDIAN_S = 300.0
DOWNTIME_SIGMA = 0.8
DOWNTIME_MEAN_S = DOWNTIME_MEDIAN_S * math.exp(DOWNTIME_SIGMA ** 2 / 2.0)
NEVER_TRANSIENT_MEAN_S = 3600.0
RPBLOCK_PERM_START_S = 3600.0
RPBLOCK_TRANSIENT_MEAN_S = 3600.0

INF = float("inf")
A_SIDE, B_SIDE = 0, 1

# Scenario B grid:
#   (label, loss, q_never_persistent, q_never_transient, crash_rate,
#    crash_mode, block_kind)
CONFIG_B = [
    ("baseline",              0.05, 0.00, 0.00, 0.00, None,       None),
    ("never-persistent-5pct", 0.05, 0.05, 0.00, 0.00, None,       None),
    ("never-persistent-25pct", 0.05, 0.25, 0.00, 0.00, None,      None),
    ("never-transient-5pct",  0.05, 0.00, 0.05, 0.00, None,       None),
    ("never-transient-25pct", 0.05, 0.00, 0.25, 0.00, None,       None),
    ("crash-ind-0.05/h",      0.05, 0.00, 0.00, 0.05, "independent", None),
    ("crash-ind-0.20/h",      0.05, 0.00, 0.00, 0.20, "independent", None),
    ("crash-ind-1.00/h",      0.05, 0.00, 0.00, 1.00, "independent", None),
    ("crash-pair-0.05/h",     0.05, 0.00, 0.00, 0.05, "paired",   None),
    ("crash-pair-0.20/h",     0.05, 0.00, 0.00, 0.20, "paired",   None),
    ("crash-pair-1.00/h",     0.05, 0.00, 0.00, 1.00, "paired",   None),
    ("rpblocked-perm",        0.05, 0.00, 0.00, 0.00, None,       "perm"),
    ("rpblocked-transient",   0.05, 0.00, 0.00, 0.00, None,       "transient"),
    ("mixed",                 0.10, 0.00, 0.10, 0.20, "independent", None),
]

A_FIELDS = [
    "arm", "loss", "run", "cycle", "role", "outcome", "silent_window_s",
    "attempts", "att_stage0", "att_stage1", "att_stage2",
    "psk_mismatch_s", "dataplane_down_s", "composition_age_gt_180_s",
    "key_age_s", "wg_handshake_failures", "distinct_decision_points",
    "t_cycle_start_s", "t_retire_s", "t_success_s", "t_erasure_s",
    "t_wg_down_s", "t_wg_restore_s", "wg_keypair_age_at_erasure_s",
]
A_METRIC_COLS = [
    "silent_window_s", "attempts", "att_stage0", "att_stage1", "att_stage2",
    "psk_mismatch_s", "dataplane_down_s", "composition_age_gt_180_s",
    "key_age_s", "wg_handshake_failures", "distinct_decision_points",
]
A_BYOUT_COLS = ["silent_window_s", "attempts", "dataplane_down_s",
                "composition_age_gt_180_s"]

B_METRIC_COLS = [
    "classic_pq_unprotected_s",      # forwarding, no PQ material at all
    "kappa_gt180_s",                 # forwarding, both PSKs agree, age > 180
    "mismatch_forwarding_s",         # forwarding, PSKs disagree (pending outage)
    "dataplane_down_s",              # no valid keypair
    "transport_key_age_gt_180_s",    # identically 0 by construction
    "frozen_s",                      # at least one control plane not running
    "silent_s",                      # classic + kappa>180 + mismatch (forwarding)
    "max_psk_age_s",
    "max_transport_key_age_s",
    "psk_writes",
    "wg_keypair_replacements",
    "distinct_decision_points",
    "n_crashes",
    "n_crashes_with_outage",
    "n_erasures",
    "erasures_with_outage",
    "max_single_psk_age_s",
]


# ------------------------------------------------------------------ helpers
def r6(x):
    return 0.0 if x == 0 else round(float(x), 6)


def quantile(sorted_vals, q):
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    i = int(q * (n - 1))
    if q * (n - 1) - i > 0 and i + 1 < n:
        return sorted_vals[i + 1]
    return sorted_vals[i]


def describe(values):
    vals = sorted(float(v) for v in values)
    n = len(vals)
    if n == 0:
        return dict(n=0, mean=0.0, sd=0.0, ci95_half_width=0.0, min=0.0,
                    median=0.0, p95=0.0, max=0.0)
    mean = sum(vals) / n
    sd = statistics.stdev(vals) if n > 1 else 0.0
    return dict(n=n, mean=r6(mean), sd=r6(sd),
                ci95_half_width=r6(1.96 * sd / math.sqrt(n)),
                min=r6(vals[0]), median=r6(quantile(vals, 0.5)),
                p95=r6(quantile(vals, 0.95)), max=r6(vals[-1]))


def wilson95(k, n, z=1.96):
    if n <= 0:
        return {"raw_numerator": int(k), "raw_denominator": 0, "rate": 0.0,
                "wilson95_low": 0.0, "wilson95_high": 1.0, "z": z}
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return {"raw_numerator": int(k), "raw_denominator": int(n), "rate": r6(p),
            "wilson95_low": r6(max(0.0, centre - half)),
            "wilson95_high": r6(min(1.0, centre + half)), "z": z}


def bootstrap_runs(per_run, reps=1000, seed=0):
    """Cluster bootstrap over runs.

    A refresh-cycle is not an independent sample: cycles inside one hour share
    the same channel realisation, so a Wilson interval over cycles understates
    the uncertainty in a bursty regime.  The run is the unit that is
    independent, so resample runs.
    """
    rng = random.Random(seed)
    n = len(per_run)
    if n == 0:
        return {"reps": 0, "n_runs": 0, "rate_ci95": [0.0, 0.0],
                "window_mean_ci95": [0.0, 0.0], "unit": "run"}
    rates = []
    wmeans = []
    for _ in range(reps):
        e = c = 0
        w = 0.0
        for _ in range(n):
            cc, ee, ww = per_run[rng.randrange(n)]
            c += cc
            e += ee
            w += ww
        rates.append(e / c if c else 0.0)
        wmeans.append(w / c if c else 0.0)
    rates.sort()
    wmeans.sort()

    def pct(a, q):
        k = int(round(q * (len(a) - 1)))
        return a[max(0, min(len(a) - 1, k))]

    return {"reps": reps, "n_runs": n, "unit": "run",
            "rate_ci95": [r6(pct(rates, 0.025)), r6(pct(rates, 0.975))],
            "window_mean_ci95": [r6(pct(wmeans, 0.025)),
                                 r6(pct(wmeans, 0.975))]}


def retransmit_delay(n, rng):
    """protocol.rs L1138-1156, stage-local retransmission index n."""
    exp = RT_N_CAP if float(n) > RT_N_CAP else float(n)
    return (RT_DELAY_BEGIN * (RT_DELAY_GROWTH ** exp) * RT_DELAY_JITTER
            * (rng.random() + 1.0))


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


# ------------------------------------------------------------------ channel
class Channel:
    """Loss process on the Rosenpass wire.

    mode "independent": each message is lost independently with prob p.
    mode "burst": two-state Markov channel, DOWN for mean `burst` seconds and
    UP for mean burst*(1-p)/p, so the stationary DOWN fraction is p and the
    mean burst length is `burst`.  A burst longer than a stale window is the
    regime that a per-message Bernoulli model cannot express.
    """

    def __init__(self, mode, p, burst_s, rng, block=None, reachable_at=None,
                 script=None):
        self.mode = mode
        self.script = list(script) if script is not None else None
        self.p = p
        self.burst = burst_s
        self.rng = rng
        self.block = block
        self.reachable_at = reachable_at
        self.state_up = True
        self.next_change = INF
        if mode == "burst" and 0.0 < p < 1.0:
            mean_up = burst_s * (1.0 - p) / p
            self.next_change = rng.expovariate(1.0 / mean_up)   # UP -> DOWN

    def _advance(self, t):
        while self.next_change <= t:
            if self.state_up:
                self.state_up = False
                self.next_change += self.rng.expovariate(1.0 / self.burst)
            else:
                self.state_up = True
                mean_up = self.burst * (1.0 - self.p) / max(self.p, 1e-12)
                self.next_change += self.rng.expovariate(1.0 / mean_up)

    def deliver(self, t):
        """True iff a message sent at t arrives."""
        if self.script is not None:
            # scripted channel: the caller supplies the exact delivery pattern,
            # in transmission order.  Used only by data/test_semantics.py.
            if not self.script:
                raise RuntimeError("scripted channel exhausted")
            return bool(self.script.pop(0))
        if self.block is not None:
            if self.block["kind"] == "perm" and t >= self.block["start"]:
                return False
            if self.block["kind"] == "transient" \
                    and self.block["start"] <= t < self.block["end"]:
                return False
        if self.reachable_at is not None and t < self.reachable_at:
            return False
        if self.p <= 0.0:
            return True
        if self.p >= 1.0:
            return False
        if self.mode == "burst":
            self._advance(t)
            return self.state_up
        return self.rng.random() >= self.p


# ============================================================== JOINT MODEL
def simulate_pair(cfg, rng):
    """Advance two Rosenpass control planes and derive their PSK timelines.

    Returns a dict with, per peer, the list of (time, psk value) writes, the
    intervals during which the two values agree/disagree, the erasure and crash
    events, and (for Scenario A) one record per refresh cycle.
    """
    run_end = cfg["run_seconds"]
    hard_end = cfg.get("hard_end", run_end)
    channel = Channel(cfg.get("channel", "independent"), cfg["loss"],
                      cfg.get("burst", BURST_MEAN_S), rng,
                      block=cfg.get("block"), reachable_at=cfg.get("reachable_at"),
                      script=cfg.get("script"))
    crash_rate_h = cfg.get("crash_rate", 0.0)
    crash_rate_s = crash_rate_h / 3600.0
    crash_mode = cfg.get("crash_mode")
    collect_cycles = bool(cfg.get("collect_cycles", False))
    semantics = cfg.get("semantics", "src")
    start_negotiated = bool(cfg.get("start_negotiated", True))
    log_mu = math.log(DOWNTIME_MEDIAN_S)
    log_sigma = DOWNTIME_SIGMA

    # ---- peer state
    alive = [True, True]
    next_crash = [INF, INF]
    restart_at = [INF, INF]
    has_session = [False, False]
    role = [None, None]                 # role of the CURRENT session
    retire_at = [INF, INF]
    die_at = [INF, INF]
    psk = [0, 0]                        # 0 = no PSK; >0 OSK id; <0 erasure id
    psk_hist = [[(0.0, 0)], [(0.0, 0)]]

    # ---- handshake (one object at a time)
    hs = None                           # dict or None

    next_osk_id = 1
    osk_time = {}                       # id -> install time (shared)
    value_kind = {}                     # id -> "osk" | "erased"
    psk_writes = 0
    erasures = 0
    handshakes = 0
    crash_events = []
    restart_events = []
    dead_intervals = {A_SIDE: [], B_SIDE: []}
    dead_open = [None, None]
    cycles = []
    cyc = None
    attempts_total = 0
    attempt_stage = [0, 0, 0]
    first_negotiation = None
    first_erasure = None
    trace = cfg.get("trace")

    if crash_rate_s > 0.0:
        if crash_mode == "paired":
            next_crash[0] = rng.expovariate(crash_rate_s)   # one shared clock
        else:
            next_crash[0] = rng.expovariate(crash_rate_s)
            next_crash[1] = rng.expovariate(crash_rate_s)

    def write_psk(side, value, t):
        psk[side] = value
        psk_hist[side].append((t, value))

    def start_cycle(t):
        nonlocal cyc, attempts_total, attempt_stage
        cycles_started = t
        cyc = {"start": t, "retire": t + RP_REKEY_AFTER_RESPONDER,
               "die": t + RP_REJECT_AFTER, "success": None, "erasure_at": None,
               "role": None, "att": [0, 0, 0], "id": None}
        attempts_total = 0
        attempt_stage = [0, 0, 0]
        return cycles_started

    if start_negotiated:
        osk_time[1] = 0.0
        value_kind[1] = "osk"
        next_osk_id = 2
        has_session = [True, True]
        role = ["responder", "initiator"]
        retire_at = [RP_REKEY_AFTER_RESPONDER, RP_REKEY_AFTER_INITIATOR]
        die_at = [RP_REJECT_AFTER, RP_REJECT_AFTER]
        write_psk(A_SIDE, 1, 0.0)
        write_psk(B_SIDE, 1, 0.0)
        first_negotiation = 0.0
        if collect_cycles:
            start_cycle(0.0)
            cyc["id"] = 0
            cyc["role"] = "responder"

    def initiate(side, t):
        nonlocal hs
        if hs is not None:
            return
        hs = {"initiator": side, "responder": None, "stage": 0, "phase": 0,
              "sender": side, "next_tx": t, "tx_count": 0, "created": t}

    if not start_negotiated:
        initiate(A_SIDE, 0.0)

    def send(name, t, other):
        """One transmission: draw the channel and record it when tracing.

        The trace is what data/test_semantics.py asserts against; it is off by
        default and costs nothing when it is None.
        """
        ok = alive[other] and channel.deliver(t)
        if trace is not None:
            trace.append((r6(t), name, bool(ok)))
        return ok

    iterations = 0
    while True:
        iterations += 1
        if iterations > 8_000_000:
            raise RuntimeError("simulation failed to terminate")

        # ---- next event
        nxt = INF
        kind = None
        for s in (A_SIDE, B_SIDE):
            if alive[s]:
                if next_crash[s] < nxt:
                    nxt, kind = next_crash[s], ("crash", s)
                if has_session[s] and retire_at[s] < nxt:
                    nxt, kind = retire_at[s], ("retire", s)
                if has_session[s] and die_at[s] < nxt:
                    nxt, kind = die_at[s], ("die", s)
            else:
                if restart_at[s] < nxt:
                    nxt, kind = restart_at[s], ("restart", s)
        if hs is not None and alive[hs["sender"]]:
            if hs["next_tx"] < nxt:
                nxt, kind = hs["next_tx"], ("tx", None)
            if hs["created"] + HS_EPOCH < nxt:
                nxt, kind = hs["created"] + HS_EPOCH, ("hs_expire", None)
        if kind is None:
            break
        if nxt > hard_end:
            break
        # Scenario A: let a cycle that is already in flight finish.
        if nxt >= run_end and not (collect_cycles and cyc is not None
                                   and cyc["success"] is None
                                   and cyc["erasure_at"] is None
                                   and cyc["start"] < run_end):
            break
        t = nxt

        if kind[0] == "crash":
            victims = [A_SIDE, B_SIDE] if crash_mode == "paired" else [kind[1]]
            for s in victims:
                if not alive[s]:
                    continue
                alive[s] = False
                dead_open[s] = t
                crash_events.append(t)
                restart_at[s] = t + rng.lognormvariate(log_mu, log_sigma)
                next_crash[s] = INF
            hs = None
            for s in victims:
                has_session[s] = False
                retire_at[s] = INF
                die_at[s] = INF
            continue

        if kind[0] == "restart":
            s = kind[1]
            alive[s] = True
            restart_events.append(t)
            if dead_open[s] is not None:
                dead_intervals[s].append((dead_open[s], t))
                dead_open[s] = None
            if crash_rate_s > 0.0 and crash_mode != "paired":
                next_crash[s] = t + rng.expovariate(crash_rate_s)
            elif crash_mode == "paired" and s == B_SIDE:
                next_crash[0] = t + rng.expovariate(crash_rate_s)
            has_session[s] = False
            retire_at[s] = INF
            die_at[s] = INF
            hs = None if hs is None else None
            initiate(s, t)
            continue

        if kind[0] == "retire":
            s = kind[1]
            retire_at[s] = INF                     # one retirement per session
            if hs is None:
                initiate(s, t)
            continue

        if kind[0] == "die":
            s = kind[1]
            erasures += 1
            psk_writes += 1
            if first_erasure is None:
                first_erasure = t
            v = -len(value_kind) - 1
            value_kind[v] = "erased"
            write_psk(s, v, t)
            has_session[s] = False
            retire_at[s] = INF
            die_at[s] = INF
            if collect_cycles and cyc is not None and cyc["erasure_at"] is None \
                    and cyc["success"] is None:
                cyc["erasure_at"] = t
            initiate(s, t)
            continue

        if kind[0] == "hs_expire":
            initiator = hs["initiator"] if hs else None
            hs = None
            if initiator is not None and alive[initiator]:
                initiate(initiator, t)
            continue

        # ---- kind[0] == "tx": one message crosses the wire
        s = hs["sender"]
        other = 1 - s
        done = False

        if semantics == "perstage":
            # The v3 abstraction, kept as a comparison arm: each of the three
            # messages is stored and retransmitted by its own sender on a
            # stage-local backoff.  protocol.rs does not do this -- only
            # InitHello (L740) and InitConf (L812) are stored -- so these
            # numbers are what a reader who assumes "three stages, three
            # timers" gets.  Kept in the tree on purpose: the difference
            # between the arms is one of the paper's results.
            ok = send("InitHello" if hs["stage"] == 0 else
                      ("RespHello" if hs["stage"] == 1 else "InitConf"), t, other)
            stage = hs["stage"]
            attempts_total += 1
            attempt_stage[stage] += 1
            if not ok:
                hs["next_tx"] = t + retransmit_delay(hs["tx_count"], rng)
                hs["tx_count"] += 1
                continue
            if stage == 0:                              # InitHello delivered
                hs["responder"] = other
                hs["stage"] = 1
                hs["sender"] = other
                hs["tx_count"] = 0
                hs["next_tx"] = t
                continue
            if stage == 1:                              # RespHello delivered
                hs["stage"] = 2
                hs["sender"] = hs["initiator"]
                hs["tx_count"] = 0
                hs["next_tx"] = t
                continue
            done = True
        else:
            # Source semantics (protocol.rs L740, L812): only InitHello and
            # InitConf are stored for retransmission.  RespHello is generated
            # on receipt of an InitHello and is never stored, so a lost
            # RespHello is recovered by the *next* InitHello, and that
            # recovery does not restart the initiation's backoff: the timer
            # was armed when the InitHello was sent and keeps its index.
            if hs["phase"] == 0:
                attempts_total += 1
                attempt_stage[0] += 1
                if not send("InitHello", t, other):
                    hs["next_tx"] = t + retransmit_delay(hs["tx_count"], rng)
                    hs["tx_count"] += 1
                    continue
                hs["responder"] = other
                attempts_total += 1
                attempt_stage[1] += 1
                if not send("RespHello", t, other):
                    # the reply is gone; the initiation timer is unchanged
                    hs["next_tx"] = t + retransmit_delay(hs["tx_count"], rng)
                    hs["tx_count"] += 1
                    continue
                # InitConf is sent at once and stored; store_msg_for_retransmission
                # resets tx_count to 0 (protocol.rs L1117-1127)
                hs["phase"] = 1
                hs["tx_count"] = 0
                attempts_total += 1
                attempt_stage[2] += 1
                if send("InitConf", t, other):
                    done = True
                else:
                    hs["next_tx"] = t + retransmit_delay(0, rng)
                    hs["tx_count"] = 1
                    continue
            else:
                attempts_total += 1
                attempt_stage[2] += 1
                if not send("InitConf", t, other):
                    hs["next_tx"] = t + retransmit_delay(hs["tx_count"], rng)
                    hs["tx_count"] += 1
                    continue
                done = True

        # the last message arrived: the handshake completes and both sides
        # install the same OSK
        initiator = hs["initiator"]
        responder = hs["responder"]
        hs = None
        handshakes += 1
        psk_writes += 1
        oid = next_osk_id
        next_osk_id += 1
        osk_time[oid] = t
        value_kind[oid] = "osk"
        write_psk(A_SIDE, oid, t)
        write_psk(B_SIDE, oid, t)
        for s2, r2 in ((initiator, "initiator"), (responder, "responder")):
            has_session[s2] = True
            role[s2] = r2
            retire_at[s2] = t + (RP_REKEY_AFTER_INITIATOR if r2 == "initiator"
                                 else RP_REKEY_AFTER_RESPONDER)
            die_at[s2] = t + RP_REJECT_AFTER
        if first_negotiation is None:
            first_negotiation = t
        if collect_cycles and cyc is not None and cyc["success"] is None:
            cyc["success"] = t
            cyc["role"] = role[initiator] and "initiator"
            cyc["att"] = list(attempt_stage)
            cyc["id"] = oid
            cycles.append(cyc)
            cyc = None
        if collect_cycles and cyc is None and t < run_end:
            start_cycle(t)
        continue

    # ---- close open state at the horizon
    for s in (A_SIDE, B_SIDE):
        if dead_open[s] is not None:
            dead_intervals[s].append((dead_open[s], run_end))
            dead_open[s] = None
        if has_session[s]:
            pass
    if collect_cycles and cyc is not None and cyc["success"] is None:
        # an unfinished cycle is reported as erased only if the erasure happened
        if cyc["erasure_at"] is not None:
            cyc["att"] = list(attempt_stage)
            cycles.append(cyc)
        cyc = None

    # ---- PSK timelines -> agreement intervals
    hist = []
    for s in (A_SIDE, B_SIDE):
        hist.extend(psk_hist[s])
    hist.sort()
    times = [0.0]
    for t, _ in hist:
        if t > times[-1] + 1e-12:
            times.append(t)
    times.append(run_end)

    h_times = [[x[0] for x in psk_hist[s]] for s in (A_SIDE, B_SIDE)]
    h_vals = [[x[1] for x in psk_hist[s]] for s in (A_SIDE, B_SIDE)]

    segments = []          # (a, b, kind, value, install_time)
    last = times[-1]
    for i in range(len(times) - 1):
        a = times[i]
        b = min(times[i + 1], run_end)
        if b <= a:
            continue
        va = h_vals[A_SIDE][bisect.bisect_right(h_times[A_SIDE], a + 1e-12) - 1]
        vb = h_vals[B_SIDE][bisect.bisect_right(h_times[B_SIDE], a + 1e-12) - 1]
        if va == 0 and vb == 0:
            segments.append((a, b, "classic", 0, None))
        elif va == vb:
            segments.append((a, b, "agree", va, osk_time.get(va)))
        else:
            segments.append((a, b, "disagree", None, None))

    def kind(k):
        return [(a, b) for a, b, kk, _, _ in segments if kk == k]

    agree = kind("agree")
    disagree = kind("disagree")
    classic = kind("classic")
    kappa_over = []
    for a, b, kk, v, t_inst in segments:
        if kk != "agree" or t_inst is None:
            continue
        ka = max(a, t_inst + RP_REJECT_AFTER)
        if ka < b:
            kappa_over.append((ka, b))

    agree = clip_intervals(agree, 0.0, run_end)
    disagree = clip_intervals(disagree, 0.0, run_end)
    classic = clip_intervals(classic, 0.0, run_end)
    kappa_over = clip_intervals(kappa_over, 0.0, run_end)
    dead_any = clip_intervals(dead_intervals[A_SIDE] + dead_intervals[B_SIDE],
                              0.0, run_end)

    return {
        "cycles": cycles,
        "agree": agree,
        "disagree": disagree,
        "classic": classic,
        "kappa_over": kappa_over,
        "dead_any": dead_any,
        "segments": segments,
        "osk_times": sorted(osk_time.values()),
        "psk_writes": psk_writes,
        "rp_handshakes": handshakes,
        "erasures": erasures,
        "crash_events": crash_events,
        "restart_events": restart_events,
        "first_negotiation_s": first_negotiation,
        "first_erasure_s": first_erasure,
        "psk_hist": psk_hist,
        "osk_time": osk_time,
    }


# ------------------------------------------------------------ wireguard plane
def simulate_wireguard_keypair(mismatch_intervals, horizon,
                               collect_failure_times=False):
    """Replay WireGuard keypair timers against the PSK-agreement timeline.

    A WireGuard handshake succeeds at an attempt instant iff the two configured
    PSKs agree there.  Keypair created at 0; rekey attempted at 120 s; retried
    every 5 s; destroyed at 180 s.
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
        failures += 1
        if collect_failure_times:
            fail_times.append(attempt)
        if down_start is None and attempt >= L + WG_REJECT_AFTER - eps:
            down_start = L + WG_REJECT_AFTER
        if idx == n_mm - 1 and mismatch[idx][1] >= horizon - eps:
            remaining = int(math.ceil((horizon - attempt) / WG_REKEY_TIMEOUT))
            extra = max(0, remaining - 1)
            failures += extra
            if collect_failure_times and extra:
                fail_times.extend(attempt + WG_REKEY_TIMEOUT * (i + 1)
                                  for i in range(extra))
            if down_start is None and L + WG_REJECT_AFTER < horizon:
                down_start = L + WG_REJECT_AFTER
            break
        attempt += WG_REKEY_TIMEOUT

    if down_start is not None:
        down_intervals.append((down_start, horizon))
    down_intervals = clip_intervals(down_intervals, 0.0, horizon)
    return {"creations": creations, "down_intervals": down_intervals,
            "failures": failures, "fail_times": fail_times}


def max_transport_key_age(creations, horizon):
    best = 0.0
    for i, created in enumerate(creations):
        nxt = creations[i + 1] if i + 1 < len(creations) else horizon
        valid_end = min(nxt, created + WG_REJECT_AFTER, horizon)
        best = max(best, valid_end - created)
    return best


# ============================================================== SCENARIO A
def epoch_arm_cycle(p, rng, run_end, cycles):
    """The v2 abstraction, kept only to measure the modelling error (F1).

    One attempt = three messages with joint success probability (1-p)**3 and a
    backoff index that grows monotonically across the whole handshake epoch.
    """
    msgs = 3
    t0 = 0.0
    while True:
        retire = t0 + RP_REKEY_AFTER_RESPONDER
        die = t0 + RP_REJECT_AFTER
        t = retire
        n = 0
        ok = False
        attempts = 0
        while True:
            attempts += 1
            if rng.random() < (1.0 - p) ** msgs:
                ok = True
                break
            t = t + retransmit_delay(n, rng)
            n += 1
            if t >= die:
                break
        if ok and t <= die:
            cycles.append({"start": t0, "retire": retire, "die": die,
                           "success": t, "erasure_at": None, "role": "responder",
                           "att": [attempts // 3, attempts // 3,
                                   attempts - 2 * (attempts // 3)]})
            t0 = t
        else:
            cycles.append({"start": t0, "retire": retire, "die": die,
                           "success": die + 1.0, "erasure_at": die,
                           "role": "responder",
                           "att": [attempts // 3, attempts // 3,
                                   attempts - 2 * (attempts // 3)]})
            # after an erasure the peer retries in successive epochs
            t0 = t
            while t0 < die:
                t0 = t + HS_EPOCH
                t = t0
        if retire >= run_end:
            break
        if len(cycles) > 5000:
            break
    return cycles


def scenario_a_rows(arm, loss, run_idx, levels, burst_s=None):
    arm_id = dict(ARMS)[arm]
    rng = random.Random(SEED + int(round(loss * 1000)) * 1_000_003
                        + arm_id * 10_000_019 + run_idx)
    run_end = SCENARIO_A_RUN_SECONDS
    if arm == "epoch":
        cycles = epoch_arm_cycle(loss, rng, run_end, [])
        mismatch = [(c["erasure_at"], min(c["success"], run_end))
                    for c in cycles if c["erasure_at"] is not None]
        wg = simulate_wireguard_keypair(mismatch, run_end, True)
        creations, fail_times = wg["creations"], wg["fail_times"]
        downs = wg["down_intervals"]
        down_starts = [d[0] for d in downs]
        rows = []
        for rec in cycles:
            if rec["retire"] >= run_end:
                continue
            erased = rec["erasure_at"] is not None
            succ = min(rec["success"], rec["die"])
            t_down = t_restore = -1.0
            dp_down = 0.0
            psk_mismatch = 0.0
            if erased:
                e = rec["erasure_at"]
                psk_mismatch = max(0.0, min(rec["success"], run_end) - e)
                kk = bisect.bisect_left(down_starts, e - 1e-9)
                if kk < len(downs) and downs[kk][0] <= succ + 1e-9:
                    t_down, t_restore = downs[kk]
                    dp_down = t_restore - t_down
            rows.append({
                "arm": arm, "loss": r6(loss), "run": run_idx,
                "cycle": len(rows), "role": rec["role"],
                "outcome": "erased" if erased else "rekeyed",
                "silent_window_s": r6(succ - rec["retire"]),
                "attempts": int(sum(rec["att"])),
                "att_stage0": int(rec["att"][0]),
                "att_stage1": int(rec["att"][1]),
                "att_stage2": int(rec["att"][2]),
                "psk_mismatch_s": r6(psk_mismatch),
                "dataplane_down_s": r6(dp_down),
                "composition_age_gt_180_s": r6(0.0),
                "key_age_s": r6(rec["die"] - rec["start"]),
                "wg_handshake_failures": 0,
                "distinct_decision_points": 1,
                "t_cycle_start_s": r6(rec["start"]),
                "t_retire_s": r6(rec["retire"]),
                "t_success_s": r6(rec["success"]),
                "t_erasure_s": r6(rec["erasure_at"]) if erased else -1.0,
                "t_wg_down_s": r6(t_down), "t_wg_restore_s": r6(t_restore),
                "wg_keypair_age_at_erasure_s": -1.0,
            })
        return rows

    cfg = {
        "loss": loss,
        "channel": "burst" if arm == "burst" else "independent",
        "semantics": "perstage" if arm == "perstage" else "src",
        "burst": BURST_MEAN_S if burst_s is None else burst_s,
        "run_seconds": run_end,
        "hard_end": run_end + 600.0,
        "start_negotiated": True,
        "crash_rate": 0.0,
        "crash_mode": None,
        "block": None,
        "reachable_at": None,
        "collect_cycles": True,
    }
    rp = simulate_pair(cfg, rng)
    cycles = rp["cycles"]
    horizon = run_end
    if cycles:
        horizon = max(horizon, max(c["start"] for c in cycles) + 400.0)
    wg = simulate_wireguard_keypair(rp["disagree"], horizon, True)
    creations = wg["creations"]
    fail_times = wg["fail_times"]
    downs = wg["down_intervals"]
    down_starts = [d[0] for d in downs]

    rows = []
    for k, rec in enumerate(cycles):
        if rec["retire"] >= run_end:
            continue
        start = rec["start"]
        retire = rec["retire"]
        die = rec["die"]
        erased = rec["erasure_at"] is not None
        succ = rec["success"] if rec["success"] is not None else die
        silent = min(succ, die) - retire
        if erased:
            erasure_at = rec["erasure_at"]
            psk_mismatch = max(0.0, succ - erasure_at)
            j = bisect.bisect_right(creations, erasure_at) - 1
            kp_age = erasure_at - creations[j] if j >= 0 else -1.0
            wg_fail = (bisect.bisect_left(fail_times, succ)
                       - bisect.bisect_left(fail_times, erasure_at))
            t_down = t_restore = -1.0
            dp_down = 0.0
            kk = bisect.bisect_left(down_starts, erasure_at - 1e-9)
            if kk < len(downs) and downs[kk][0] <= succ + 1e-9:
                t_down, t_restore = downs[kk]
                dp_down = t_restore - t_down
            composition_age = (t_down - erasure_at) if dp_down > 0 else psk_mismatch
            dp = 2 + max(0, bisect.bisect_left(creations, succ)
                         - bisect.bisect_right(creations, start))
            if dp_down > 0:
                dp += 1
        else:
            erasure_at = -1.0
            psk_mismatch = 0.0
            wg_fail = 0
            t_down = t_restore = -1.0
            dp_down = 0.0
            kp_age = -1.0
            composition_age = 0.0
            dp = 1 + max(0, bisect.bisect_left(creations, succ)
                         - bisect.bisect_right(creations, start))
        rows.append({
            "arm": arm, "loss": r6(loss), "run": run_idx, "cycle": k,
            "role": rec["role"] or "responder",
            "outcome": "erased" if erased else "rekeyed",
            "silent_window_s": r6(silent),
            "attempts": int(sum(rec["att"])),
            "att_stage0": int(rec["att"][0]),
            "att_stage1": int(rec["att"][1]),
            "att_stage2": int(rec["att"][2]),
            "psk_mismatch_s": r6(psk_mismatch),
            "dataplane_down_s": r6(dp_down),
            "composition_age_gt_180_s": r6(composition_age),
            "key_age_s": r6(die - start),
            "wg_handshake_failures": int(wg_fail),
            "distinct_decision_points": int(dp),
            "t_cycle_start_s": r6(start),
            "t_retire_s": r6(retire),
            "t_success_s": r6(rec["success"]) if rec["success"] else -1.0,
            "t_erasure_s": r6(erasure_at),
            "t_wg_down_s": r6(t_down), "t_wg_restore_s": r6(t_restore),
            "wg_keypair_age_at_erasure_s": r6(kp_age),
        })
    return rows


def run_scenario_a(out_path, runs, levels):
    cells = {}
    checks = {
        "max_silent_window_s": 0.0,
        "silent_window_within_cap": True,
        "erased_rows_total": 0,
        "attempts_min": 3,
    }
    with out_path.open("w", newline="\n", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=A_FIELDS, lineterminator="\n")
        writer.writeheader()
        for arm, _ in ARMS:
            for loss in levels:
                acc = {c: array.array("d") for c in A_METRIC_COLS}
                by_out = {o: {c: array.array("d") for c in A_BYOUT_COLS}
                          for o in ("rekeyed", "erased")}
                n_cycles = n_erased = 0
                per_run = []
                for run_idx in range(runs):
                    rows = scenario_a_rows(arm, loss, run_idx, levels)
                    n_cycles += len(rows)
                    n_e = sum(1 for r in rows if r["outcome"] == "erased")
                    per_run.append((len(rows), n_e,
                                    sum(float(r["silent_window_s"])
                                        for r in rows)))
                    for row in rows:
                        writer.writerow(row)
                        for c in A_METRIC_COLS:
                            acc[c].append(float(row[c]))
                        for c in A_BYOUT_COLS:
                            by_out[row["outcome"]][c].append(float(row[c]))
                        if row["outcome"] == "erased":
                            n_erased += 1
                            checks["erased_rows_total"] += 1
                        if row["silent_window_s"] > 60.0 + 1e-6:
                            checks["silent_window_within_cap"] = False
                        checks["max_silent_window_s"] = max(
                            checks["max_silent_window_s"],
                            float(row["silent_window_s"]))
                        checks["attempts_min"] = min(checks["attempts_min"],
                                                     int(row["attempts"]))
                cells["%s|%.2f" % (arm, loss)] = {
                    "arm": arm, "loss": r6(loss), "n_runs": runs,
                    "n_cycles": n_cycles,
                    "erasure_rate": wilson95(n_erased, n_cycles),
                    "erasure_rate_runlevel": dict(
                        bootstrap_runs(per_run, 1000,
                                       seed=SEED + int(round(loss * 1000))
                                       + 1000 * dict(ARMS)[arm]),
                        estimate=r6(n_erased / n_cycles if n_cycles else 0.0),
                        method="cluster bootstrap over runs, 1000 resamples, "
                               "percentile 95%"),
                    "totals": {"rows": n_cycles, "erased_rows": n_erased,
                               "attempts": int(sum(acc["attempts"])),
                               "dataplane_down_s": r6(sum(acc["dataplane_down_s"]))},
                    "metrics": {c: describe(acc[c]) for c in A_METRIC_COLS},
                    "metrics_by_outcome": {
                        o: {c: describe(v) for c, v in by_out[o].items()}
                        for o in ("rekeyed", "erased")},
                }
                print("  A %-6s p=%.2f: cycles=%d erased=%d meanW=%.2f"
                      % (arm, loss, n_cycles, n_erased,
                         cells["%s|%.2f" % (arm, loss)]["metrics"]
                         ["silent_window_s"]["mean"]))
    checks["max_silent_window_s"] = r6(checks["max_silent_window_s"])
    return {"cells": cells, "checks": checks}


BURST_SCAN_LEVELS = [1.0, 2.0, 5.0, 10.0, 20.0, 40.0, 80.0]
BURST_SCAN_LOSS = [0.10, 0.20, 0.30]


def run_burst_scan(out_path, runs, p_levels=None, burst_levels=None):
    """Scenario A on the source semantics, scanning the burst mean.

    The main grid fixes the burst mean at 10 s, which is one point on an axis
    the paper then talks about.  This scan is what makes the talk a
    measurement: same model, same per-message loss, burst mean from 1 s to
    80 s, so the only thing that changes is how long a bad patch lasts.
    """
    p_levels = p_levels or BURST_SCAN_LOSS
    burst_levels = burst_levels or BURST_SCAN_LEVELS
    cells = {}
    fields = ["burst", "loss", "run", "cycle", "outcome", "silent_window_s",
              "attempts"]
    with out_path.open("w", newline="\n", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for burst in burst_levels:
            for loss in p_levels:
                per_run = []
                wins = []
                n_cycles = n_erased = 0
                for run_idx in range(runs):
                    rows = scenario_a_rows("burst", loss, run_idx, p_levels,
                                           burst_s=burst)
                    wins.extend(float(r["silent_window_s"]) for r in rows)
                    n_cycles += len(rows)
                    n_e = 0
                    for row in rows:
                        writer.writerow({"burst": burst, "loss": r6(loss),
                                         "run": run_idx,
                                         "cycle": row["cycle"],
                                         "outcome": row["outcome"],
                                         "silent_window_s": row["silent_window_s"],
                                         "attempts": row["attempts"]})
                        if row["outcome"] == "erased":
                            n_e += 1
                    n_erased += n_e
                    per_run.append((len(rows), n_e,
                                    sum(float(r["silent_window_s"])
                                        for r in rows)))
                up_mean = burst * (1.0 - loss) / loss if loss > 0 else 0.0
                cells["burst=%.0f|%.2f" % (burst, loss)] = {
                    "burst_s": burst, "loss": r6(loss), "n_runs": runs,
                    "n_cycles": n_cycles,
                    "erasure_rate": wilson95(n_erased, n_cycles),
                    "erasure_rate_runlevel": dict(
                        bootstrap_runs(per_run, 1000,
                                       seed=SEED + int(burst) * 7919
                                       + int(loss * 1000)),
                        estimate=r6(n_erased / n_cycles if n_cycles else 0.0),
                        method="cluster bootstrap over runs, 1000 resamples"),
                    "channel": {"mean_down_s": burst, "mean_up_s": r6(up_mean),
                                "mean_cycle_s": r6(burst + up_mean)},
                    "metrics": {"silent_window_s": describe(wins)},
                }
                print("  burst %4.0fs p=%.2f: cycles=%d erased=%d"
                      % (burst, loss, n_cycles, n_erased))
    return {"cells": cells}


# ============================================================== SCENARIO B
def persistent_shortcut(run_end):
    return {"cycles": [], "agree": [(0.0, run_end)], "disagree": [],
            "classic": [(0.0, run_end)], "kappa_over": [], "dead_any": [],
            "segments": [(0.0, run_end, "classic", 0, None)],
            "osk_times": [], "psk_writes": 0, "rp_handshakes": 0,
            "erasures": 0, "crash_events": [], "restart_events": [],
            "first_negotiation_s": None, "first_erasure_s": None,
            "psk_hist": [[(0.0, 0)], [(0.0, 0)]], "osk_time": {}}


def scenario_b_row(label, loss, q_persist, q_transient, crash_rate, crash_mode,
                   block_kind, run_idx):
    rng = random.Random("%d-%s-%d" % (SEED, label, run_idx))
    run_end = SCENARIO_B_RUN_SECONDS

    u = rng.random()
    drawn_persistent = u < q_persist
    drawn_transient = (not drawn_persistent) and (u < q_persist + q_transient)
    never = drawn_persistent or drawn_transient
    reachable_at = None
    if drawn_transient:
        reachable_at = rng.expovariate(1.0 / NEVER_TRANSIENT_MEAN_S)
    block = None
    block_start = block_end = -1.0
    if block_kind == "perm":
        block = {"kind": "perm", "start": RPBLOCK_PERM_START_S}
        block_start = RPBLOCK_PERM_START_S
    elif block_kind == "transient":
        bs = rng.random() * run_end
        bd = rng.expovariate(1.0 / RPBLOCK_TRANSIENT_MEAN_S)
        block = {"kind": "transient", "start": bs, "end": bs + bd}
        block_start, block_end = bs, bs + bd

    if drawn_persistent:
        rp = persistent_shortcut(run_end)
    else:
        cfg = {
            "loss": loss, "channel": "independent", "burst": BURST_MEAN_S,
            "run_seconds": run_end, "hard_end": run_end,
            "start_negotiated": not never,
            "crash_rate": crash_rate, "crash_mode": crash_mode,
            "block": block, "reachable_at": reachable_at,
            "collect_cycles": False,
        }
        rp = simulate_pair(cfg, rng)

    wg = simulate_wireguard_keypair(rp["disagree"], run_end, False)
    forwarding = complement(wg["down_intervals"], 0.0, run_end)
    classic = clip_intervals(rp["classic"], 0.0, run_end)
    kappa = clip_intervals(rp["kappa_over"], 0.0, run_end)
    disagree = clip_intervals(rp["disagree"], 0.0, run_end)
    dead_any = clip_intervals(rp["dead_any"], 0.0, run_end)

    classic_fwd = inter_len(intersect2(forwarding, classic))
    kappa_fwd = inter_len(intersect2(forwarding, kappa))
    mismatch_fwd = inter_len(intersect2(forwarding, disagree))
    down = inter_len(wg["down_intervals"])
    down_intervals = clip_intervals(wg["down_intervals"], 0.0, run_end)

    # crash -> outage conversion: a down interval that starts within 400 s of a
    # crash while the PSKs disagree is an outage caused by that crash.
    n_crash = len(rp["crash_events"])
    n_crash_out = 0
    if n_crash and down_intervals:
        starts = [d[0] for d in down_intervals]
        mm = disagree
        for c in rp["crash_events"]:
            k = bisect.bisect_left(starts, c)
            if k < len(starts) and starts[k] - c <= 400.0:
                # the outage must coincide with a PSK disagreement
                t_dn = starts[k]
                if any(a <= t_dn + 1e-9 and b >= t_dn - 1e-9 for a, b in mm):
                    n_crash_out += 1

    n_erase = rp["erasures"]
    # An outage is attributed to an erasure when it starts within one keypair
    # lifetime of the moment the two PSKs began to disagree.
    mm_starts = [a for a, b in disagree]
    n_erase_out = 0
    for d in down_intervals:
        k = bisect.bisect_right(mm_starts, d[0])
        if k > 0 and d[0] - mm_starts[k - 1] <= WG_REJECT_AFTER + 5.0:
            n_erase_out += 1

    fwd_starts = [a for a, b in forwarding]
    max_psk_age = 0.0
    for a, b, kk, _v, t_inst in rp.get("segments", []):
        if kk != "agree" or t_inst is None:
            continue
        k = bisect.bisect_right(fwd_starts, b - 1e-9) - 1
        if k < 0:
            continue
        if forwarding[k][1] <= a + 1e-9:
            continue
        max_psk_age = max(max_psk_age, b - t_inst)

    wg_replacements = len(wg["creations"]) - 1
    dp = rp["psk_writes"] + wg_replacements
    recovery = -1.0
    if reachable_at is not None and rp["first_negotiation_s"] is not None \
            and rp["first_negotiation_s"] >= reachable_at:
        recovery = rp["first_negotiation_s"] - reachable_at

    block_to_erase = block_to_down = erase_to_down = -1.0
    if block_start >= 0.0 and rp["first_erasure_s"] is not None \
            and rp["first_erasure_s"] >= block_start:
        block_to_erase = rp["first_erasure_s"] - block_start
    if block_start >= 0.0 and down_intervals:
        d0 = down_intervals[0][0]
        if d0 >= block_start:
            block_to_down = d0 - block_start
            if rp["first_erasure_s"] is not None and d0 >= rp["first_erasure_s"]:
                erase_to_down = d0 - rp["first_erasure_s"]

    return {
        "scenario": label, "run": run_idx,
        "mode": "never_negotiated" if never else "negotiated",
        "loss": r6(loss),
        "classic_pq_unprotected_s": r6(classic_fwd),
        "kappa_gt180_s": r6(kappa_fwd),
        "mismatch_forwarding_s": r6(mismatch_fwd),
        "dataplane_down_s": r6(down),
        "transport_key_age_gt_180_s": r6(
            max(0.0, max_transport_key_age(wg["creations"], run_end) - 180.0)),
        "frozen_s": r6(inter_len(dead_any)),
        "silent_s": r6(classic_fwd + kappa_fwd + mismatch_fwd),
        "max_psk_age_s": r6(max_psk_age),
        "max_transport_key_age_s": r6(
            max_transport_key_age(wg["creations"], run_end)),
        "psk_writes": int(rp["psk_writes"]),
        "wg_keypair_replacements": int(wg_replacements),
        "distinct_decision_points": int(dp),
        "n_crashes": int(n_crash),
        "n_crashes_with_outage": int(n_crash_out),
        "n_erasures": int(n_erase),
        "erasures_with_outage": int(n_erase_out),
        "max_single_psk_age_s": r6(max_psk_age),
        "never_mode": 1 if never else 0,
        "recovery_s": r6(recovery),
        "block_to_erasure_s": r6(block_to_erase),
        "erasure_to_dataplane_down_s": r6(erase_to_down),
        "block_to_dataplane_down_s": r6(block_to_down),
        "echo": "",
    }


B_RAW_FIELDS = [
    "scenario", "run", "mode", "loss", "classic_pq_unprotected_s",
    "kappa_gt180_s", "mismatch_forwarding_s", "dataplane_down_s",
    "transport_key_age_gt_180_s", "frozen_s", "silent_s", "max_psk_age_s",
    "max_transport_key_age_s", "psk_writes", "wg_keypair_replacements",
    "distinct_decision_points", "n_crashes", "n_crashes_with_outage",
    "n_erasures", "erasures_with_outage", "max_single_psk_age_s",
    "never_mode", "recovery_s", "block_to_erasure_s",
    "erasure_to_dataplane_down_s", "block_to_dataplane_down_s", "echo",
]


def run_scenario_b(out_path, runs):
    configs = {}
    with out_path.open("w", newline="\n", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=B_RAW_FIELDS, lineterminator="\n")
        writer.writeheader()
        for (label, loss, qp, qt, cr, cmode, bkind) in CONFIG_B:
            rows = []
            for run_idx in range(runs):
                row = scenario_b_row(label, loss, qp, qt, cr, cmode, bkind,
                                     run_idx)
                writer.writerow(row)
                rows.append(row)
            metrics = {}
            for key in B_METRIC_COLS:
                metrics[key] = describe([r[key] for r in rows])
            realised = sum(r["never_mode"] for r in rows) / len(rows)
            configs[label] = {
                "loss": loss, "nominal_q_persistent": qp,
                "nominal_q_transient": qt, "crash_rate": cr,
                "crash_mode": cmode, "block_kind": bkind,
                "n_runs": runs,
                "realized_never_negotiated_fraction": r6(realised),
                "metrics": metrics,
                "mean_hours": {k: r6(v["mean"] / 3600.0)
                               for k, v in metrics.items()},
                "raw_means": {k: r6(v["mean"]) for k, v in metrics.items()},
            }
            print("  B %-24s noPQ=%5.2fh kappa=%5.2fh mm=%5.2fh down=%5.2fh"
                  % (label,
                     configs[label]["mean_hours"]["classic_pq_unprotected_s"],
                     configs[label]["mean_hours"]["kappa_gt180_s"],
                     configs[label]["mean_hours"]["mismatch_forwarding_s"],
                     configs[label]["mean_hours"]["dataplane_down_s"]))
    return {"configs": configs}


# ------------------------------------------------------------------- main
def build_meta(runs_a, runs_b, levels, elapsed, smoke):
    return {
        "script": "data/sim_v3.py",
        "model": "two-sided, stage-accurate joint Rosenpass/WireGuard model",
        "warning": "output of an abstract model, not a measurement",
        "seed": SEED,
        "smoke": bool(smoke),
        "elapsed_s": r6(elapsed),
        "scenario_a": {"runs_per_cell": runs_a, "loss_levels": levels,
                       "arms": [a for a, _ in ARMS],
                       "burst_mean_s": BURST_MEAN_S},
        "scenario_b": {"runs_per_config": runs_b},
        "constants": {
            "rp_rekey_after_responder_s": RP_REKEY_AFTER_RESPONDER,
            "rp_rekey_after_initiator_s": RP_REKEY_AFTER_INITIATOR,
            "rp_reject_after_s": RP_REJECT_AFTER,
            "hs_epoch_s": HS_EPOCH,
            "wg_rekey_after_s": WG_REKEY_AFTER,
            "wg_reject_after_s": WG_REJECT_AFTER,
            "wg_rekey_timeout_s": WG_REKEY_TIMEOUT,
            "downtime_median_s": DOWNTIME_MEDIAN_S,
            "downtime_sigma": DOWNTIME_SIGMA,
            "downtime_mean_s": r6(DOWNTIME_MEAN_S),
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--only", choices=["a", "b"], default=None)
    ap.add_argument("--ext", action="store_true",
                    help="scenario A on the extended grid 40/50 %% (sensitivity)")
    ap.add_argument("--burst-scan", action="store_true",
                    help="scan the burst mean at fixed per-message loss")
    args = ap.parse_args()

    here = pathlib.Path(__file__).resolve().parent
    out = pathlib.Path(args.out_dir) if args.out_dir else here
    out.mkdir(parents=True, exist_ok=True)

    runs_a = 12 if args.smoke else SCENARIO_A_RUNS
    runs_b = 5 if args.smoke else SCENARIO_B_RUNS
    if args.smoke:
        levels = [0.0, 0.30]
    elif args.ext:
        levels = LOSS_LEVELS_EXT
    else:
        levels = LOSS_LEVELS
    scen_a_name = "refresh_v3_ext.csv" if args.ext else "refresh_v3.csv"

    if args.burst_scan:
        t0 = time.time()
        summary = {"burst_scan": run_burst_scan(out / "burst_v3.csv", runs_a)}
        summary["meta"] = build_meta(runs_a, runs_b, LOSS_LEVELS, 0.0,
                                     args.smoke)
        summary["meta"]["burst_scan"] = {"levels": BURST_SCAN_LEVELS,
                                         "loss": BURST_SCAN_LOSS}
        elapsed = time.time() - t0
        if not args.smoke:
            (out / "burst_v3_summary.json").write_text(
                json.dumps(summary, indent=1, sort_keys=True) + "\n",
                encoding="utf-8", newline="\n")
        print("done in %.1f s" % elapsed)
        return

    t0 = time.time()
    summary = {}
    if args.only in (None, "a"):
        summary["scenario_a"] = run_scenario_a(out / scen_a_name,
                                               runs_a, levels)
        summary["scenario_a"].update(
            build_meta(runs_a, runs_b, levels, 0.0, args.smoke)["scenario_a"])
    if args.only in (None, "b"):
        summary["scenario_b"] = run_scenario_b(out / "downgrade_v3.csv",
                                               runs_b)
    elapsed = time.time() - t0
    meta = build_meta(runs_a, runs_b, levels, elapsed, args.smoke)
    summary["meta"] = meta

    if not args.smoke:
        (out / "sim_v3_summary.json").write_text(
            json.dumps(summary, indent=1, sort_keys=True) + "\n",
            encoding="utf-8", newline="\n")
    print("done in %.1f s" % elapsed)


if __name__ == "__main__":
    main()
