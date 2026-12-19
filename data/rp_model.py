#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""rp_model.py -- source-derived two-peer Rosenpass/WireGuard refresh model (v4).

THIS IS THE OUTPUT OF AN ABSTRACT MODEL, NOT A MEASUREMENT OF A DEPLOYMENT.

Source pin: Rosenpass v0.2.3, commit 512fe426be9281366d92a910d391fe8ddd72bd10
(tmp/rp-src).  Line numbers below are from that tree.

WHAT IS SOURCE-FAITHFUL HERE (review item 1 + item 4)

* Only InitHello and InitConf are stored/retransmitted.  The only
  `store_msg_for_retransmission` call sites are `initiate_handshake`
  (protocol.rs L740, InitHello) and the RespHello branch of `handle_msg`
  (L811-812, InitConf).  `handle_init_hello` (L1450-1511) sends a RespHello and
  `handle_init_conf` (L1609-1687) sends an EmptyData; neither is stored and the
  responder has no per-peer handshake object at all for an incoming handshake
  (no `IniHsPtr` is inserted on the responder path).  A lost RespHello is
  therefore recovered by the NEXT InitHello retransmission (the initiator's
  stored message is still InitHello), which makes the responder emit a FRESH
  RespHello with a new biscuit; the initiator's InitHello backoff index is NOT
  reset.  A lost InitConf is recovered by the initiator's own InitConf
  retransmission; a lost EmptyData is recovered by an InitConf retransmission,
  which the responder answers with a duplicate EmptyData ack without
  installing/writing the OSK again (biscuit_no > biscuit_used guard,
  L1634-1646; `handle_resp_conf` clears the handshake at L1727).
* `store_msg_for_retransmission` (L1117-1127) copies the message, sets
  `tx_count = 0` and calls `register_retransmission` (L1138-1156), which uses
  the CURRENT `tx_count` for the delay and then increments it.  So the first
  retry is after delay(0) in [0.25,0.5) s, the next after delay(1) in
  [0.5,1.0) s, ..., realised cap [5,10) s.  Storing InitConf resets the index.
* Roles/timers: responder retire = created+120 s, initiator retire =
  created+130 s, die = created+180 s (protocol.rs L108-110, L653-655,
  L663-682).  A handshake dies at created+180 s (L654) and retire == die
  (L649-651), so no fresh initiation while an outgoing handshake is alive.
  `handle_resp_hello` inserts the initiator session (L1601-1604);
  `handle_init_conf` inserts the responder session (L1639-1640).
* Erasure: at session die while alive, the session is removed and the app
  writes `SymKey::random()` via `output_key(..., Stale, ...)` (app_server.rs
  L539-540, L589-657).  No erasure on crash/exit.
* Output/write timing (app_server.rs L553-585, L589-657): after `handle_msg`,
  the response is sent, then `output_key(Exchanged)` is called for the peer
  returned in `exchanged_with`; the message handling sets `exchanged=true` on
  RespHello receipt (initiator, L813) and on a NEW-biscuit InitConf receipt
  (responder, L1646).  Hence the initiator writes the OSK at RespHello receipt
  and the responder at InitConf receipt (one-way latency later with L=0.5 s).
  `output_key` spawns `wg` asynchronously and waits in a detached thread; the
  event loop does not wait (L628-654).  The model therefore has a write
  pipeline: delayed/failed writes, completion-time ordering per peer and
  reorder counting.
* RP handshakes are authenticated with the static RP PSK, not with the
  rotating WireGuard PSK; they are independent of the current WG PSK values.
* The `initiation_requested` guard (L1084-1092, reset at L383) is effectively
  per poll; initiation fires when the peer is alive, its session is absent or
  past retire_at, and it has no live outgoing handshake.

DELIBERATE ABSTRACTIONS (stated in the paper as well)

1. At most ONE handshake object is in flight at a time.  If two peers would
   initiate at the same instant, A (side 0) wins, the loser is counted in
   `suppressed_initiation`, and the loser retries when the handshake clears.
   This abstracts the source's concurrent-initiator/collision path.  With
   cfg["single_initiator"]=True only A may initiate (the E7-style regime);
   B can still respond and still retires/erases its own session.
2. Biscuit crypto is abstracted to a monotone biscuit number plus the
   responder generation that created it; a biscuit is valid only inside the
   responder daemon generation that issued it, and a new InitConf installs a
   session iff its biscuit number is greater than `biscuit_used` (equal =
   duplicate ack only, smaller = ignored, as `load_biscuit` L1355-1358
   rejects).  A responder restart clears the biscuit table and `biscuit_used`.
3. WG handshake internals and data-plane loss are not modelled; the WG
   keypair timeline is replayed against the PSK disagreement timeline
   (`simulate_wireguard_keypair`): keypair created at 0, rekey attempted at
   created+120, retried every 5 s while failing, first attempt outside
   disagreement creates a new keypair, old keypair rejected at created+180;
   down intervals = [reject, next successful creation).  N.B. a WG attempt at
   the exact instant a disagreement begins is treated as failing (the
   disagreement interval is [start, end)).  Rekey is initiator-driven in the
   kernel with jitter; the replay is a deterministic approximation.
4. Crash = daemon-level stop, not host reboot: daemon state (session,
   handshake, biscuit table, initiation) is lost; the kernel keeps the last
   PSK; the kernel WG module keeps running.  Writes already issued before a
   crash still complete (the detached `wg` child is not killed); no new write
   is issued by the crash.  `crash_mode="independent"`: per-peer Poisson clock
   at `crash_rate` per hour of uptime, own log-normal downtime draw per peer.
   `crash_mode="paired"`: one clock for the pair at `crash_rate` per hour of
   uptime, one shared downtime draw, both restart together, counted ONCE in
   `n_crashes`.  Rates are per hour of uptime, so the observed count is below
   rate*24h when downtime is non-negligible.
5. Erasure writes a fresh unique random value per session death (`kind =
   "erased"`); an erasure write that fails or is delayed leaves the old value
   in the kernel until the write is applied.
6. One-way message latency L (default 0.5 s, RTT 1 s): send at t -> arrival
   event at t+L.  Loss/block/reachability is decided at send time; the
   receiver must be alive at arrival.  A message whose sender crashes after
   sending still arrives and is processed against the receiver's state (the
   source has no sender-state binding on the wire beyond ids/biscuits).
7. The channel can be independent Bernoulli per message, or a two-state
   Markov burst channel (mean DOWN `beta`, mean UP `beta*(1-p)/p`, stationary
   down fraction p).  `phase="stationary"` draws the initial state UP with
   prob 1-p and the residual duration from that state's exponential;
   `phase="up"` starts UP (old convention, used only for the phase sensitivity).
8. Control-port block: all RP messages lost while the block applies at send
   time (`perm` from `start`; `transient` on [start,end)).  `reachable_at`:
   all RP messages lost before that instant.

CONSEQUENCE OF L=0.5 s THAT THE OLD (L=0) MODEL MISSED

The first InitHello retry is scheduled at send+[0.25,0.5) s while the
RespHello cannot arrive before send+2L = 1.0 s.  The initiator has no delivery
feedback, so with L=0.5 s a clean handshake carries spurious retransmissions:
InitHello ~2.25, RespHello ~2.25 (a fresh one per delivered InitHello),
InitConf ~2.25, EmptyData ~2.25 (mean 9.0 transmissions), even at p=0.  W
(stale window) is still 1.5 s at p=0 (InitConf arrives at retire+3L).  At L=0
the model gives exactly 4 transmissions and W=0.  Retransmission timers are
NOT suppressed until loss is detected (there is no loss detection).

Same-timestamp event tie order: write applies (earlier issue first) < message
arrivals (send order) < crash < restart < session retire < session die <
handshake expire < handshake retransmission.  Initiation is considered after
eligibility-changing events; if the run is closing at t, no new handshake is
started at t.

METRICS (see the constants above)

* PSK timeline segments from applied writes: classic (both 0), agree (equal
  OSK id), disagree (otherwise).  Every refresh has a split-write transient
  disagreement of about L (initiator writes at RespHello receipt, responder at
  InitConf receipt); `disagree` intervals are classified by the write that
  started them: "handshake_split" (an OSK write that the other peer matches
  with the same OSK at the end of the interval), "osk_stuck" (never matched),
  or "erasure".  `mismatch_stuck_*` = erasure + osk_stuck.
* osk_age_i(t) = t - install_i for the peer's current value while it is an
  OSK; kappa(t) = t - min(install_A, install_B) while agree.
* `kappa_gt180_s` = length of (agree & kappa>180 & forwarding).
  `max_kappa_s` = max kappa over (agree & forwarding).
  `osk_age_gt180_s` = length of union over peers of {current value is OSK and
  age > 180} (no forwarding filter); `max_osk_age_s` likewise.
* Scenario A cycle W: t_retire is the earliest retirement deadline of the two
  sessions installed by the handshake that started the cycle (initial: 120 s);
  W = min(next completion, first erasure, cycle end) - t_retire, clipped >= 0.
  With split session creation (initiator at RespHello receipt = completion - L)
  the maximum possible W is 60 - L = 59.5 s < 60 s.
"""

from __future__ import annotations

import bisect
import heapq
import math
import random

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

DEFAULT_LATENCY = 0.5
DOWNTIME_MEDIAN_S = 300.0
DOWNTIME_SIGMA = 0.8

A_SIDE, B_SIDE = 0, 1
SIDE_NAME = ("A", "B")

INF = float("inf")
EPS = 1e-9

# same-timestamp event priorities (lower first)
PRIO_WRITE = 0
PRIO_ARRIVAL = 10
PRIO_CRASH = 20
PRIO_RESTART = 30
PRIO_RETIRE = 40
PRIO_DIE = 50
PRIO_HS_EXPIRE = 55
PRIO_HS_TX = 60

# write-pipeline defaults
REORDER_WINDOW_S = 2.0        # "two close writes" to the same peer
REORDER_EXTRA_S = 2.6         # guarantees the earlier write completes after the later


# ------------------------------------------------------------------ helpers
def r6(x):
    return 0.0 if x == 0 else round(float(x), 6)


def retransmit_delay(n, rng):
    """protocol.rs L1138-1156: delay indexed by the stage-local tx_count."""
    exp = RT_N_CAP if float(n) > RT_N_CAP else float(n)
    return (RT_DELAY_BEGIN * (RT_DELAY_GROWTH ** exp) * RT_DELAY_JITTER
            * (rng.random() + 1.0))


def make_rngs(base):
    """Independent RNG streams so write-fault / downtime settings are paired.

    Only the "write" stream changes between (D,f) settings and only the
    "system" stream changes between downtime-sigma settings; channel, retrans
    and setup streams are identical for the same base seed.
    """
    return {k: random.Random("%s|%s" % (base, k))
            for k in ("channel", "system", "retrans", "write", "setup", "epoch")}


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
    sd = (sum((v - mean) ** 2 for v in vals) / (n - 1)) ** 0.5 if n > 1 else 0.0
    return dict(n=n, mean=r6(mean), sd=r6(sd),
                ci95_half_width=r6(1.96 * sd / math.sqrt(n)),
                min=r6(vals[0]), median=r6(quantile(vals, 0.5)),
                p95=r6(quantile(vals, 0.95)), max=r6(vals[-1]))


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
    """Loss process on the Rosenpass wire; loss is decided at SEND time.

    mode "independent": each message is lost independently with prob p.
    mode "burst": two-state Markov; DOWN ~ Exp(beta), UP ~ Exp(beta*(1-p)/p),
    so stationary DOWN fraction is p and mean burst length is beta.
    `init`: "stationary" (UP w.p. 1-p, residual exponential) or "up".
    `block`: {"kind":"perm","start":s} or
             {"kind":"transient","start":s,"end":e}.
    `reachable_at`: all messages sent before that instant are lost.
    """

    def __init__(self, mode="independent", p=0.0, beta=10.0, init="stationary",
                 rng=None, block=None, reachable_at=None):
        self.mode = mode
        self.p = float(p)
        self.beta = float(beta)
        self.rng = rng
        self.block = block
        self.reachable_at = reachable_at
        self.state_up = True
        self.next_change = INF
        if mode == "burst" and 0.0 < self.p < 1.0:
            if self.rng is None:
                self.rng = random.Random(0)
            mean_up = self.beta * (1.0 - self.p) / self.p
            if init == "stationary":
                if self.rng.random() < self.p:
                    self.state_up = False
                    self.next_change = self.rng.expovariate(1.0 / self.beta)
                else:
                    self.state_up = True
                    self.next_change = self.rng.expovariate(1.0 / mean_up)
            else:                                  # "up" (old convention)
                self.state_up = True
                self.next_change = self.rng.expovariate(1.0 / mean_up)

    def _advance(self, t):
        while self.next_change <= t:
            if self.state_up:
                self.state_up = False
                self.next_change += self.rng.expovariate(1.0 / self.beta)
            else:
                self.state_up = True
                mean_up = self.beta * (1.0 - self.p) / max(self.p, 1e-12)
                self.next_change += self.rng.expovariate(1.0 / mean_up)

    def allow(self, t, msg_type=None, hs_id=None):
        if self.mode == "burst" and 0.0 < self.p < 1.0:
            self._advance(t)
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
            return self.state_up
        return self.rng.random() >= self.p


# ============================================================== PAIR MODEL
class PairSimulation:
    """Event-driven two-peer RP handshake machine + PSK write pipeline."""

    def __init__(self, cfg, rngs):
        self.cfg = cfg
        self.rngs = rngs
        self.run_end = float(cfg.get("run_seconds", 3600.0))
        self.scenario = cfg.get("scenario", "b")           # "a" or "b"
        if cfg.get("hard_end") is not None:
            self.hard_end = float(cfg["hard_end"])
        else:
            self.hard_end = self.run_end + 600.0 if self.scenario == "a" else self.run_end
        self.latency = float(cfg.get("latency", DEFAULT_LATENCY))
        self.arm = cfg.get("arm", "src")                   # "src" or "perstage"
        self.start_negotiated = bool(cfg.get("start_negotiated", True))
        # Single-initiator arm: only A may initiate (B can still respond).
        # Default False preserves the two-sided role-alternating model.
        self.single_initiator = bool(cfg.get("single_initiator", False))

        self.crash_rate_h = float(cfg.get("crash_rate", 0.0) or 0.0)
        self.crash_mode = cfg.get("crash_mode")
        if self.crash_rate_h <= 0.0:
            self.crash_mode = None
        self.downtime_median = float(cfg.get("downtime_median", DOWNTIME_MEDIAN_S))
        self.downtime_sigma = float(cfg.get("downtime_sigma", DOWNTIME_SIGMA))

        self.write_delay_max = float(cfg.get("write_delay_max", 0.0))
        self.write_fail_prob = float(cfg.get("write_fail_prob", 0.0))
        self.reorder_mode = bool(cfg.get("reorder_mode", False))
        self.reorder_window = float(cfg.get("reorder_window", REORDER_WINDOW_S))
        self.reorder_extra = float(cfg.get("reorder_extra", REORDER_EXTRA_S))

        ch_obj = cfg.get("channel_obj")
        if ch_obj is not None:
            self.channel = ch_obj
        else:
            self.channel = Channel(
                mode=cfg.get("channel", "independent"),
                p=float(cfg.get("loss", 0.0)),
                beta=float(cfg.get("beta", 10.0)),
                init=cfg.get("phase", "stationary"),
                rng=rngs["channel"],
                block=cfg.get("block"),
                reachable_at=cfg.get("reachable_at"))

        self.rng_sys = rngs["system"]
        self.rng_retrans = rngs["retrans"]
        self.rng_write = rngs["write"]

        # ---- state
        self.heap = []
        self._seq = 0
        init_val = 1 if self.start_negotiated else 0
        init_kind = "osk" if self.start_negotiated else "classic"
        self.peers = [self._new_peer(0, init_val, init_kind),
                      self._new_peer(1, init_val, init_kind)]
        self.next_sid = 0
        self.next_hs_id = 0
        self.next_osk_id = 2 if self.start_negotiated else 1
        self.next_erased_id = -1
        self.biscuit_ctr = 0

        self.hs = None
        self.hs_created = {}
        self.hs_t_resp = {}
        self.tx_log = []
        self.tx_counts = {}

        self.writes = []
        self.applied_writes = []
        self.write_seq = 0
        self.psk_writes = 0
        self.psk_writes_osk = 0
        self.psk_writes_erased = 0
        self.write_failures = 0
        self.reorder_pushes = 0
        self.write_reorders = 0
        self.write_close_pairs = 0

        self.completions = []
        self.erasure_events = []
        self.crash_events = []
        self.retire_events = []
        self.hs_expirations = 0
        self.suppressed_initiation = 0
        self.hs_cleared_by_crash = 0
        self.hs_aborted = 0
        self.duplicate_initconfs = 0
        self.ignored_messages = 0
        self.dropped_dead = 0

        self._stop_now = None
        self.open_cycle_start = 0.0
        self.last_t = 0.0

        # ---- initial condition
        if self.start_negotiated:
            self._install_session(A_SIDE, "initiator", 0.0, None, 1)
            self._install_session(B_SIDE, "responder", 0.0, None, 1)

        # ---- crash clocks (per unit uptime)
        if self.crash_rate_h > 0.0:
            rate_s = self.crash_rate_h / 3600.0
            if self.crash_mode == "paired":
                self._schedule(self.rng_sys.expovariate(rate_s), PRIO_CRASH,
                               "pair_crash", {})
            else:
                for s in (A_SIDE, B_SIDE):
                    self._schedule(self.rng_sys.expovariate(rate_s), PRIO_CRASH,
                                   "crash", {"side": s})

        if not self.start_negotiated:
            self.consider_initiation(0.0)

    # ---- infrastructure
    def _new_peer(self, side, init_val, init_kind):
        return {"side": side, "alive": True, "session": None,
                "psk": init_val, "psk_kind": init_kind, "install_t": 0.0,
                "psk_hist": [(0.0, init_val, init_kind)],
                "gen": 0, "biscuits": {}, "biscuit_used": 0,
                "resp_tx": None, "dead_open": None, "dead_intervals": []}

    def _schedule(self, t, prio, kind, payload):
        self._seq += 1
        heapq.heappush(self.heap, (t, prio, self._seq, kind, payload))

    def _draw_downtime(self):
        if self.downtime_sigma <= 0.0:
            return self.downtime_median
        return self.rng_sys.lognormvariate(math.log(self.downtime_median),
                                           self.downtime_sigma)

    # ---- writes
    def _issue_psk_write(self, side, value, kind, t):
        self.write_seq += 1
        w = {"seq": self.write_seq, "side": side, "value": value, "kind": kind,
             "issue_t": t, "failed": False, "applied": False,
             "apply_t": None, "delay": 0.0}
        self.writes.append(w)
        self.psk_writes += 1
        if kind == "osk":
            self.psk_writes_osk += 1
        else:
            self.psk_writes_erased += 1
        if self.write_fail_prob > 0.0:
            if self.rng_write.random() < self.write_fail_prob:
                w["failed"] = True
                self.write_failures += 1
                return
        delay = 0.0
        if self.write_delay_max > 0.0:
            delay = self.rng_write.uniform(0.0, self.write_delay_max)
        w["delay"] = delay
        w["apply_t"] = t + delay
        if self.reorder_mode and self.write_delay_max > 0.0:
            # push the earlier of two close same-peer writes to complete after
            # the later one (mirrors E5's delayed-first wg-set child)
            for w2 in self.writes:
                if w2 is w or w2["side"] != side or w2["failed"] \
                        or w2["applied"] or w2["apply_t"] is None:
                    continue
                if w2["seq"] >= w["seq"]:
                    continue
                if t - w2["issue_t"] > self.reorder_window + 1e-9:
                    continue
                if w2["apply_t"] <= t + 1e-9:
                    continue
                new_t = w["apply_t"] + self.reorder_extra
                if new_t > w2["apply_t"] + 1e-12:
                    w2["apply_t"] = new_t
                    self.reorder_pushes += 1
                    self._schedule(new_t, PRIO_WRITE, "write_apply", {"w": w2})
        if delay <= 1e-12:
            self._apply_write(w, t)
        else:
            self._schedule(w["apply_t"], PRIO_WRITE, "write_apply", {"w": w})

    def _apply_write(self, w, t):
        w["applied"] = True
        peer = self.peers[w["side"]]
        peer["psk"] = w["value"]
        peer["psk_kind"] = w["kind"]
        peer["install_t"] = t
        peer["psk_hist"].append((t, w["value"], w["kind"]))
        self.applied_writes.append(w)

    def _on_write_apply(self, w, t):
        if w["failed"] or w["applied"]:
            return
        if abs(w["apply_t"] - t) > 1e-9:
            return
        self._apply_write(w, t)

    def _finalize_writes(self):
        # reorder count: pairs (w1 earlier-issued, w2 later-issued, same peer)
        # with w1 applied after w2
        for side in (A_SIDE, B_SIDE):
            applied = [w for w in self.applied_writes if w["side"] == side]
            seen = []
            inv = 0
            for w in applied:
                k = bisect.bisect_right(seen, w["seq"])
                inv += len(seen) - k
                bisect.insort(seen, w["seq"])
            self.write_reorders += inv
            ws = sorted((w for w in self.writes
                         if w["side"] == side and not w["failed"]),
                        key=lambda w: w["issue_t"])
            issues = [w["issue_t"] for w in ws]
            for j, w in enumerate(ws):
                lo = bisect.bisect_left(issues, w["issue_t"] - self.reorder_window - 1e-9)
                self.write_close_pairs += max(0, j - lo)

    # ---- sessions
    def _install_session(self, side, role, created, hs_id, osk_id):
        self.next_sid += 1
        sid = self.next_sid
        retire_at = created + (RP_REKEY_AFTER_INITIATOR if role == "initiator"
                               else RP_REKEY_AFTER_RESPONDER)
        die_at = created + RP_REJECT_AFTER
        sess = {"sid": sid, "role": role, "created": created,
                "retire_at": retire_at, "die_at": die_at, "retired": False,
                "hs_id": hs_id, "osk_id": osk_id}
        self.peers[side]["session"] = sess
        self._schedule(retire_at, PRIO_RETIRE, "retire", {"side": side, "sid": sid})
        self._schedule(die_at, PRIO_DIE, "die", {"side": side, "sid": sid})
        return sess

    # ---- transmission
    def _emit(self, side, msg_type, ctx, t, retry_index=None):
        msg = {"type": msg_type, "hs_id": ctx["id"],
               "initiator": ctx["initiator"], "init_gen": ctx["init_gen"]}
        if msg_type in ("RespHello", "InitConf", "EmptyData"):
            msg["biscuit_id"] = ctx.get("biscuit_id")
        if msg_type == "InitConf":
            msg["osk_id"] = ctx.get("osk_id")
        if msg_type == "RespHello":
            msg["responder"] = side
        delivered = bool(self.channel.allow(t, msg_type, ctx["id"]))
        key = (ctx["id"], msg_type)
        n = self.tx_counts.get(key, 0) + 1
        self.tx_counts[key] = n
        entry = {"t": t, "side": side, "msg_type": msg_type,
                 "hs_id": ctx["id"], "n": n, "delivered": delivered,
                 "retry_index": retry_index, "next_retry_index": None}
        self.tx_log.append(entry)
        if delivered:
            self._schedule(t + self.latency, PRIO_ARRIVAL, "arrival",
                           {"msg": msg, "to": 1 - side, "send_t": t})
        return entry

    def _schedule_hs_tx(self, hs, idx, t, entry):
        hs["tx_count"] = idx
        hs["next_tx"] = t + retransmit_delay(idx, self.rng_retrans)
        hs["next_rt_index"] = idx
        hs["tx_count"] = idx + 1
        if entry is not None:
            entry["next_retry_index"] = idx
        if hs["next_tx"] < hs["die_at"] - 1e-9:
            self._schedule(hs["next_tx"], PRIO_HS_TX, "hs_tx",
                           {"hs_id": hs["id"]})

    def _schedule_rtx(self, peer, rtx, idx, t, entry):
        rtx["tx_count"] = idx
        rtx["next_tx"] = t + retransmit_delay(idx, self.rng_retrans)
        rtx["next_rt_index"] = idx
        rtx["tx_count"] = idx + 1
        if entry is not None:
            entry["next_retry_index"] = idx
        if rtx["next_tx"] < rtx["die_at"] - 1e-9:
            self._schedule(rtx["next_tx"], PRIO_HS_TX, "rtx_tx",
                           {"side": peer["side"], "hs_id": rtx["hs_id"],
                            "token": rtx["token"]})

    # ---- initiation
    def _eligible(self, side, t):
        peer = self.peers[side]
        if not peer["alive"]:
            return False
        if self.hs is not None and self.hs["initiator"] == side:
            return False
        sess = peer["session"]
        return sess is None or t >= sess["retire_at"] - 1e-9

    def consider_initiation(self, t):
        if self._stop_now is not None and t >= self._stop_now - 1e-9:
            return
        sides = (A_SIDE,) if self.single_initiator else (A_SIDE, B_SIDE)
        cands = [s for s in sides if self._eligible(s, t)]
        if not cands:
            return
        if self.hs is not None:
            self.suppressed_initiation += len(cands)
            return
        winner = cands[0]                       # A before B
        if len(cands) > 1:
            self.suppressed_initiation += len(cands) - 1
        self._start_handshake(winner, t)

    def _start_handshake(self, side, t):
        self.next_hs_id += 1
        hs_id = self.next_hs_id
        hs = {"id": hs_id, "initiator": side,
              "init_gen": self.peers[side]["gen"], "created": t,
              "die_at": t + HS_EPOCH, "stage": "await_resp",
              "tx_count": 0, "next_tx": None, "next_rt_index": 0,
              "osk_id": None, "biscuit_id": None, "t_resp": None}
        self.hs = hs
        self.hs_created[hs_id] = t
        self._schedule(hs["die_at"], PRIO_HS_EXPIRE, "hs_expire",
                       {"hs_id": hs_id})
        entry = self._emit(side, "InitHello", hs, t, retry_index=None)
        self._schedule_hs_tx(hs, 0, t, entry)

    # ---- message handlers
    def _on_arrival(self, payload, t):
        msg = payload["msg"]
        to = payload["to"]
        peer = self.peers[to]
        if not peer["alive"]:
            self.dropped_dead += 1
            return
        mt = msg["type"]
        if mt == "InitHello":
            self._on_init_hello(msg, to, t)
        elif mt == "RespHello":
            self._on_resp_hello(msg, to, t)
        elif mt == "InitConf":
            self._on_init_conf(msg, to, t)
        elif mt == "EmptyData":
            self._on_empty_data(msg, to, t)

    def _on_init_hello(self, msg, to, t):
        peer = self.peers[to]
        self.biscuit_ctr += 1
        bid = self.biscuit_ctr
        peer["biscuits"][bid] = {"hs_id": msg["hs_id"], "gen": peer["gen"],
                                 "created": t}
        ctx = {"id": msg["hs_id"], "initiator": msg["initiator"],
               "init_gen": msg["init_gen"], "biscuit_id": bid, "osk_id": None}
        entry = self._emit(to, "RespHello", ctx, t, retry_index=None)
        if self.arm == "perstage":
            rtx = {"hs_id": msg["hs_id"], "biscuit_id": bid,
                   "initiator": msg["initiator"], "init_gen": msg["init_gen"],
                   "tx_count": 0, "next_tx": None, "next_rt_index": 0,
                   "die_at": self.hs_created.get(msg["hs_id"], t) + HS_EPOCH,
                   "responder": to, "token": self._seq + 1}
            self._seq += 1
            peer["resp_tx"] = rtx
            self._schedule_rtx(peer, rtx, 0, t, entry)

    def _on_resp_hello(self, msg, to, t):
        hs = self.hs
        if hs is None or hs["id"] != msg["hs_id"] or hs["initiator"] != to \
                or hs["stage"] != "await_resp" \
                or msg.get("init_gen") != self.peers[to]["gen"]:
            self.ignored_messages += 1
            return
        oid = self.next_osk_id
        self.next_osk_id += 1
        hs["stage"] = "await_empty"
        hs["biscuit_id"] = msg["biscuit_id"]
        hs["osk_id"] = oid
        hs["t_resp"] = t
        self.hs_t_resp[hs["id"]] = t
        self._install_session(to, "initiator", t, hs["id"], oid)
        entry = self._emit(to, "InitConf", hs, t, retry_index=None)
        self._schedule_hs_tx(hs, 0, t, entry)
        self._issue_psk_write(to, oid, "osk", t)

    def _on_init_conf(self, msg, to, t):
        peer = self.peers[to]
        bid = msg["biscuit_id"]
        b = peer["biscuits"].get(bid)
        if b is None or b["gen"] != peer["gen"] \
                or b["hs_id"] != msg["hs_id"]:
            self.ignored_messages += 1
            return
        if bid > peer["biscuit_used"]:
            peer["biscuit_used"] = bid
            oid = msg["osk_id"]
            self._install_session(to, "responder", t, msg["hs_id"], oid)
            # any outgoing handshake of the responder is aborted (L1643)
            if self.hs is not None and self.hs["initiator"] == to \
                    and self.hs["id"] != msg["hs_id"]:
                self.hs = None
                self.hs_aborted += 1
            if self.arm == "perstage":
                peer["resp_tx"] = None
            ack_ctx = {"id": msg["hs_id"], "initiator": msg["initiator"],
                       "init_gen": msg["init_gen"], "biscuit_id": bid,
                       "osk_id": oid}
            self._emit(to, "EmptyData", ack_ctx, t, retry_index=None)
            self._issue_psk_write(to, oid, "osk", t)
            t_resp = self.hs_t_resp.get(msg["hs_id"], t)
            t_retire = min(t_resp + RP_REKEY_AFTER_INITIATOR,
                           t + RP_REKEY_AFTER_RESPONDER)
            t_die = min(t_resp + RP_REJECT_AFTER, t + RP_REJECT_AFTER)
            self.completions.append(
                {"t": t, "hs_id": msg["hs_id"], "initiator": msg["initiator"],
                 "responder": to, "osk_id": oid, "t_resp": t_resp,
                 "t_retire": t_retire, "t_die": t_die})
            if self.scenario == "a":
                if t > self.run_end + 1e-9:
                    self._stop_now = t
                else:
                    self.open_cycle_start = t
            self.consider_initiation(t)
        elif bid == peer["biscuit_used"]:
            # duplicate InitConf: re-ack only, no second install/write
            self.duplicate_initconfs += 1
            ack_ctx = {"id": msg["hs_id"], "initiator": msg["initiator"],
                       "init_gen": msg["init_gen"], "biscuit_id": bid,
                       "osk_id": msg.get("osk_id")}
            self._emit(to, "EmptyData", ack_ctx, t, retry_index=None)
        else:
            self.ignored_messages += 1

    def _on_empty_data(self, msg, to, t):
        hs = self.hs
        if hs is not None and hs["id"] == msg["hs_id"] \
                and hs["initiator"] == to and hs["stage"] == "await_empty":
            self.hs = None
            self.consider_initiation(t)
        else:
            self.ignored_messages += 1

    # ---- timers
    def _on_hs_tx(self, hs_id, t):
        hs = self.hs
        if hs is None or hs["id"] != hs_id:
            return
        if abs(hs["next_tx"] - t) > 1e-9:
            return
        if not self.peers[hs["initiator"]]["alive"]:
            return
        if hs["stage"] == "await_resp":
            entry = self._emit(hs["initiator"], "InitHello", hs, t,
                               retry_index=hs["next_rt_index"])
        elif hs["stage"] == "await_empty":
            entry = self._emit(hs["initiator"], "InitConf", hs, t,
                               retry_index=hs["next_rt_index"])
        else:
            return
        self._schedule_hs_tx(hs, hs["tx_count"], t, entry)

    def _on_rtx_tx(self, side, hs_id, token, t):
        peer = self.peers[side]
        rtx = peer["resp_tx"]
        if not peer["alive"] or rtx is None or rtx["hs_id"] != hs_id \
                or rtx["token"] != token or abs(rtx["next_tx"] - t) > 1e-9:
            return
        if t >= rtx["die_at"] - 1e-9:
            peer["resp_tx"] = None
            return
        ctx = {"id": rtx["hs_id"], "initiator": rtx["initiator"],
               "init_gen": rtx["init_gen"], "biscuit_id": rtx["biscuit_id"],
               "osk_id": None}
        entry = self._emit(side, "RespHello", ctx, t,
                           retry_index=rtx["next_rt_index"])
        self._schedule_rtx(peer, rtx, rtx["tx_count"], t, entry)

    def _on_hs_expire(self, hs_id, t):
        hs = self.hs
        if hs is None or hs["id"] != hs_id:
            return
        self.hs = None
        self.hs_expirations += 1
        self.consider_initiation(t)

    def _on_retire(self, side, sid, t):
        peer = self.peers[side]
        sess = peer["session"]
        if not peer["alive"] or sess is None or sess["sid"] != sid:
            return
        if sess["retired"]:
            return
        sess["retired"] = True
        self.retire_events.append(t)
        self.consider_initiation(t)

    def _on_die(self, side, sid, t):
        peer = self.peers[side]
        sess = peer["session"]
        if not peer["alive"] or sess is None or sess["sid"] != sid:
            return
        peer["session"] = None
        self.erasure_events.append(t)
        v = self.next_erased_id
        self.next_erased_id -= 1
        self._issue_psk_write(side, v, "erased", t)
        if self.scenario == "a" and t > self.run_end + 1e-9:
            self._stop_now = t
            return
        self.consider_initiation(t)

    # ---- crashes
    def _crash_peer(self, side, t):
        peer = self.peers[side]
        peer["alive"] = False
        peer["dead_open"] = t
        peer["session"] = None
        peer["biscuits"] = {}
        peer["biscuit_used"] = 0
        peer["resp_tx"] = None
        if self.hs is not None and self.hs["initiator"] == side:
            self.hs = None
            self.hs_cleared_by_crash += 1

    def _on_crash(self, side, t):
        peer = self.peers[side]
        if not peer["alive"]:
            return
        self.crash_events.append(t)
        d = self._draw_downtime()
        self._crash_peer(side, t)
        self._schedule(t + d, PRIO_RESTART, "restart", {"side": side})
        self.consider_initiation(t)

    def _on_pair_crash(self, t):
        alive_sides = [s for s in (A_SIDE, B_SIDE) if self.peers[s]["alive"]]
        if not alive_sides:
            return
        self.crash_events.append(t)            # counted ONCE per pair event
        d = self._draw_downtime()              # one shared downtime draw
        for s in alive_sides:
            self._crash_peer(s, t)
        self._schedule(t + d, PRIO_RESTART, "pair_restart", {})
        self.consider_initiation(t)

    def _restart_peer(self, side, t):
        peer = self.peers[side]
        peer["alive"] = True
        if peer["dead_open"] is not None:
            peer["dead_intervals"].append((peer["dead_open"], t))
            peer["dead_open"] = None
        peer["gen"] += 1
        peer["session"] = None
        peer["biscuits"] = {}
        peer["biscuit_used"] = 0
        peer["resp_tx"] = None

    def _on_restart(self, side, t):
        peer = self.peers[side]
        if peer["alive"]:
            return
        self._restart_peer(side, t)
        if self.crash_rate_h > 0.0 and self.crash_mode != "paired":
            self._schedule(t + self.rng_sys.expovariate(self.crash_rate_h / 3600.0),
                           PRIO_CRASH, "crash", {"side": side})
        self.consider_initiation(t)

    def _on_pair_restart(self, t):
        for s in (A_SIDE, B_SIDE):
            if not self.peers[s]["alive"]:
                self._restart_peer(s, t)
        if self.crash_rate_h > 0.0:
            self._schedule(t + self.rng_sys.expovariate(self.crash_rate_h / 3600.0),
                           PRIO_CRASH, "pair_crash", {})
        self.consider_initiation(t)

    # ---- main loop
    def run(self):
        while self.heap:
            t, prio, seq, kind, payload = heapq.heappop(self.heap)
            if self.scenario == "a":
                if t > self.hard_end + 1e-9:
                    break
                if self._stop_now is not None and t > self._stop_now + 1e-9:
                    break
            else:
                if t > self.run_end + 1e-9:
                    break
            self.last_t = t
            if kind == "write_apply":
                self._on_write_apply(payload["w"], t)
            elif kind == "arrival":
                self._on_arrival(payload, t)
            elif kind == "crash":
                self._on_crash(payload["side"], t)
            elif kind == "pair_crash":
                self._on_pair_crash(t)
            elif kind == "restart":
                self._on_restart(payload["side"], t)
            elif kind == "pair_restart":
                self._on_pair_restart(t)
            elif kind == "retire":
                self._on_retire(payload["side"], payload["sid"], t)
            elif kind == "die":
                self._on_die(payload["side"], payload["sid"], t)
            elif kind == "hs_expire":
                self._on_hs_expire(payload["hs_id"], t)
            elif kind == "hs_tx":
                self._on_hs_tx(payload["hs_id"], t)
            elif kind == "rtx_tx":
                self._on_rtx_tx(payload["side"], payload["hs_id"],
                                payload["token"], t)

        if self.scenario == "a":
            actual_end = self._stop_now if self._stop_now is not None \
                else self.hard_end
        else:
            actual_end = self.run_end
        for s in (A_SIDE, B_SIDE):
            peer = self.peers[s]
            if peer["dead_open"] is not None:
                peer["dead_intervals"].append((peer["dead_open"], actual_end))
                peer["dead_open"] = None
        self._finalize_writes()

        return {
            "actual_end": actual_end,
            "run_end": self.run_end,
            "hard_end": self.hard_end,
            "scenario": self.scenario,
            "arm": self.arm,
            "latency": self.latency,
            "start_negotiated": self.start_negotiated,
            "tx_log": self.tx_log,
            "tx_counts": self.tx_counts,
            "writes": self.writes,
            "applied_writes": self.applied_writes,
            "psk_hist": [self.peers[A_SIDE]["psk_hist"],
                         self.peers[B_SIDE]["psk_hist"]],
            "psk_writes": self.psk_writes,
            "psk_writes_osk": self.psk_writes_osk,
            "psk_writes_erased": self.psk_writes_erased,
            "write_failures": self.write_failures,
            "write_reorders": self.write_reorders,
            "write_close_pairs": self.write_close_pairs,
            "reorder_pushes": self.reorder_pushes,
            "completions": self.completions,
            "erasure_events": self.erasure_events,
            "crash_events": self.crash_events,
            "retire_events": self.retire_events,
            "dead_intervals": [self.peers[A_SIDE]["dead_intervals"],
                               self.peers[B_SIDE]["dead_intervals"]],
            "hs_created": self.hs_created,
            "hs_t_resp": self.hs_t_resp,
            "hs_expirations": self.hs_expirations,
            "suppressed_initiation": self.suppressed_initiation,
            "hs_cleared_by_crash": self.hs_cleared_by_crash,
            "hs_aborted": self.hs_aborted,
            "duplicate_initconfs": self.duplicate_initconfs,
            "ignored_messages": self.ignored_messages,
            "dropped_dead": self.dropped_dead,
        }


# ------------------------------------------------------- wireguard replay
def simulate_wireguard_keypair(mismatch_intervals, horizon,
                               collect_failure_times=False):
    """Replay WG keypair timers against the PSK disagreement timeline.

    Keypair created at 0; rekey attempted at created+120 s; retried every 5 s
    while failing; first attempt outside disagreement creates a keypair; old
    keypair rejected at created+180 s.  Attempts at the exact start of a
    disagreement fail (intervals are [a,b)).  Down intervals are
    [reject, next successful creation).
    """
    mismatch = [(a, b) for a, b in mismatch_intervals if b > a]
    mismatch.sort()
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
        if down_start is None and attempt >= L + WG_REJECT_AFTER - EPS:
            down_start = L + WG_REJECT_AFTER
        if idx == n_mm - 1 and mismatch[idx][1] >= horizon - EPS:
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


# ------------------------------------------------- timeline analysis (PSK)
def _collapse_hist(hist, horizon):
    """Collapse same-timestamp applications (last wins); clip to horizon."""
    out = []
    for (t, v, k) in hist:
        if t > horizon + 1e-9:
            continue
        if out and abs(out[-1][0] - t) <= 1e-12:
            out[-1] = (t, v, k)
        else:
            out.append((t, v, k))
    return out


def _peer_segments(hist, horizon):
    segs = []
    for i, (t, v, k) in enumerate(hist):
        end = hist[i + 1][0] if i + 1 < len(hist) else horizon
        end = min(end, horizon)
        if end > t + 1e-12:
            segs.append((t, end, v, k))
    return segs


def _max_kappa(agree_segs, forwarding):
    """max kappa over (agree & forwarding); agree_segs: (a,b,min_install)."""
    best = 0.0
    i = j = 0
    while i < len(agree_segs) and j < len(forwarding):
        a, b, inst = agree_segs[i]
        c, d = forwarding[j]
        lo = max(a, c)
        hi = min(b, d)
        if hi > lo:
            best = max(best, hi - inst)
        if b < d:
            i += 1
        elif d < b:
            j += 1
        else:
            i += 1
            j += 1
    return best


def analyze_timeline(rp, horizon):
    """Derive PSK agreement/disagreement/ages + WG replay from an RP run."""
    histA = _collapse_hist(rp["psk_hist"][0], horizon)
    histB = _collapse_hist(rp["psk_hist"][1], horizon)
    tA = [x[0] for x in histA]
    tB = [x[0] for x in histB]
    bounds = sorted({0.0, horizon}
                    | {t for t in tA if 0.0 < t < horizon}
                    | {t for t in tB if 0.0 < t < horizon})
    bounds = [b for b in bounds if 0.0 <= b <= horizon + 1e-9]
    if not bounds or bounds[0] > 1e-12:
        bounds.insert(0, 0.0)
    if bounds[-1] < horizon - 1e-12:
        bounds.append(horizon)

    writes_at = {}
    for w in rp["applied_writes"]:
        if w["applied"] and w["apply_t"] is not None \
                and 0.0 <= w["apply_t"] <= horizon + 1e-9:
            writes_at.setdefault(w["apply_t"], []).append(w)

    segments = []          # (a,b,kind,value,instA,instB,cause)
    for i in range(len(bounds) - 1):
        a = bounds[i]
        b = bounds[i + 1]
        if b <= a + 1e-12:
            continue
        ia = bisect.bisect_right(tA, a + 1e-12) - 1
        ib = bisect.bisect_right(tB, a + 1e-12) - 1
        va, ka = histA[ia][1], histA[ia][2]
        vb, kb = histB[ib][1], histB[ib][2]
        instA, instB = tA[ia], tB[ib]
        if va == 0 and vb == 0:
            segments.append((a, b, "classic", 0, instA, instB, None))
        elif va == vb:
            segments.append((a, b, "agree", va, instA, instB, None))
        else:
            ws = writes_at.get(a, [])
            if ws:
                ws = sorted(ws, key=lambda w: w["seq"])
                last = ws[-1]
                if last["kind"] == "erased":
                    cause = "erasure"
                else:
                    cause = "osk"
                    other = 1 - last["side"]
                    v_new = last["value"]
                    wb = writes_at.get(b, [])
                    matched = any(w["side"] == other and w["kind"] == "osk"
                                  and w["value"] == v_new for w in wb)
                    cause = "handshake_split" if matched else "osk_stuck"
            else:
                cause = "osk_stuck"
            segments.append((a, b, "disagree", None, instA, instB, cause))

    agree = [(a, b) for a, b, k, *_ in segments if k == "agree"]
    disagree = [(a, b) for a, b, k, *_ in segments if k == "disagree"]
    classic = [(a, b) for a, b, k, *_ in segments if k == "classic"]
    stuck = [(a, b) for a, b, k, *_ in segments
             if k == "disagree" and _[-1] in ("erasure", "osk_stuck")]
    split = [(a, b) for a, b, k, *_ in segments
             if k == "disagree" and _[-1] == "handshake_split"]
    erasure_mm = [(a, b) for a, b, k, *_ in segments
                  if k == "disagree" and _[-1] == "erasure"]

    wg = simulate_wireguard_keypair(disagree, horizon, True)
    creations = wg["creations"]
    down = wg["down_intervals"]
    forwarding = complement(down, 0.0, horizon)

    # kappa (defined while agree)
    agree_segs = []
    kappa_over_all = []
    for a, b, k, v, instA, instB, _c in segments:
        if k != "agree":
            continue
        min_inst = min(instA, instB)
        agree_segs.append((a, b, min_inst))
        ka = max(a, min_inst + RP_REJECT_AFTER)
        if ka < b:
            kappa_over_all.append((ka, b))
    kappa_over_all = clip_intervals(kappa_over_all, 0.0, horizon)
    kappa_over_fwd = intersect2(kappa_over_all, forwarding)
    max_kappa = _max_kappa(agree_segs, forwarding)

    # per-peer OSK / configured-value ages
    osk_over = []
    max_osk_age = 0.0
    max_single_age = 0.0
    for hist in (histA, histB):
        for a, b, v, k in _peer_segments(hist, horizon):
            if k == "osk":
                age = b - a
                if age > max_osk_age:
                    max_osk_age = age
                if age > max_single_age:
                    max_single_age = age
                if b > a + RP_REJECT_AFTER:
                    osk_over.append((a + RP_REJECT_AFTER, b))
            elif k == "erased":
                age = b - a
                if age > max_single_age:
                    max_single_age = age
    osk_over = clip_intervals(osk_over, 0.0, horizon)

    classic_fwd = inter_len(intersect2(classic, forwarding))
    kappa_fwd = inter_len(kappa_over_fwd)
    mismatch_fwd = inter_len(intersect2(disagree, forwarding))
    mismatch_stuck_fwd = inter_len(intersect2(stuck, forwarding))
    mismatch_erasure_fwd = inter_len(intersect2(erasure_mm, forwarding))
    mismatch_split_fwd = inter_len(intersect2(split, forwarding))
    down_s = inter_len(down)
    max_tk_age = max_transport_key_age(creations, horizon)

    return {
        "horizon": horizon,
        "segments": segments,
        "agree": agree,
        "disagree": disagree,
        "classic": classic,
        "stuck_disagree": stuck,
        "split_disagree": split,
        "erasure_disagree": erasure_mm,
        "down": down,
        "forwarding": forwarding,
        "creations": creations,
        "fail_times": wg["fail_times"],
        "wg_failures": wg["failures"],
        "kappa_over_all": kappa_over_all,
        "kappa_over_fwd": kappa_over_fwd,
        "osk_age_over": osk_over,
        "max_kappa_s": max_kappa,
        "max_osk_age_s": max_osk_age,
        "max_single_psk_age_s": max_single_age,
        "classic_pq_unprotected_s": classic_fwd,
        "kappa_gt180_s": kappa_fwd,
        "mismatch_forwarding_s": mismatch_fwd,
        "mismatch_stuck_forwarding_s": mismatch_stuck_fwd,
        "mismatch_erasure_forwarding_s": mismatch_erasure_fwd,
        "mismatch_split_forwarding_s": mismatch_split_fwd,
        "dataplane_down_s": down_s,
        "healthy_forwarding_s": max(0.0, inter_len(forwarding) - classic_fwd
                                    - kappa_fwd - mismatch_fwd),
        "max_transport_key_age_s": max_tk_age,
        "transport_key_age_gt_180_s": max(0.0, max_tk_age - WG_REJECT_AFTER),
        "osk_age_gt180_s": inter_len(osk_over),
        "frozen": intersect2(clip_intervals(rp["dead_intervals"][A_SIDE], 0.0, horizon),
                             clip_intervals(rp["dead_intervals"][B_SIDE], 0.0, horizon)),
        "one_stopped": clip_intervals(rp["dead_intervals"][A_SIDE]
                                      + rp["dead_intervals"][B_SIDE], 0.0, horizon),
    }


# ---------------------------------------------------------------- epoch arm
def simulate_epoch_arm(p, rng, run_end, hard_extra=600.0):
    """The naive v2 abstraction, kept only to quantify model error.

    One "attempt" is three messages with joint success probability (1-p)^3
    and a backoff index that grows monotonically across the whole epoch; no
    latency, no split writes.  Cycles are contiguous between completions; an
    erased cycle is one in which no attempt succeeds by t0+180 s, and the
    cycle then ends at the next completion (or at the erasure if it occurs
    after run_end).
    """
    q = (1.0 - p) ** 3
    hard_end = run_end + hard_extra
    t0 = 0.0
    cycles = []
    while True:
        retire = t0 + RP_REKEY_AFTER_RESPONDER
        die = t0 + RP_REJECT_AFTER
        t = retire
        n = 0
        attempts = 0
        success = None
        while True:
            attempts += 1
            if rng.random() < q:
                success = t
                break
            t += retransmit_delay(n, rng)
            n += 1
            if t > die + 1e-12:
                break
        erased = success is None
        if not erased:
            t_end = success
        else:
            if die > run_end + 1e-9:
                t_end = die                       # tail closes at erasure
            else:
                while t <= hard_end + 1e-9:
                    attempts += 1
                    if rng.random() < q:
                        success = t
                        break
                    t += retransmit_delay(n, rng)
                    n += 1
                t_end = success if success is not None else die
        t_erasure = die if erased else None
        t_success = success if (success is not None and t_end == success
                                and not erased) else None
        if erased and success is not None and t_end == success:
            t_success = success                   # next completion closing cycle
        close = min(x for x in (t_success, t_erasure) if x is not None)
        window = max(0.0, close - retire)
        cycles.append({
            "start": t0, "retire": retire, "die": die, "t_end": t_end,
            "t_success": t_success, "t_erasure": t_erasure,
            "outcome": "erased" if erased else "rekeyed",
            "window": window, "attempts": attempts})
        if t_end > run_end + 1e-9:
            break
        t0 = t_end
        if len(cycles) > 5000:
            break
    return cycles
