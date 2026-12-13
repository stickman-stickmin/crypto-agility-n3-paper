#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Discrete-event simulation of the Rosenpass PSK refresh loop (scenario A).

Every parameter is taken from the source of Rosenpass v0.2.3
(commit 512fe426be9281366d92a910d391fe8ddd72bd10):

    REKEY_AFTER_TIME_RESPONDER = 120 s   protocol.rs L108
    REKEY_AFTER_TIME_INITIATOR = 130 s   protocol.rs L109
    REJECT_AFTER_TIME          = 180 s   protocol.rs L110
    retire_at = created_at + REKEY_AFTER_TIME_{ROLE}   protocol.rs L663-678
    die_at    = created_at + REJECT_AFTER_TIME         protocol.rs L680-682
    retransmission delay:
        t_retry = now + BEGIN * GROWTH**min(log(END/BEGIN)/log(GROWTH), n)
                        * JITTER * (U(0,1)+1)
        BEGIN=0.5, GROWTH=2.0, END=10.0, JITTER=0.5    protocol.rs L121-125,
                                                       L1138-1156

The simulation answers the quantitative questions that the symbolic model
deliberately cannot (ProVerif has no real time):

  * how long is the *unsignalled* stale window per refresh cycle, i.e. the
    interval [retire_at, min(die_at, next_success)]?
  * how often does a cycle end in fail-closed erasure, and how long is the
    resulting tunnel outage?
  * what is the resulting key age distribution (bounded by 180 s)?

It does NOT measure a deployed VPN: it is a parameterised model of the
control loop, driven only by source constants and a packet-loss parameter.

Usage:  python sim_refresh.py            (writes refresh_sim.csv)
        python sim_refresh.py --quick    (fast smoke run)
"""

import argparse
import csv
import pathlib
import random

# ---------------------------------------------------------------- constants
REKEY_RESPONDER = 120.0
REKEY_INITIATOR = 130.0
REJECT_AFTER = 180.0
RT_DELAY_BEGIN = 0.5
RT_GROWTH = 2.0
RT_DELAY_END = 10.0
RT_JITTER = 0.5
RT_MAX_EXP = (RT_DELAY_END / RT_DELAY_BEGIN) ** (1.0 / 1.0)  # not used directly
import math

RT_N_CAP = math.log(RT_DELAY_END / RT_DELAY_BEGIN) / math.log(RT_GROWTH)

RUN_SECONDS = 3600.0
SEED = 20261213
LOSSES = [0.0, 0.05, 0.10, 0.20, 0.30]


def retransmit_delay(n: int, rng: random.Random) -> float:
    """Exact formula of protocol.rs L1145-1153 (seconds)."""
    exp = min(RT_N_CAP, float(n))
    return (RT_DELAY_BEGIN * (RT_GROWTH ** exp) * RT_JITTER
            * (rng.random() + 1.0))


def one_handshake(t0: float, p_loss: float, rng: random.Random,
                  hard_deadline: float):
    """Run a handshake started at t0 until it succeeds or hits the deadline.

    A single attempt (`initiation` sent, `response` returned) succeeds with
    probability (1-p)^2: both directions must survive.
    Returns (success, t_success_or_deadline, n_attempts).
    """
    t = t0
    n = 0
    per_attempt_success = (1.0 - p_loss) ** 2
    while t < hard_deadline:
        n += 1
        if rng.random() < per_attempt_success:
            return True, t, n
        t += retransmit_delay(n - 1, rng)
    return False, hard_deadline, n


def simulate_run(p_loss: float, rng: random.Random, run_seconds=RUN_SECONDS):
    rows = []
    t = 0.0                     # session creation time
    cycle = 0
    while t < run_seconds:
        role = "responder" if cycle % 2 == 0 else "initiator"
        rekey_wait = REKEY_RESPONDER if role == "responder" else REKEY_INITIATOR
        rekey_due = t + rekey_wait
        die_at = t + REJECT_AFTER
        if rekey_due >= run_seconds:
            break
        ok, t_next, n_att = one_handshake(rekey_due, p_loss, rng, die_at)
        if ok:
            silent = t_next - rekey_due
            age = t_next - t
            rows.append(dict(role=role, cycle=cycle, outcome="rekeyed",
                             silent_window_s=round(silent, 4),
                             key_age_s=round(age, 4),
                             outage_s=0.0,
                             attempts=n_att,
                             window_start=round(rekey_due, 3)))
            t = t_next
        else:
            # fail-closed erasure at die_at; the peer then re-negotiates with
            # no session at all (protocol.rs L1084-1092: or_immediate).
            silent = die_at - rekey_due
            ok2, t_rec, n_att2 = one_handshake(die_at, p_loss, rng,
                                               die_at + 3600.0)
            outage = (t_rec - die_at) if ok2 else 3600.0
            rows.append(dict(role=role, cycle=cycle,
                             outcome="erased" if ok2 else "erased_no_recovery",
                             silent_window_s=round(silent, 4),
                             key_age_s=round(die_at - t, 4),
                             outage_s=round(outage, 4),
                             attempts=n_att + n_att2,
                             window_start=round(rekey_due, 3)))
            t = t_rec if ok2 else die_at + 3600.0
        cycle += 1
        if cycle > 4000:
            break
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="refresh_sim.csv")
    ap.add_argument("--runs", type=int, default=1000)
    a = ap.parse_args()

    out = pathlib.Path(a.out)
    fields = ["loss", "run", "cycle", "role", "outcome", "silent_window_s",
              "key_age_s", "outage_s", "attempts", "window_start"]
    n = 0
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for p in LOSSES:
            for run in range(a.runs):
                rng = random.Random(SEED + int(p * 1000) * 1_000_003 + run)
                for r in simulate_run(p, rng):
                    r["loss"] = p
                    r["run"] = run
                    w.writerow(r)
                    n += 1
    print(f"wrote {out} ({n} cycle rows, seed {SEED}, "
          f"{a.runs} runs x {len(LOSSES)} loss levels)")


if __name__ == "__main__":
    main()
