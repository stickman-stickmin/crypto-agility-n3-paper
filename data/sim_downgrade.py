#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Discrete-event simulation of the *degradation paths* (scenario B).

Scenario A (sim_refresh.py) answers "how long is a single refresh cycle".
This script answers the fleet-level question: over 24 h, where does the
Post-Quantum protection and the staleness bound actually go?

Four failure modes are modelled, all read out of the source of
Rosenpass v0.2.3 (commit 512fe426...):

  A. never negotiated   -- the peer never completes a Rosenpass exchange.
     The tunnel runs classic WireGuard with no PSK at all.  Silent by
     construction: nothing in the data plane marks the missing PSK.
     (app_server.rs L555-563: the peer is simply never configured.)

  B. refresh timeout    -- the rekey fires (protocol.rs L108-109) but no
     key arrives before die_at = created_at + 180 s (L680-682).  The old
     PSK is used for up to 60 s (responder) / 50 s (initiator) without any
     signal, then a random PSK is written (L1074-1078 + app_server.rs
     L539-540) and the tunnel drops until the next successful handshake.

  C. control-plane death -- the Rosenpass process stops running.  Every
     timer that enforces the 180 s bound lives in that process
     (Pollable for PeerPtr, protocol.rs L1069-1094); the PSK itself lives
     in the WireGuard kernel state.  The consequence is that the bound
     stops being enforced at all: the tunnel keeps forwarding with a key
     of unbounded age and nothing signals it.  This state is *outside*
     the three-state refresh semantics and is the reason why P2 is a
     liveness property of a user-space process rather than of the tunnel.

  D. recovery           -- after the control plane comes back, a new
     handshake installs a fresh PSK.

  E. control-plane partition -- the process is alive but every handshake
     message is dropped (Rosenpass runs on its own UDP port, 9999 by
     default, distinct from WireGuard's).  The state machine then walks
     all three in-process states: stale for <=60 s, erasure at 180 s, and
     a full tunnel outage that lasts until the port is reachable again.

Metrics per run (24 h, one peer):
  pq_unprotected_s   forwarding without any post-quantum key material
  stale_over_180_s   forwarding with a key older than REJECT_AFTER_TIME
  outage_down_s      tunnel down (after erasure, before rekey)
  silent_s           time spent in a degraded state with no signal
                     (classic mode or frozen key: both are unsignalled;
                     the <=60 s stale window is reported separately)

Usage: python sim_downgrade.py
"""

import argparse
import csv
import math
import pathlib
import random

import sim_refresh as R

RUN_SECONDS = 24 * 3600.0
SEED = 20261213


def simulate(p_loss, q_never, crash_rate_per_h, down_mean_s, rng,
             run_seconds=RUN_SECONDS, block_after=None):
    res = dict(pq_unprotected_s=0.0, stale_over_180_s=0.0, outage_down_s=0.0,
               silent_s=0.0, frozen_s=0.0, handshakes=0, erasures=0)
    if rng.random() < q_never:
        # Path A: classic WireGuard for the whole run.
        res["pq_unprotected_s"] = run_seconds
        res["silent_s"] = run_seconds
        res["mode"] = "never_negotiated"
        return res
    res["mode"] = "negotiated"

    t = 0.0                       # session creation time
    cycle = 0
    while t < run_seconds:
        role = "responder" if cycle % 2 == 0 else "initiator"
        wait = R.REKEY_RESPONDER if role == "responder" else R.REKEY_INITIATOR
        rekey_due = t + wait
        die_at = t + R.REJECT_AFTER
        if rekey_due >= run_seconds:
            break
        p_eff = 1.0 if (block_after is not None and t >= block_after) else p_loss

        # ---- does the control plane die during this cycle? --------------
        cycle_len = max(0.0, min(die_at, run_seconds) - rekey_due)
        p_crash = 1.0 - math.exp(-crash_rate_per_h * cycle_len / 3600.0)
        if rng.random() < p_crash:
            down = rng.lognormvariate(math.log(down_mean_s), 0.8)
            crash_at = rekey_due + rng.random() * cycle_len
            frozen_end = crash_at + down
            # While the process is down nothing enforces die_at, so the key
            # simply keeps being used (path C).
            res["frozen_s"] += max(0.0, min(frozen_end, run_seconds) - crash_at)
            res["silent_s"] += max(0.0, min(frozen_end, run_seconds) - crash_at)
            stale_start = t + R.REJECT_AFTER
            res["stale_over_180_s"] += max(
                0.0, min(frozen_end, run_seconds) - max(stale_start, crash_at))
            # After restart a fresh handshake is attempted immediately.
            ok, t_new, _ = R.one_handshake(frozen_end, p_eff, rng,
                                           frozen_end + 3600.0)
            res["handshakes"] += 1
            if not ok:
                break
            t = t_new
            cycle += 1
            continue

        # ---- normal refresh -------------------------------------------
        ok, t_next, _ = R.one_handshake(rekey_due, p_eff, rng, die_at)
        res["handshakes"] += 1
        if ok:
            res["silent_s"] += t_next - rekey_due      # <=60 s, unsignalled
            t = t_next
        else:
            # Path B: erasure at die_at, tunnel down until recovery.
            res["erasures"] += 1
            res["silent_s"] += die_at - rekey_due      # silently stale
            res["stale_over_180_s"] += 0.0
            ok2, t_rec, _ = R.one_handshake(die_at, p_eff, rng,
                                           die_at + 3600.0)
            res["handshakes"] += 1
            if not ok2:
                res["outage_down_s"] += run_seconds - die_at
                break
            res["outage_down_s"] += t_rec - die_at
            t = t_rec
        cycle += 1
        if cycle > 5000:
            break
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="downgrade_sim.csv")
    ap.add_argument("--runs", type=int, default=400)
    a = ap.parse_args()

    # (label, packet loss, probability the peer never negotiates,
    #  control-plane crashes per hour, mean down time in seconds)
    grid = [
        ("baseline", 0.05, 0.00, 0.00, 300.0),
        ("never-5pct", 0.05, 0.05, 0.00, 300.0),
        ("never-25pct", 0.05, 0.25, 0.00, 300.0),
        ("crash-0.05/h", 0.05, 0.00, 0.05, 300.0),
        ("crash-0.20/h", 0.05, 0.00, 0.20, 300.0),
        ("crash-1.00/h", 0.05, 0.00, 1.00, 300.0),
        ("rpblocked", 0.05, 0.00, 0.00, 300.0),
        ("mixed", 0.10, 0.10, 0.20, 600.0),
    ]
    # scenario E: Rosenpass' own UDP port becomes unreachable one hour in,
    # while the WireGuard data plane keeps running.
    block_after = 3600.0
    fields = ["scenario", "run", "mode", "pq_unprotected_s", "stale_over_180_s",
              "outage_down_s", "silent_s", "frozen_s", "handshakes", "erasures"]
    out = pathlib.Path(a.out)
    n = 0
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for label, loss, q, rate, down in grid:
            for run in range(a.runs):
                rng = random.Random(f"{SEED}-{label}-{run}")
                ba = block_after if label.startswith("rpblocked") else None
                r = simulate(loss, q, rate, down, rng, block_after=ba)
                row = dict(scenario=label, run=run, **r)
                w.writerow(row)
                n += 1
    print(f"wrote {out} ({n} runs, seed {SEED})")


if __name__ == "__main__":
    main()
