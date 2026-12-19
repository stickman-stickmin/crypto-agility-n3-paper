#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Matched single-initiator control for E7 (review M1).

Runs the source-derived arm with only A allowed to initiate (B still responds
and still erases its own session at T_reject).  Two cells:

  * independent p=0, 1,000 runs: checks the nominal single-initiator cycle
    (130 s initiator retirement + 2L handshake = 131.0 s at L=0.5 s) and the
    50 s retirement-to-death retry window;
  * burst p=30%, beta=80 s, stationary phase, 500 runs: the exact same cell
    and RNG streams as the two-sided burst row in scenario_a_runs.csv, so the
    two rows are a paired comparison (same loss realisations, different
    initiation regime).

Outputs (under data/):
  single_initiator_runs.csv
  single_initiator_cycles.csv
  single_initiator_summary.json
"""
from __future__ import annotations

import csv
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import sim_v4 as S  # noqa: E402
import stats as ST  # noqa: E402


def run_cell(channel, beta, p, phase, runs, run_writer, cycle_writer,
             write_cycles=False):
    run_rows = []
    cyc_rows = []
    for run_idx in range(runs):
        run_row, cycle_rows, cyc_recs = S._a_src_run(
            "src", channel, beta, p, phase, run_idx, S.DEFAULT_LATENCY,
            single_initiator=True)
        run_rows.append(run_row)
        cyc_rows.extend(cycle_rows)
        run_writer.writerow(run_row)
        if write_cycles:
            for row in cycle_rows:
                cycle_writer.writerow(row)
    return run_rows, cyc_rows


def summarize(name, run_rows, cyc_rows, runs):
    events = [int(r["erased_cycles"]) for r in run_rows]
    sizes = [int(r["cycles"]) for r in run_rows]
    n_cycles = sum(sizes)
    k = sum(events)
    ratio = ST.cluster_bootstrap_ratio(events, sizes)
    atts = [float(c["attempts"]) for c in cyc_rows]
    wins = [float(c["silent_window_s"]) for c in cyc_rows]
    # cycle period / retire offsets after the first (initial-condition) cycle
    later = [c for c in cyc_rows if int(c["cycle"]) > 0]
    periods = [float(c["t_end_s"]) - float(c["t_start_s"]) for c in later]
    ret_off = [float(c["t_retire_s"]) - float(c["t_start_s"]) for c in later]
    die_off = [float(c["t_die_s"]) - float(c["t_start_s"]) for c in later]
    closing = {}
    for c in cyc_rows:
        closing[c.get("closing_initiator", "-")] = closing.get(
            c.get("closing_initiator", "-"), 0) + 1
    out = {
        "cell": name,
        "n_runs": len(run_rows),
        "n_cycles": n_cycles,
        "n_erased_cycles": k,
        "n_erasure_events": int(sum(int(r["erasure_events"]) for r in run_rows)),
        "n_runs_with_erasure": int(sum(1 for r in run_rows if int(r["any_erasure"]))),
        "rate_pct": 100.0 * k / n_cycles if n_cycles else None,
        "cluster_bootstrap_ci95_pct": [100.0 * ratio["lo"], 100.0 * ratio["hi"]],
        "attempts_per_cycle": sum(atts) / len(atts) if atts else None,
        "att_hello_per_cycle": sum(float(c["att_hello"]) for c in cyc_rows) / len(cyc_rows),
        "att_resp_per_cycle": sum(float(c["att_resp"]) for c in cyc_rows) / len(cyc_rows),
        "att_conf_per_cycle": sum(float(c["att_conf"]) for c in cyc_rows) / len(cyc_rows),
        "att_empty_per_cycle": sum(float(c["att_empty"]) for c in cyc_rows) / len(cyc_rows),
        "window_mean_s": sum(wins) / len(wins) if wins else None,
        "window_p95_s": sorted(wins)[min(len(wins) - 1, int(0.95 * len(wins)))] if wins else None,
        "window_max_s": max(wins) if wins else None,
        "period_mean_after_first_s": sum(periods) / len(periods) if periods else None,
        "retire_offset_mean_after_first_s": sum(ret_off) / len(ret_off) if ret_off else None,
        "die_offset_mean_after_first_s": sum(die_off) / len(die_off) if die_off else None,
        "closing_initiator_counts": closing,
        "suppressed_initiation_total": int(sum(int(r["suppressed_initiation"]) for r in run_rows)),
        "hs_expirations_total": int(sum(int(r["hs_expirations"]) for r in run_rows)),
    }
    return out


def main():
    runs_p0 = 1000
    runs_burst = 500
    with (HERE / "single_initiator_runs.csv").open(
            "w", newline="\n", encoding="utf-8") as fr, \
         (HERE / "single_initiator_cycles.csv").open(
             "w", newline="\n", encoding="utf-8") as fc:
        rw = csv.DictWriter(fr, fieldnames=S.A_RUN_FIELDS,
                            lineterminator="\n", extrasaction="ignore")
        cw = csv.DictWriter(fc, fieldnames=S.A_CYCLE_FIELDS,
                            lineterminator="\n", extrasaction="ignore")
        rw.writeheader()
        cw.writeheader()
        # p=0 independent: write a subset of cycles? all is small: ~26k rows
        r0, c0 = run_cell("independent", 0.0, 0.0, "n/a", runs_p0, rw, cw,
                          write_cycles=True)
        # burst p=30%, beta=80, stationary: cycles selected like the main CSV
        # (only this cell is written, ~12.7k cycles)
        r1, c1 = run_cell("burst", 80.0, 0.30, "stationary", runs_burst,
                          rw, cw, write_cycles=True)
    summary = {
        "_schema": "single-initiator-v1",
        "_notes": (
            "Source arm with cfg['single_initiator']=True (only A initiates; "
            "B can respond and still erases at T_reject).  Same RNG base "
            "strings as the two-sided source arm, so the burst cell is paired "
            "with scenario_a_runs.csv (src|burst|80.0|0.30|stationary). "
            "Cycles: same definition as scenario_a_cycles.csv, with the "
            "initiator session's 130 s retirement and 180 s death; the "
            "retry window is 50 s (retire at completion+129.5 s, die at "
            "completion+179.5 s at L=0.5 s)."),
        "p0_independent": summarize("independent p=0", r0, c0, runs_p0),
        "burst_80_30_stationary": summarize(
            "burst beta=80 p=0.30 stationary", r1, c1, runs_burst),
    }
    (HERE / "single_initiator_summary.json").write_text(
        json.dumps(summary, indent=1, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")
    print(json.dumps(summary, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
