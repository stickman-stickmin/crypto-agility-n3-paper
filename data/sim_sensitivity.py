#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Sensitivity of the erasure rate to the retransmission schedule.

Section~VII of the paper claims that the fail-closed path is hard to reach by
packet loss *because the retransmission schedule is aggressive*.  This script
tests that claim by re-running scenario A with a less aggressive schedule and
reporting how the erasure rate moves.  The only parameter changed is
`RT_JITTER`, which in protocol.rs L125 is 0.5 and multiplies the delay by
`U(0,1)+1`, i.e. halves the effective cap ($5$\,s instead of the nominal
$10$\,s of `RETRANSMIT_DELAY_END`).

    jitter 0.5  = the source's value (delay multiplier in [0.5, 1.0))
    jitter 1.0  = a schedule twice as slow (multiplier in [1.0, 2.0))

Everything else -- loss model, run length, seed, cycle logic -- is imported
unchanged from `sim_refresh`, so the two rows differ only in the schedule.

Usage: python sim_sensitivity.py   (writes sensitivity_sim.csv)
"""

import csv
import pathlib
import random

import sim_refresh as R

RUNS = 1000
SEED = 20261213
LOSSES = [0.0, 0.05, 0.10, 0.20, 0.30]
JITTERS = [0.5, 1.0]


def main():
    out = pathlib.Path(__file__).with_name("sensitivity_sim.csv")
    rows = []
    original = R.RT_JITTER
    try:
        for jit in JITTERS:
            R.RT_JITTER = jit
            for p in LOSSES:
                cycles = erased = 0
                silent_sum = 0.0
                for run in range(RUNS):
                    rng = random.Random(SEED + int(p * 1000) * 1_000_003 + run)
                    for r in R.simulate_run(p, rng, run_seconds=3600.0):
                        cycles += 1
                        silent_sum += float(r["silent_window_s"])
                        if r["outcome"].startswith("erased"):
                            erased += 1
                rows.append(dict(jitter=jit, loss=p, cycles=cycles,
                                 erased=erased,
                                 erasure_pct=round(100.0 * erased / max(1, cycles), 4),
                                 mean_silent_s=round(silent_sum / max(1, cycles), 4)))
                print(f"jitter={jit} loss={p:.2f} cycles={cycles} "
                      f"erased={erased} ({100.0*erased/max(1,cycles):.3f}%)")
    finally:
        R.RT_JITTER = original

    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
