#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""sim_v4.py -- scenario drivers for the source-derived v4 model.

THIS IS THE OUTPUT OF AN ABSTRACT MODEL, NOT A MEASUREMENT OF A DEPLOYMENT.

Uses rp_model.py (two-peer, source-derived retransmission state machine,
split OSK writes, asynchronous write pipeline, WG keypair replay).

Scenarios
  A  refresh cycles.  Main independent scan: arms src, perstage, epoch;
     p in {0,5,10,20,30,40,50}%, 1000 runs/cell, 1 h runs extended until the
     in-flight cycle closes (cap +600 s).  Burst scan: src, beta in
     {5,10,20,40,80} s, p in {10,20,30}% (plus beta=10 at 40/50%), 500
     runs/cell, stationary init.  Phase sensitivity: up vs stationary at
     beta=10,80 and p=20,30% (500 runs; stationary rows come from the burst
     scan, so only `up` rows are emitted here).  `epoch` is the v2 abstraction
     kept only to quantify model error; `perstage` is the old v3 reading (as
     if RespHello were stored/retransmitted); its cycles are not written to
     the CSV but its run rows and cell summary are.
  B  24 h, 400 runs x 14 configurations (the v4 grid), paired crash shared
     downtime, both_stopped and one_stopped metrics, OSK age and kappa,
     crash->outage conversion (outage start within 400 s of a crash while
     PSKs disagree; greedy one-to-one attribution).
  Sensitivity: write-fault/reorder (D,f + forced reorder) on baseline and
     crash-ind-0.20/h (200 runs); downtime sigma {0,0.8,1.2} on
     crash-ind-1.00/h and crash-pair-1.00/h (400 runs); latency
     sensitivity L in {0,0.25,0.5,1.0} at p=30% for independent and burst
     beta=10 (500 runs) in a separate file sensitivity_v4_latency.csv.

W (silent window): W = min(next completion, first erasure, cycle end) -
t_retire, where t_retire is the earliest retirement deadline of the two
sessions installed by the completing handshake that starts the cycle (initial
cycle: 120 s), clipped to >= 0.  With L=0.5 s and p=0, W = 1.5 s and no cycle
has W=0.  With split session creation the largest possible W is 60 - L = 59.5 s.
Attempts are per-cycle counts of InitHello/RespHello/InitConf/EmptyData
transmissions; all messages of a handshake are attributed to the cycle in
which the handshake was created (so the EmptyData acks of a completing
handshake, including duplicate acks, count in the cycle it closes).  Because
L=0.5 s exceeds the first retry delay [0.25,0.5) s, p=0 gives ~9 transmissions
per handshake, not 4 (see rp_model.py docstring).

Deterministic seeds; CSVs contain no timestamps or elapsed fields, so two
consecutive full runs are byte-identical.  elapsed_s lives in the summary JSON
only.

Usage:
  python sim_v4.py [--smoke] [--only {a,b,sens,all}] [--out-dir DIR]
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import math
import pathlib
import time

from rp_model import (
    SEED, A_SIDE, B_SIDE, SIDE_NAME, INF, EPS,
    RP_REKEY_AFTER_RESPONDER, RP_REKEY_AFTER_INITIATOR, RP_REJECT_AFTER,
    HS_EPOCH, WG_REKEY_AFTER, WG_REJECT_AFTER, WG_REKEY_TIMEOUT,
    DOWNTIME_MEDIAN_S, DOWNTIME_SIGMA, DEFAULT_LATENCY,
    PairSimulation, Channel, make_rngs, analyze_timeline,
    simulate_wireguard_keypair, max_transport_key_age, simulate_epoch_arm,
    retransmit_delay, clip_intervals, intersect2, inter_len, complement,
    quantile, describe, r6,
)

SCENARIO_A_RUN_SECONDS = 3600.0
SCENARIO_A_HARD_EXTRA = 600.0
SCENARIO_B_RUN_SECONDS = 24.0 * 3600.0
SCENARIO_B_RUNS = 400
SCENARIO_A_RUNS = 1000
BURST_RUNS = 500

LOSS_LEVELS = [0.0, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50]
ARMS = ["src", "perstage", "epoch"]
# Reduced per-cycle file: cells the paper/checks read cycle-level.  All other
# cells are still fully present in scenario_a_runs.csv (per-run rows) and in
# the cell summaries (windows, attempts by type, erasure counts) of
# sim_v4_summary.json; pass --all-cycles to emit every src cycle.
CYCLES_FILTER = (
    {("src", "independent", 0.0, p, "n/a") for p in LOSS_LEVELS}
    | {("src", "burst", 10.0, 0.3, "stationary"),
       ("src", "burst", 80.0, 0.3, "stationary"),
       ("src", "burst", 10.0, 0.3, "up"),
       ("src", "burst", 80.0, 0.3, "up")}
)

A_WINDOW_NOTE = (
    "W = min(next completion, first erasure, cycle end) - earliest session "
    "retire, clipped >= 0, NOT clipped to 60 s.  Nominal cap is 60 s "
    "(Trej-Treq) when both sessions are created at the cycle start; at p=0 "
    "W=1.5 s and zero windows = 0.  W > 60 s occurs only when the previous "
    "handshake's InitConf was delayed by >10 s so that t_retire = t_resp+130 "
    "falls before t0+120 and the refresh handshake outlasts 60 s: the old "
    "initiator session's nominal die is t0+180-Delta and is skipped if the "
    "next RespHello replaces it first; if not, or if the other session dies "
    "at t0+180 before the next completion, the cycle can be erased with "
    "W > 60 (one observed row).  Observed max in v5: 65.84 s (src ind p=50), "
    "69.29 s (src burst beta=10 p=50), 62.83 s (perstage ind p=50); hard "
    "bound is the handshake lifetime 180 s + L.  At p=30 max W = 59.5/60.0 s.")
A_W_GT_60_NOTE = (
    "nominal W cap is 60 s (Trej-Treq) when both sessions are created at the "
    "cycle start.  W can exceed 60 s only when the previous handshake's "
    "InitConf was delayed by >10 s: t_retire = t_resp+130 falls before "
    "t0+120 and the refresh handshake outlasts 60 s.  The old initiator "
    "session's nominal die is t0+180-Delta; it is skipped if the next "
    "RespHello replaces it first.  If not, or if the other session dies at "
    "t0+180 before the next completion, the cycle can be erased with W > 60 "
    "(one observed row: 64.20 s).  Hard bound = handshake lifetime 180 s + "
    "L.  W is NOT clipped.")
BURST_BETAS = [5.0, 10.0, 20.0, 40.0, 80.0]
BURST_LOSSES = [0.10, 0.20, 0.30]
BURST_EXTRA_LOSSES = [0.40, 0.50]        # beta=10 only
PHASE_BETAS = [10.0, 80.0]
PHASE_LOSSES = [0.20, 0.30]
LATENCY_LEVELS = [0.0, 0.25, 0.5, 1.0]
LATENCY_LOSS = 0.30

NEVER_TRANSIENT_MEAN_S = 3600.0
RPBLOCK_PERM_START_S = 3600.0
RPBLOCK_TRANSIENT_MEAN_S = 3600.0
CRASH_OUTAGE_WINDOW_S = 400.0
SENS_WRITE_RUNS = 200
SENS_SIGMA_RUNS = 400
LATENCY_RUNS = 500

# Scenario B grid (same 14 configurations as v4):
#   (label, loss, q_never_persistent, q_never_transient, crash_rate,
#    crash_mode, block_kind)
CONFIG_B = [
    ("baseline",              0.05, 0.00, 0.00, 0.00, None,          None),
    ("never-persistent-5pct", 0.05, 0.05, 0.00, 0.00, None,          None),
    ("never-persistent-25pct", 0.05, 0.25, 0.00, 0.00, None,         None),
    ("never-transient-5pct",  0.05, 0.00, 0.05, 0.00, None,          None),
    ("never-transient-25pct", 0.05, 0.00, 0.25, 0.00, None,          None),
    ("crash-ind-0.05/h",      0.05, 0.00, 0.00, 0.05, "independent", None),
    ("crash-ind-0.20/h",      0.05, 0.00, 0.00, 0.20, "independent", None),
    ("crash-ind-1.00/h",      0.05, 0.00, 0.00, 1.00, "independent", None),
    ("crash-pair-0.05/h",     0.05, 0.00, 0.00, 0.05, "paired",      None),
    ("crash-pair-0.20/h",     0.05, 0.00, 0.00, 0.20, "paired",      None),
    ("crash-pair-1.00/h",     0.05, 0.00, 0.00, 1.00, "paired",      None),
    ("rpblocked-perm",        0.05, 0.00, 0.00, 0.00, None,          "perm"),
    ("rpblocked-transient",   0.05, 0.00, 0.00, 0.00, None,          "transient"),
    ("mixed",                 0.10, 0.00, 0.10, 0.20, "independent", None),
]
CONFIG_B_MAP = {c[0]: c for c in CONFIG_B}

# ------------------------------------------------------------- CSV schemas
A_RUN_FIELDS = [
    "arm", "channel", "beta", "p", "phase", "latency_s", "run",
    "cycles", "erased_cycles", "erased", "any_erasure", "erasure_events",
    "window_sum_s", "mean_window_s", "min_window_s", "max_window_s",
    "p95_window_s", "zero_window_cycles",
    "att_hello", "att_resp", "att_conf", "att_empty", "attempts",
    "psk_writes", "psk_write_failures", "write_reorders", "handshakes",
    "mismatch_s", "stuck_mismatch_s", "down_s", "kappa_gt180_s",
    "distinct_decision_points", "wg_keypair_replacements",
    "wg_handshake_failures", "actual_end_s", "first_erasure_s",
    "suppressed_initiation", "hs_expirations", "hs_aborted",
    "duplicate_initconfs", "ignored_messages",
]
A_CYCLE_FIELDS = [
    "arm", "channel", "beta", "p", "phase", "run", "cycle",
    "outcome",
    "t_start_s", "t_retire_s", "t_die_s", "t_success_s", "t_erasure_s",
    "t_end_s", "silent_window_s",
    "att_hello", "att_resp", "att_conf", "att_empty", "attempts",
    "psk_mismatch_s", "stuck_mismatch_s", "dataplane_down_s",
    "kappa_gt180_s", "wg_handshake_failures", "distinct_decision_points",
    "wg_keypair_age_at_erasure_s",
]
A_METRIC_COLS = [
    "silent_window_s", "attempts", "att_hello", "att_resp", "att_conf",
    "att_empty", "psk_mismatch_s", "stuck_mismatch_s", "dataplane_down_s",
    "kappa_gt180_s", "wg_handshake_failures", "distinct_decision_points",
]
B_FIELDS = [
    "kind", "setting", "config", "run", "mode", "never_mode", "loss",
    "classic_pq_unprotected_s", "kappa_gt180_s",
    "mismatch_forwarding_s", "mismatch_stuck_forwarding_s",
    "mismatch_erasure_forwarding_s", "mismatch_split_forwarding_s",
    "dataplane_down_s", "healthy_forwarding_s", "healthy_residual_s",
    "silent_s", "frozen_s", "one_stopped_s",
    "osk_age_gt180_s", "max_osk_age_s", "max_kappa_s",
    "max_transport_key_age_s", "transport_key_age_gt_180_s",
    "psk_writes", "psk_write_failures", "write_reorders",
    "write_close_pairs", "reorder_pushes",
    "wg_keypair_replacements", "distinct_decision_points",
    "decision_points", "wg_handshake_failures",
    "n_crashes", "n_crashes_with_outage", "n_outage_intervals",
    "n_erasures", "erasures_with_outage",
    "max_single_psk_age_s", "recovery_s", "reachable_at_s",
    "first_negotiation_s", "first_erasure_s",
    "block_start_s", "block_end_s", "block_to_erasure_s",
    "block_to_dataplane_down_s", "erasure_to_dataplane_down_s",
    "suppressed_initiation", "hs_expirations", "duplicate_initconfs",
    "ignored_messages", "actual_end_s",
    "write_delay_max_s", "write_fail_prob", "reorder_mode",
    "downtime_sigma", "downtime_median_s",
]
B_METRIC_COLS = [
    "classic_pq_unprotected_s", "kappa_gt180_s",
    "mismatch_forwarding_s", "mismatch_stuck_forwarding_s",
    "mismatch_erasure_forwarding_s", "mismatch_split_forwarding_s",
    "dataplane_down_s", "healthy_forwarding_s", "healthy_residual_s",
    "silent_s", "frozen_s", "one_stopped_s",
    "osk_age_gt180_s", "max_osk_age_s", "max_kappa_s",
    "max_transport_key_age_s", "transport_key_age_gt_180_s",
    "psk_writes", "psk_write_failures", "write_reorders",
    "write_close_pairs", "reorder_pushes",
    "wg_keypair_replacements", "distinct_decision_points",
    "wg_handshake_failures",
    "n_crashes", "n_crashes_with_outage", "n_outage_intervals",
    "n_erasures", "erasures_with_outage",
    "max_single_psk_age_s", "recovery_s",
    "block_to_erasure_s", "block_to_dataplane_down_s",
    "erasure_to_dataplane_down_s",
    "suppressed_initiation", "hs_expirations", "duplicate_initconfs",
    "ignored_messages",
]
B_TIME_COLS = [
    "classic_pq_unprotected_s", "kappa_gt180_s", "mismatch_forwarding_s",
    "mismatch_stuck_forwarding_s", "mismatch_erasure_forwarding_s",
    "mismatch_split_forwarding_s", "dataplane_down_s",
    "healthy_forwarding_s", "healthy_residual_s", "silent_s",
    "frozen_s", "one_stopped_s", "osk_age_gt180_s", "max_osk_age_s",
    "max_kappa_s", "max_transport_key_age_s", "max_single_psk_age_s",
]
LAT_FIELDS = [
    "latency_s", "channel", "beta", "p", "phase", "run", "cycles",
    "erased_cycles", "any_erasure", "erasure_events",
    "window_sum_s", "mean_window_s", "p95_window_s", "max_window_s",
    "zero_window_cycles", "att_hello", "att_resp", "att_conf", "att_empty",
    "attempts", "psk_mismatch_s", "stuck_mismatch_s", "dataplane_down_s",
    "kappa_gt180_s", "actual_end_s",
]


# ============================================================ scenario A
def _a_base(arm, channel, beta, p, phase, run_idx):
    return "%d|a|%s|%s|%s|%s|%s|%d" % (
        SEED, arm, channel, str(float(beta)), str(float(p)), phase, run_idx)


def _build_cycles(rp, tl, run_end, arm, channel, beta, p, phase, latency,
                  run_idx, write_cycles, single_initiator=False):
    """Build cycle records and run aggregates from an RP run."""
    comps = rp["completions"]
    ers = rp["erasure_events"]
    actual_end = rp["actual_end"]
    comp_at = {c["t"]: c for c in comps}
    if single_initiator:
        # Only A initiates; its initiator session (created at RespHello
        # receipt = completion - L) retires at +130 and dies at +180.  B's
        # responder session retires at +120 but cannot initiate.
        starts = [{"start": 0.0, "t_retire": RP_REKEY_AFTER_INITIATOR,
                   "t_die": RP_REJECT_AFTER, "init": True}]
        for c in comps:
            if c["t"] <= run_end + 1e-9:
                starts.append({"start": c["t"],
                               "t_retire": c["t_resp"] + RP_REKEY_AFTER_INITIATOR,
                               "t_die": c["t_resp"] + RP_REJECT_AFTER,
                               "init": False})
    else:
        starts = [{"start": 0.0, "t_retire": RP_REKEY_AFTER_RESPONDER,
                   "t_die": RP_REJECT_AFTER, "init": True}]
        for c in comps:
            if c["t"] <= run_end + 1e-9:
                starts.append({"start": c["t"], "t_retire": c["t_retire"],
                               "t_die": c["t_die"], "init": False})
    starts.sort(key=lambda s: s["start"])

    fail_times = tl["fail_times"]
    writes = rp["writes"]
    creations = tl["creations"]
    disagree = tl["disagree"]
    stuck = tl["stuck_disagree"]
    down = tl["down"]
    kappa = tl["kappa_over_fwd"]

    # handshake -> cycle assignment: cycle with start < hs.created <= t_end
    cyc_recs = []
    for s in starts:
        st = s["start"]
        nxt = None
        for c in comps:
            if c["t"] > st + 1e-9:
                nxt = c
                break
        t_c = nxt["t"] if nxt is not None else None
        t_e = None
        if t_c is not None:
            for e in ers:
                if st + 1e-9 < e < t_c - 1e-9:
                    t_e = e
                    break
                if e >= t_c - 1e-9:
                    break
            t_end = t_c
        else:
            for e in ers:
                if e > st + 1e-9:
                    t_e = e
                    break
            t_end = t_e if t_e is not None else actual_end
        close = min([x for x in (t_c, t_e, actual_end) if x is not None])
        window = max(0.0, close - s["t_retire"])
        outcome = "erased" if t_e is not None else "rekeyed"
        if t_c is not None:
            closing_init = SIDE_NAME[nxt["initiator"]]
        else:
            closing_init = "-"
        rec = {
            "start": st, "t_retire": s["t_retire"], "t_die": s["t_die"],
            "t_success": t_c, "t_erasure": t_e, "t_end": t_end,
            "silent_window_s": window, "outcome": outcome,
            "closing_initiator": closing_init,
            "att": {"att_hello": 0, "att_resp": 0, "att_conf": 0,
                    "att_empty": 0},
            "t_end_ts": t_end,
        }
        cyc_recs.append(rec)

    # assign handshakes to cycles
    hs_to_cycle = {}
    t_ends = [c["t_end"] for c in cyc_recs]
    for hid, created in rp["hs_created"].items():
        idx = bisect.bisect_left(t_ends, created - 1e-9)
        if idx >= len(cyc_recs):
            idx = len(cyc_recs) - 1
        if cyc_recs[idx]["start"] - 1e-9 <= created <= cyc_recs[idx]["t_end"] + 1e-9:
            hs_to_cycle[hid] = idx
        elif idx > 0 and cyc_recs[idx - 1]["start"] - 1e-9 <= created \
                <= cyc_recs[idx - 1]["t_end"] + 1e-9:
            hs_to_cycle[hid] = idx - 1
    for txe in rp["tx_log"]:
        idx = hs_to_cycle.get(txe["hs_id"])
        if idx is None:
            continue
        key = {"InitHello": "att_hello", "RespHello": "att_resp",
               "InitConf": "att_conf", "EmptyData": "att_empty"}[txe["msg_type"]]
        cyc_recs[idx]["att"][key] += 1

    # closing initiator for erased cycles: last handshake created in window
    for idx, rec in enumerate(cyc_recs):
        if rec["closing_initiator"] == "-":
            hs_in = [(created, hid) for hid, created in rp["hs_created"].items()
                     if rec["start"] - 1e-9 <= created <= rec["t_end"] + 1e-9]
            if hs_in:
                hs_in.sort()
                hid = hs_in[-1][1]
                for txe in rp["tx_log"]:
                    if txe["hs_id"] == hid and txe["msg_type"] == "InitHello":
                        rec["closing_initiator"] = SIDE_NAME[txe["side"]]
                        break

    cycle_rows = []
    for k, rec in enumerate(cyc_recs):
        st = rec["start"]
        en = rec["t_end"]
        iv = [(st, en)]
        rec["cycle"] = k
        rec["psk_mismatch_s"] = inter_len(intersect2(disagree, iv))
        rec["stuck_mismatch_s"] = inter_len(intersect2(stuck, iv))
        rec["dataplane_down_s"] = inter_len(intersect2(down, iv))
        rec["kappa_gt180_s"] = inter_len(intersect2(kappa, iv))
        rec["wg_handshake_failures"] = sum(
            1 for f in fail_times if st + 1e-9 < f <= en + 1e-9)
        rec["distinct_decision_points"] = (
            sum(1 for w in writes if st + 1e-9 < w["issue_t"] <= en + 1e-9)
            + sum(1 for c in creations if st + 1e-9 < c <= en + 1e-9))
        if rec["t_erasure"] is not None:
            j = bisect.bisect_right(creations, rec["t_erasure"] + 1e-9) - 1
            rec["wg_keypair_age_at_erasure_s"] = (
                rec["t_erasure"] - creations[j] if j >= 0 else -1.0)
        else:
            rec["wg_keypair_age_at_erasure_s"] = -1.0
        rec["key_age_s"] = rec["t_die"] - st
        rec["attempts"] = sum(rec["att"].values())
        if write_cycles:
            row = {
                "arm": arm, "channel": channel, "beta": r6(beta),
                "p": r6(p), "phase": phase, "latency_s": r6(latency),
                "run": run_idx, "cycle": k,
                "closing_initiator": rec["closing_initiator"],
                "outcome": rec["outcome"],
                "t_start_s": r6(st), "t_retire_s": r6(rec["t_retire"]),
                "t_die_s": r6(rec["t_die"]),
                "t_success_s": r6(rec["t_success"]) if rec["t_success"] is not None else -1.0,
                "t_erasure_s": r6(rec["t_erasure"]) if rec["t_erasure"] is not None else -1.0,
                "t_end_s": r6(en),
                "silent_window_s": r6(rec["silent_window_s"]),
                "att_hello": rec["att"]["att_hello"],
                "att_resp": rec["att"]["att_resp"],
                "att_conf": rec["att"]["att_conf"],
                "att_empty": rec["att"]["att_empty"],
                "attempts": rec["attempts"],
                "psk_mismatch_s": r6(rec["psk_mismatch_s"]),
                "stuck_mismatch_s": r6(rec["stuck_mismatch_s"]),
                "dataplane_down_s": r6(rec["dataplane_down_s"]),
                "kappa_gt180_s": r6(rec["kappa_gt180_s"]),
                "wg_handshake_failures": rec["wg_handshake_failures"],
                "distinct_decision_points": rec["distinct_decision_points"],
                "wg_keypair_age_at_erasure_s": r6(rec["wg_keypair_age_at_erasure_s"]),
            }
            cycle_rows.append(row)

    wins = [c["silent_window_s"] for c in cyc_recs]
    wsorted = sorted(wins)
    erased_cycles = sum(1 for c in cyc_recs if c["outcome"] == "erased")
    run_row = {
        "arm": arm, "channel": channel, "beta": r6(beta), "p": r6(p),
        "phase": phase, "latency_s": r6(latency), "run": run_idx,
        "cycles": len(cyc_recs), "erased_cycles": erased_cycles,
        "erased": erased_cycles,
        "any_erasure": 1 if erased_cycles > 0 else 0,
        "erasure_events": len(ers),
        "window_sum_s": r6(sum(wins)),
        "mean_window_s": r6(sum(wins) / len(wins)) if wins else 0.0,
        "min_window_s": r6(wsorted[0]) if wins else 0.0,
        "max_window_s": r6(wsorted[-1]) if wins else 0.0,
        "p95_window_s": r6(quantile(wsorted, 0.95)) if wins else 0.0,
        "zero_window_cycles": sum(1 for w in wins if w <= 1e-9),
        "att_hello": sum(c["att"]["att_hello"] for c in cyc_recs),
        "att_resp": sum(c["att"]["att_resp"] for c in cyc_recs),
        "att_conf": sum(c["att"]["att_conf"] for c in cyc_recs),
        "att_empty": sum(c["att"]["att_empty"] for c in cyc_recs),
        "attempts": sum(c["attempts"] for c in cyc_recs),
        "psk_writes": rp["psk_writes"],
        "psk_write_failures": rp["write_failures"],
        "write_reorders": rp["write_reorders"],
        "handshakes": len(comps),
        "mismatch_s": r6(inter_len(intersect2(disagree, [(0.0, actual_end)]))),
        "stuck_mismatch_s": r6(inter_len(intersect2(stuck, [(0.0, actual_end)]))),
        "down_s": r6(tl["dataplane_down_s"]),
        "kappa_gt180_s": r6(tl["kappa_gt180_s"]),
        "distinct_decision_points": (rp["psk_writes"]
                                     + len(creations) - 1),
        "wg_keypair_replacements": len(creations) - 1,
        "wg_handshake_failures": tl["wg_failures"],
        "actual_end_s": r6(actual_end),
        "first_erasure_s": r6(ers[0]) if ers else -1.0,
        "suppressed_initiation": rp["suppressed_initiation"],
        "hs_expirations": rp["hs_expirations"],
        "hs_aborted": rp["hs_aborted"],
        "duplicate_initconfs": rp["duplicate_initconfs"],
        "ignored_messages": rp["ignored_messages"],
    }
    for col in A_CYCLE_FIELDS:
        pass
    return run_row, cycle_rows, cyc_recs


def _a_src_run(arm, channel, beta, p, phase, run_idx, latency,
               single_initiator=False):
    base = _a_base(arm, channel, beta, p, phase, run_idx)
    rngs = make_rngs(base)
    cfg = {"scenario": "a", "run_seconds": SCENARIO_A_RUN_SECONDS,
           "hard_end": SCENARIO_A_RUN_SECONDS + SCENARIO_A_HARD_EXTRA,
           "latency": latency, "arm": arm, "start_negotiated": True,
           "channel": channel, "loss": p,
           "beta": beta if channel == "burst" else 10.0,
           "phase": phase if channel == "burst" else "stationary",
           "crash_rate": 0.0, "crash_mode": None,
           "single_initiator": bool(single_initiator)}
    sim = PairSimulation(cfg, rngs)
    rp = sim.run()
    tl = analyze_timeline(rp, rp["actual_end"])
    # always build cycle rows; scenario_a_cell decides what to write to CSV
    return _build_cycles(rp, tl, SCENARIO_A_RUN_SECONDS, arm, channel, beta,
                         p, phase, latency, run_idx, True,
                         single_initiator=bool(single_initiator))


def _a_epoch_run(p, run_idx):
    base = "%d|a|epoch|independent|0.0|%s|n/a|%d" % (SEED, str(float(p)), run_idx)
    rng = make_rngs(base)["epoch"]
    cycles = simulate_epoch_arm(p, rng, SCENARIO_A_RUN_SECONDS)
    actual_end = cycles[-1]["t_end"]
    mismatch = []
    for c in cycles:
        if c["outcome"] == "erased" and c["t_end"] > c["die"] + 1e-9:
            mismatch.append((c["die"], c["t_end"]))
    mismatch = clip_intervals(mismatch, 0.0, actual_end)
    wg = simulate_wireguard_keypair(mismatch, actual_end, True)
    creations = wg["creations"]
    down = wg["down_intervals"]
    fail_times = wg["fail_times"]

    cyc_recs = []
    cycle_rows = []
    for k, c in enumerate(cycles):
        st = c["start"]
        en = c["t_end"]
        iv = [(st, en)]
        erased = c["outcome"] == "erased"
        attempts = c["attempts"]
        att = {"att_hello": attempts, "att_resp": attempts,
               "att_conf": attempts, "att_empty": 0 if erased else 1}
        psk_mm = inter_len(intersect2(mismatch, iv))
        down_s = inter_len(intersect2(down, iv))
        wg_fail = sum(1 for f in fail_times if st + 1e-9 < f <= en + 1e-9)
        dp = (1 if erased else 2) + sum(
            1 for cr in creations if st + 1e-9 < cr <= en + 1e-9)
        t_e = c["t_erasure"]
        if t_e is not None:
            j = bisect.bisect_right(creations, t_e + 1e-9) - 1
            kp_age = t_e - creations[j] if j >= 0 else -1.0
        else:
            kp_age = -1.0
        rec = {"start": st, "t_retire": c["retire"], "t_die": c["die"],
               "t_success": c["t_success"], "t_erasure": t_e,
               "t_end": en, "silent_window_s": c["window"],
               "outcome": c["outcome"],
               "closing_initiator": "B", "att": att,
               "attempts": sum(att.values()),
               "psk_mismatch_s": psk_mm, "stuck_mismatch_s": psk_mm,
               "dataplane_down_s": down_s, "kappa_gt180_s": 0.0,
               "wg_handshake_failures": wg_fail,
               "distinct_decision_points": dp,
               "wg_keypair_age_at_erasure_s": kp_age,
               "key_age_s": c["die"] - st}
        cyc_recs.append(rec)
        cycle_rows.append({
            "arm": "epoch", "channel": "independent", "beta": 0.0,
            "p": r6(p), "phase": "n/a", "latency_s": 0.0, "run": run_idx,
            "cycle": k, "closing_initiator": "B",
            "outcome": rec["outcome"],
            "t_start_s": r6(st), "t_retire_s": r6(rec["t_retire"]),
            "t_die_s": r6(rec["t_die"]),
            "t_success_s": r6(rec["t_success"]) if rec["t_success"] is not None else -1.0,
            "t_erasure_s": r6(t_e) if t_e is not None else -1.0,
            "t_end_s": r6(en), "silent_window_s": r6(rec["silent_window_s"]),
            "att_hello": att["att_hello"], "att_resp": att["att_resp"],
            "att_conf": att["att_conf"], "att_empty": att["att_empty"],
            "attempts": rec["attempts"],
            "psk_mismatch_s": r6(psk_mm), "stuck_mismatch_s": r6(psk_mm),
            "dataplane_down_s": r6(down_s), "kappa_gt180_s": 0.0,
            "wg_handshake_failures": wg_fail,
            "distinct_decision_points": dp,
            "wg_keypair_age_at_erasure_s": r6(kp_age),
        })

    wins = [c["silent_window_s"] for c in cyc_recs]
    wsorted = sorted(wins)
    erased_cycles = sum(1 for c in cyc_recs if c["outcome"] == "erased")
    rekeyed = len(cyc_recs) - erased_cycles
    psk_writes = 2 * rekeyed + 1 * erased_cycles
    replacements = len(creations) - 1
    run_row = {
        "arm": "epoch", "channel": "independent", "beta": 0.0, "p": r6(p),
        "phase": "n/a", "latency_s": 0.0, "run": run_idx,
        "cycles": len(cyc_recs), "erased_cycles": erased_cycles,
        "erased": erased_cycles,
        "any_erasure": 1 if erased_cycles > 0 else 0,
        "erasure_events": erased_cycles,
        "window_sum_s": r6(sum(wins)),
        "mean_window_s": r6(sum(wins) / len(wins)) if wins else 0.0,
        "min_window_s": r6(wsorted[0]) if wins else 0.0,
        "max_window_s": r6(wsorted[-1]) if wins else 0.0,
        "p95_window_s": r6(quantile(wsorted, 0.95)) if wins else 0.0,
        "zero_window_cycles": sum(1 for w in wins if w <= 1e-9),
        "att_hello": sum(c["att"]["att_hello"] for c in cyc_recs),
        "att_resp": sum(c["att"]["att_resp"] for c in cyc_recs),
        "att_conf": sum(c["att"]["att_conf"] for c in cyc_recs),
        "att_empty": sum(c["att"]["att_empty"] for c in cyc_recs),
        "attempts": sum(c["attempts"] for c in cyc_recs),
        "psk_writes": psk_writes,
        "psk_write_failures": 0, "write_reorders": 0,
        "handshakes": rekeyed,
        "mismatch_s": r6(inter_len(mismatch)),
        "stuck_mismatch_s": r6(inter_len(mismatch)),
        "down_s": r6(inter_len(down)),
        "kappa_gt180_s": 0.0,
        "distinct_decision_points": psk_writes + replacements,
        "wg_keypair_replacements": replacements,
        "wg_handshake_failures": wg["failures"],
        "actual_end_s": r6(actual_end),
        "first_erasure_s": r6(cyc_recs[0]["t_erasure"])
        if erased_cycles and cyc_recs[0]["t_erasure"] is not None
        else -1.0,
        "suppressed_initiation": 0, "hs_expirations": 0, "hs_aborted": 0,
        "duplicate_initconfs": 0, "ignored_messages": 0,
    }
    # first_erasure = first erasure event anywhere
    first_er = [c["t_erasure"] for c in cyc_recs if c["t_erasure"] is not None]
    run_row["first_erasure_s"] = r6(min(first_er)) if first_er else -1.0
    return run_row, cycle_rows, cyc_recs


def scenario_a_cell(arm, channel, beta, p, phase, latency, runs, cycle_writer,
                    run_writer, write_cycles):
    run_rows = []
    cyc_rows = []
    for run_idx in range(runs):
        if arm == "epoch":
            run_row, cycle_rows, cyc_recs = _a_epoch_run(p, run_idx)
        else:
            run_row, cycle_rows, cyc_recs = _a_src_run(
                arm, channel, beta, p, phase, run_idx, latency)
        run_rows.append(run_row)
        cyc_rows.extend(cycle_rows)
        run_writer.writerow(run_row)
        if write_cycles:
            for row in cycle_rows:
                cycle_writer.writerow(row)
    wins = [c["silent_window_s"] for c in cyc_rows]
    wins_sorted = sorted(wins)
    n_cycles = len(cyc_rows)
    n_erased = sum(1 for c in cyc_rows if c["outcome"] == "erased")
    n_runs = len(run_rows)
    n_erased_runs = sum(int(r["any_erasure"]) for r in run_rows)
    upper95 = 1.0 - 0.05 ** (1.0 / n_runs) if n_runs else 1.0
    atts = {}
    for col in ("att_hello", "att_resp", "att_conf", "att_empty", "attempts",
                "psk_mismatch_s", "stuck_mismatch_s", "dataplane_down_s"):
        vals = [float(c[col]) for c in cyc_rows]
        atts[col] = r6(sum(vals) / len(vals)) if vals else 0.0
    cell = {
        "arm": arm, "channel": channel, "beta": r6(beta), "p": r6(p),
        "phase": phase, "latency_s": r6(latency),
        "n_runs": n_runs, "n_cycles": n_cycles,
        "n_erased_cycles": n_erased, "n_erased_runs": n_erased_runs,
        "n_erasure_events": int(sum(r["erasure_events"] for r in run_rows)),
        "rate_cycles": r6(n_erased / n_cycles) if n_cycles else 0.0,
        "rate_runs_any": r6(n_erased_runs / n_runs) if n_runs else 0.0,
        "run_upper95_one_sided": r6(upper95),
        "zero_window_count": sum(1 for w in wins if w <= 1e-9),
        "zero_window_fraction": r6(sum(1 for w in wins if w <= 1e-9) / len(wins))
        if wins else 0.0,
        "w_gt_60_count": sum(1 for w in wins if w > 60.0 + 1e-9),
        "windows": describe(wins),
        "attempts_by_type": atts,
        "metrics": {c: describe([float(x[c]) for x in cyc_rows])
                    for c in A_METRIC_COLS},
        "runs": {c: describe([float(r[c]) for r in run_rows])
                 for c in ("attempts", "erased_cycles", "actual_end_s",
                           "down_s", "mismatch_s", "stuck_mismatch_s")},
    }
    return cell


def _cycles_selected(arm, channel, beta, p, phase="n/a", all_cycles=False):
    if all_cycles:
        return True
    return (arm, channel, round(float(beta), 6), round(float(p), 6),
            phase) in CYCLES_FILTER


def run_scenario_a(out_dir, runs, run_writer, cycle_writer, cells,
                   all_cycles=False, burst_runs=None):
    if burst_runs is None:
        burst_runs = runs
    # independent main scan: src, perstage, epoch
    for arm in ARMS:
        for p in LOSS_LEVELS:
            key = "%s|independent|0.0|%.2f|n/a|0.5" % (arm, p)
            cell = scenario_a_cell(arm, "independent", 0.0, p, "n/a",
                                   DEFAULT_LATENCY, runs, cycle_writer,
                                   run_writer,
                                   write_cycles=_cycles_selected(
                                       arm, "independent", 0.0, p, "n/a",
                                       all_cycles))
            cells[key] = cell
            print("  A %-8s ind  p=%.2f: runs=%d cycles=%d erased=%d "
                  "meanW=%.2f att=%.2f [%s]"
                  % (arm, p, cell["n_runs"], cell["n_cycles"],
                     cell["n_erased_cycles"], cell["windows"]["mean"],
                     cell["attempts_by_type"]["attempts"],
                     " ".join("%s=%.2f" % (k, cell["attempts_by_type"][k])
                              for k in ("att_hello", "att_resp", "att_conf",
                                        "att_empty"))))
    # burst scan: src, stationary
    for beta in BURST_BETAS:
        losses = list(BURST_LOSSES)
        if beta == 10.0:
            losses += BURST_EXTRA_LOSSES
        for p in losses:
            key = "src|burst|%s|%.2f|stationary|0.5" % (str(float(beta)), p)
            cell = scenario_a_cell("src", "burst", beta, p, "stationary",
                                   DEFAULT_LATENCY, burst_runs, cycle_writer,
                                   run_writer,
                                   write_cycles=_cycles_selected(
                                       "src", "burst", beta, p, "stationary",
                                       all_cycles))
            cells[key] = cell
            print("  A src      burst beta=%.0f p=%.2f: runs=%d cycles=%d "
                  "erased=%d meanW=%.2f att=%.2f [%s]"
                  % (beta, p, cell["n_runs"], cell["n_cycles"],
                     cell["n_erased_cycles"], cell["windows"]["mean"],
                     cell["attempts_by_type"]["attempts"],
                     " ".join("%s=%.2f" % (k, cell["attempts_by_type"][k])
                              for k in ("att_hello", "att_resp", "att_conf",
                                        "att_empty"))))
    # phase sensitivity: up rows only (stationary counterparts in burst scan)
    for beta in PHASE_BETAS:
        for p in PHASE_LOSSES:
            key = "src|burst|%s|%.2f|up|0.5" % (str(float(beta)), p)
            cell = scenario_a_cell("src", "burst", beta, p, "up",
                                   DEFAULT_LATENCY, burst_runs, cycle_writer,
                                   run_writer,
                                   write_cycles=_cycles_selected(
                                       "src", "burst", beta, p, "up",
                                       all_cycles))
            cells[key] = cell
            print("  A src      burst beta=%.0f p=%.2f phase=up: cycles=%d "
                  "erased=%d meanW=%.2f"
                  % (beta, p, cell["n_cycles"], cell["n_erased_cycles"],
                     cell["windows"]["mean"]))


def run_latency_sensitivity(out_dir, runs, cells):
    path = out_dir / "sensitivity_v4_latency.csv"
    with path.open("w", newline="\n", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=LAT_FIELDS, lineterminator="\n")
        writer.writeheader()
        for channel, beta, phase in (("independent", 0.0, "n/a"),
                                     ("burst", 10.0, "stationary")):
            for lat in LATENCY_LEVELS:
                cell_key = "%s|%s|%.2f|L=%s" % (channel, str(float(beta)),
                                                LATENCY_LOSS, str(float(lat)))
                run_rows = []
                cycle_rows = []
                for run_idx in range(runs):
                    base = "%d|lat|%s|%s|%s|%s|%d" % (
                        SEED, channel, str(float(beta)),
                        str(float(LATENCY_LOSS)), str(float(lat)), run_idx)
                    cfg = {"scenario": "a", "run_seconds": SCENARIO_A_RUN_SECONDS,
                           "hard_end": SCENARIO_A_RUN_SECONDS + SCENARIO_A_HARD_EXTRA,
                           "latency": lat, "arm": "src",
                           "start_negotiated": True, "channel": channel,
                           "loss": LATENCY_LOSS,
                           "beta": beta if channel == "burst" else 10.0,
                           "phase": phase if channel == "burst" else "stationary",
                           "crash_rate": 0.0, "crash_mode": None}
                    sim = PairSimulation(cfg, make_rngs(base))
                    rp = sim.run()
                    tl = analyze_timeline(rp, rp["actual_end"])
                    run_row, cyc, _ = _build_cycles(
                        rp, tl, SCENARIO_A_RUN_SECONDS, "src", channel, beta,
                        LATENCY_LOSS, phase, lat, run_idx, write_cycles=True)
                    run_rows.append(run_row)
                    cycle_rows.extend(cyc)
                    row = {
                        "latency_s": r6(lat), "channel": channel,
                        "beta": r6(beta), "p": r6(LATENCY_LOSS),
                        "phase": phase, "run": run_idx,
                        "cycles": run_row["cycles"],
                        "erased_cycles": run_row["erased_cycles"],
                        "any_erasure": run_row["any_erasure"],
                        "erasure_events": run_row["erasure_events"],
                        "window_sum_s": run_row["window_sum_s"],
                        "mean_window_s": run_row["mean_window_s"],
                        "p95_window_s": run_row["p95_window_s"],
                        "max_window_s": run_row["max_window_s"],
                        "zero_window_cycles": run_row["zero_window_cycles"],
                        "att_hello": run_row["att_hello"],
                        "att_resp": run_row["att_resp"],
                        "att_conf": run_row["att_conf"],
                        "att_empty": run_row["att_empty"],
                        "attempts": run_row["attempts"],
                        "psk_mismatch_s": run_row["mismatch_s"],
                        "stuck_mismatch_s": run_row["stuck_mismatch_s"],
                        "dataplane_down_s": run_row["down_s"],
                        "kappa_gt180_s": run_row["kappa_gt180_s"],
                        "actual_end_s": run_row["actual_end_s"],
                    }
                    writer.writerow(row)
                wins = [c["silent_window_s"] for c in cycle_rows]
                n_cycles = len(cycle_rows)
                n_erased = sum(1 for c in cycle_rows if c["outcome"] == "erased")
                n_runs = len(run_rows)
                n_erased_runs = sum(int(r["any_erasure"]) for r in run_rows)
                cells[cell_key] = {
                    "channel": channel, "beta": r6(beta),
                    "p": r6(LATENCY_LOSS), "phase": phase,
                    "latency_s": r6(lat), "n_runs": n_runs,
                    "n_cycles": n_cycles, "n_erased_cycles": n_erased,
                    "n_erased_runs": n_erased_runs,
                    "rate_cycles": r6(n_erased / n_cycles) if n_cycles else 0.0,
                    "rate_runs_any": r6(n_erased_runs / n_runs) if n_runs else 0.0,
                    "run_upper95_one_sided": r6(1.0 - 0.05 ** (1.0 / n_runs)),
                    "windows": describe(wins),
                    "mean_attempts": describe(
                        [c["attempts"] for c in cycle_rows]),
                    "mean_att_hello": r6(sum(c["att_hello"]
                                             for c in cycle_rows) / n_cycles)
                    if n_cycles else 0.0,
                    "mean_att_resp": r6(sum(c["att_resp"]
                                            for c in cycle_rows) / n_cycles)
                    if n_cycles else 0.0,
                    "mean_att_conf": r6(sum(c["att_conf"]
                                            for c in cycle_rows) / n_cycles)
                    if n_cycles else 0.0,
                    "mean_att_empty": r6(sum(c["att_empty"]
                                             for c in cycle_rows) / n_cycles)
                    if n_cycles else 0.0,
                }
                print("  LAT %-11s beta=%.0f L=%.2f: cycles=%d erased=%d "
                      "meanW=%.2f att=%.2f"
                      % (channel, beta, lat, n_cycles, n_erased,
                         cells[cell_key]["windows"]["mean"],
                         cells[cell_key]["mean_attempts"]["mean"]))
    return cells


# ============================================================ scenario B
def _meta_from_label(label):
    _, loss, qp, qt, cr, cmode, bkind = CONFIG_B_MAP[label]
    return {"loss": loss, "q_persistent": qp, "q_transient": qt,
            "crash_rate": cr, "crash_mode": cmode, "block_kind": bkind}


def _persistent_rp(run_end):
    return {"psk_hist": [[(0.0, 0, "classic")], [(0.0, 0, "classic")]],
            "applied_writes": [], "dead_intervals": [[], []],
            "completions": [], "erasure_events": [], "crash_events": [],
            "writes": [], "actual_end": run_end, "run_end": run_end,
            "psk_writes": 0, "write_failures": 0, "write_reorders": 0,
            "write_close_pairs": 0, "reorder_pushes": 0,
            "suppressed_initiation": 0, "hs_expirations": 0,
            "duplicate_initconfs": 0, "ignored_messages": 0}


def scenario_b_row(label, run_idx, write_params=None, sigma=None,
                   kind="scenario_b", setting=""):
    meta = _meta_from_label(label)
    loss = meta["loss"]
    qp, qt = meta["q_persistent"], meta["q_transient"]
    cr, cmode, bkind = meta["crash_rate"], meta["crash_mode"], meta["block_kind"]
    wp = {"write_delay_max": 0.0, "write_fail_prob": 0.0,
          "reorder_mode": False, "reorder_window": 2.0, "reorder_extra": 2.6}
    if write_params:
        wp.update(write_params)
    sig = DOWNTIME_SIGMA if sigma is None else sigma
    run_end = SCENARIO_B_RUN_SECONDS
    rngs = make_rngs("%d-%s-%d" % (SEED, label, run_idx))
    rs = rngs["setup"]

    u = rs.random()
    drawn_persistent = u < qp
    drawn_transient = (not drawn_persistent) and (u < qp + qt)
    never = drawn_persistent or drawn_transient
    reachable_at = None
    if drawn_transient:
        reachable_at = rs.expovariate(1.0 / NEVER_TRANSIENT_MEAN_S)
    block = None
    block_start = block_end = -1.0
    if bkind == "perm":
        block = {"kind": "perm", "start": RPBLOCK_PERM_START_S}
        block_start = RPBLOCK_PERM_START_S
    elif bkind == "transient":
        bs = rs.random() * run_end
        bd = rs.expovariate(1.0 / RPBLOCK_TRANSIENT_MEAN_S)
        block = {"kind": "transient", "start": bs, "end": bs + bd}
        block_start, block_end = bs, bs + bd

    if drawn_persistent:
        rp = _persistent_rp(run_end)
    else:
        cfg = {"scenario": "b", "run_seconds": run_end, "latency": DEFAULT_LATENCY,
               "arm": "src", "start_negotiated": not never,
               "channel": "independent", "loss": loss, "beta": 10.0,
               "phase": "stationary", "crash_rate": cr, "crash_mode": cmode,
               "downtime_median": DOWNTIME_MEDIAN_S, "downtime_sigma": sig,
               "block": block, "reachable_at": reachable_at,
               "write_delay_max": wp["write_delay_max"],
               "write_fail_prob": wp["write_fail_prob"],
               "reorder_mode": wp["reorder_mode"],
               "reorder_window": wp["reorder_window"],
               "reorder_extra": wp["reorder_extra"]}
        sim = PairSimulation(cfg, rngs)
        rp = sim.run()

    tl = analyze_timeline(rp, run_end)
    down_list = tl["down"]
    disagree = tl["disagree"]
    erasures = rp["erasure_events"]
    crash_times = rp["crash_events"]

    classic_fwd = tl["classic_pq_unprotected_s"]
    kappa_fwd = tl["kappa_gt180_s"]
    mismatch_fwd = tl["mismatch_forwarding_s"]
    mismatch_stuck = tl["mismatch_stuck_forwarding_s"]
    mismatch_erasure = tl["mismatch_erasure_forwarding_s"]
    mismatch_split = tl["mismatch_split_forwarding_s"]
    down_s = tl["dataplane_down_s"]
    healthy_fwd = tl["healthy_forwarding_s"]
    healthy_resid = max(0.0, run_end - classic_fwd - kappa_fwd
                        - mismatch_stuck - down_s)
    silent_s = classic_fwd + kappa_fwd + mismatch_stuck
    frozen_s = inter_len(tl["frozen"])
    one_stopped_s = inter_len(tl["one_stopped"])

    # crash -> outage: outage start within 400 s of a crash while disagreeing
    # (greedy one-to-one; each down interval attributed at most once)
    mm_starts = [a for a, b in disagree]

    def in_disagree(t):
        k = bisect.bisect_right(mm_starts, t + 1e-9) - 1
        return k >= 0 and disagree[k][0] <= t + 1e-9 < disagree[k][1] - 1e-9

    attributed = [False] * len(down_list)
    n_crashes_with_outage = 0
    for c in crash_times:
        for k, (d0, d1) in enumerate(down_list):
            if attributed[k]:
                continue
            if d0 < c - 1e-9:
                continue
            if d0 - c > CRASH_OUTAGE_WINDOW_S + 1e-9:
                break
            if in_disagree(d0):
                attributed[k] = True
                n_crashes_with_outage += 1
                break
    n_crashes = len(crash_times)
    n_outage_intervals = len(down_list)

    # erasures_with_outage: down intervals whose onset follows an erasure write
    # in the same disagreement episode, within one keypair lifetime (+5 s,
    # + write delay allowance)
    n_erasures = len(erasures)
    erasure_applies = [w["apply_t"] for w in rp["applied_writes"]
                       if w["kind"] == "erased" and w["apply_t"] is not None]
    n_erasures_with_outage = 0
    for (d0, d1) in down_list:
        k = bisect.bisect_right(mm_starts, d0 + 1e-9) - 1
        if k < 0 or not (disagree[k][0] <= d0 + 1e-9 < disagree[k][1] - 1e-9):
            continue
        a = disagree[k][0]
        for ta in erasure_applies:
            if a - 1e-9 <= ta <= d0 + 1e-9 \
                    and d0 - ta <= WG_REJECT_AFTER + 5.0 \
                    + wp["write_delay_max"] + 1e-9:
                n_erasures_with_outage += 1
                break

    first_neg = rp["completions"][0]["t"] if rp["completions"] else -1.0
    first_er = erasures[0] if erasures else -1.0
    recovery = -1.0
    if drawn_transient and reachable_at is not None and first_neg >= 0.0 \
            and first_neg >= reachable_at - 1e-9:
        recovery = first_neg - reachable_at

    block_to_erase = block_to_down = erase_to_down = -1.0
    first_er_block = None
    if block_start >= 0.0:
        for e in erasures:
            if e >= block_start - 1e-9:
                first_er_block = e
                break
        if first_er_block is not None:
            block_to_erase = first_er_block - block_start
        for (d0, d1) in down_list:
            if d0 >= block_start - 1e-9:
                block_to_down = d0 - block_start
                break
        if first_er_block is not None:
            for (d0, d1) in down_list:
                if d0 >= first_er_block - 1e-9:
                    erase_to_down = d0 - first_er_block
                    break

    creations = tl["creations"]
    wg_replacements = len(creations) - 1
    psk_writes = rp["psk_writes"]
    dp = psk_writes + wg_replacements

    row = {
        "kind": kind, "setting": setting, "config": label, "run": run_idx,
        "mode": "never_negotiated" if never else "negotiated",
        "never_mode": 1 if never else 0, "loss": r6(loss),
        "classic_pq_unprotected_s": r6(classic_fwd),
        "kappa_gt180_s": r6(kappa_fwd),
        "mismatch_forwarding_s": r6(mismatch_fwd),
        "mismatch_stuck_forwarding_s": r6(mismatch_stuck),
        "mismatch_erasure_forwarding_s": r6(mismatch_erasure),
        "mismatch_split_forwarding_s": r6(mismatch_split),
        "dataplane_down_s": r6(down_s),
        "healthy_forwarding_s": r6(healthy_fwd),
        "healthy_residual_s": r6(healthy_resid),
        "silent_s": r6(silent_s),
        "frozen_s": r6(frozen_s), "one_stopped_s": r6(one_stopped_s),
        "osk_age_gt180_s": r6(tl["osk_age_gt180_s"]),
        "max_osk_age_s": r6(tl["max_osk_age_s"]),
        "max_kappa_s": r6(tl["max_kappa_s"]),
        "max_transport_key_age_s": r6(tl["max_transport_key_age_s"]),
        "transport_key_age_gt_180_s": r6(tl["transport_key_age_gt_180_s"]),
        "psk_writes": psk_writes,
        "psk_write_failures": rp["write_failures"],
        "write_reorders": rp["write_reorders"],
        "write_close_pairs": rp["write_close_pairs"],
        "reorder_pushes": rp["reorder_pushes"],
        "wg_keypair_replacements": wg_replacements,
        "distinct_decision_points": dp, "decision_points": dp,
        "wg_handshake_failures": tl["wg_failures"],
        "n_crashes": n_crashes,
        "n_crashes_with_outage": n_crashes_with_outage,
        "n_outage_intervals": n_outage_intervals,
        "n_erasures": n_erasures,
        "erasures_with_outage": n_erasures_with_outage,
        "max_single_psk_age_s": r6(tl["max_single_psk_age_s"]),
        "recovery_s": r6(recovery) if recovery >= 0 else -1.0,
        "reachable_at_s": r6(reachable_at) if reachable_at is not None else -1.0,
        "first_negotiation_s": r6(first_neg) if first_neg >= 0 else -1.0,
        "first_erasure_s": r6(first_er) if first_er >= 0 else -1.0,
        "block_start_s": r6(block_start) if block_start >= 0 else -1.0,
        "block_end_s": r6(block_end) if block_end >= 0 else -1.0,
        "block_to_erasure_s": r6(block_to_erase),
        "block_to_dataplane_down_s": r6(block_to_down),
        "erasure_to_dataplane_down_s": r6(erase_to_down),
        "suppressed_initiation": rp.get("suppressed_initiation", 0),
        "hs_expirations": rp.get("hs_expirations", 0),
        "duplicate_initconfs": rp.get("duplicate_initconfs", 0),
        "ignored_messages": rp.get("ignored_messages", 0),
        "actual_end_s": r6(run_end),
        "write_delay_max_s": r6(wp["write_delay_max"]),
        "write_fail_prob": r6(wp["write_fail_prob"]),
        "reorder_mode": 1 if wp["reorder_mode"] else 0,
        "downtime_sigma": r6(sig),
        "downtime_median_s": r6(DOWNTIME_MEDIAN_S),
    }
    return row


def _nominal_crash(label):
    meta = _meta_from_label(label)
    cr = meta["crash_rate"]
    if cr <= 0.0:
        return 0.0, 0.0
    clocks = 2 if meta["crash_mode"] == "independent" else 1
    mean_down_h = DOWNTIME_MEDIAN_S * math.exp(DOWNTIME_SIGMA ** 2 / 2.0) / 3600.0
    nominal = cr * 24.0 * clocks
    uptime_adj = clocks * 24.0 / (1.0 / cr + mean_down_h)
    return nominal, uptime_adj


def describe_config(label, runs):
    rows = [scenario_b_row(label, i, kind="scenario_b", setting="main")
            for i in range(runs)]
    meta = _meta_from_label(label)
    metrics = {}
    for col in B_METRIC_COLS:
        metrics[col] = describe([r[col] for r in rows])
    mean_hours = {c: r6(metrics[c]["mean"] / 3600.0) for c in B_TIME_COLS}
    n_crash = sum(r["n_crashes"] for r in rows)
    n_crash_out = sum(r["n_crashes_with_outage"] for r in rows)
    n_er = sum(r["n_erasures"] for r in rows)
    n_er_out = sum(r["erasures_with_outage"] for r in rows)
    nominal, uptime_adj = _nominal_crash(label)
    n_never = sum(r["never_mode"] for r in rows)
    recs = [r["recovery_s"] for r in rows if r["recovery_s"] >= 0.0]
    cfg = {
        "label": label, **meta, "n_runs": runs,
        "realized_never_negotiated_fraction": r6(n_never / runs),
        "n_never": n_never,
        "nominal_crashes_per_run": r6(nominal),
        "uptime_adjusted_expected_crashes_per_run": r6(uptime_adj),
        "observed_mean_crashes_per_run": r6(n_crash / runs),
        "totals": {"n_crashes": n_crash,
                   "n_crashes_with_outage": n_crash_out,
                   "n_erasures": n_er,
                   "erasures_with_outage": n_er_out,
                   "n_outage_intervals": sum(r["n_outage_intervals"]
                                             for r in rows)},
        "crash_conversion_ratio_of_totals": r6(n_crash_out / n_crash)
        if n_crash else 0.0,
        "erasure_outage_ratio_of_totals": r6(n_er_out / n_er)
        if n_er else 0.0,
        "recovery": {"n": len(recs), "mean": r6(sum(recs) / len(recs))
                     if recs else 0.0,
                     "median": r6(quantile(sorted(recs), 0.5)) if recs else 0.0,
                     "max": r6(max(recs)) if recs else 0.0},
        "mean_hours": mean_hours,
        "metrics": metrics,
    }
    return cfg, rows


def run_scenario_b(out_dir, runs, writer):
    configs = {}
    for (label, loss, qp, qt, cr, cmode, bkind) in CONFIG_B:
        cfg, rows = describe_config(label, runs)
        for r in rows:
            writer.writerow(r)
        configs[label] = cfg
        print("  B %-24s noPQ=%5.2fh kappa=%5.2fh mmStuck=%5.3fh mmTot=%5.3fh "
              "down=%5.2fh frozen=%5.2fh oneStop=%5.2fh cr=%.1f crOut=%.1f "
              "er=%.1f"
              % (label, cfg["mean_hours"]["classic_pq_unprotected_s"],
                 cfg["mean_hours"]["kappa_gt180_s"],
                 cfg["mean_hours"]["mismatch_stuck_forwarding_s"],
                 cfg["mean_hours"]["mismatch_forwarding_s"],
                 cfg["mean_hours"]["dataplane_down_s"],
                 cfg["mean_hours"]["frozen_s"],
                 cfg["mean_hours"]["one_stopped_s"],
                 cfg["metrics"]["n_crashes"]["mean"],
                 cfg["metrics"]["n_crashes_with_outage"]["mean"],
                 cfg["metrics"]["n_erasures"]["mean"]))
    return configs


# ============================================================ sensitivity
WRITE_SETTINGS = [
    {"setting": "D=0,f=0", "write_delay_max": 0.0, "write_fail_prob": 0.0,
     "reorder_mode": False},
    {"setting": "D=0.5,f=0", "write_delay_max": 0.5, "write_fail_prob": 0.0,
     "reorder_mode": False},
    {"setting": "D=0,f=0.01", "write_delay_max": 0.0, "write_fail_prob": 0.01,
     "reorder_mode": False},
    {"setting": "D=0.5,f=0.01", "write_delay_max": 0.5, "write_fail_prob": 0.01,
     "reorder_mode": False},
    {"setting": "reorder", "write_delay_max": 0.5, "write_fail_prob": 0.0,
     "reorder_mode": True},
]
WRITE_CONFIGS = ["baseline", "crash-ind-0.20/h"]
SIGMA_SETTINGS = [0.0, 0.8, 1.2]
SIGMA_CONFIGS = ["crash-ind-1.00/h", "crash-pair-1.00/h"]


def _sens_summary(rows, group_keys, metric_cols):
    out = {}
    for row in rows:
        key = tuple(row[k] for k in group_keys)
        out.setdefault(key, []).append(row)
    res = []
    for key, grp in sorted(out.items()):
        entry = {k: v for k, v in zip(group_keys, key)}
        entry["n_runs"] = len(grp)
        entry["metrics"] = {c: describe([r[c] for r in grp])
                            for c in metric_cols}
        entry["totals"] = {
            "n_crashes": sum(r["n_crashes"] for r in grp),
            "n_crashes_with_outage": sum(r["n_crashes_with_outage"] for r in grp),
            "n_erasures": sum(r["n_erasures"] for r in grp),
            "erasures_with_outage": sum(r["erasures_with_outage"] for r in grp),
            "psk_writes": sum(r["psk_writes"] for r in grp),
            "psk_write_failures": sum(r["psk_write_failures"] for r in grp),
            "write_reorders": sum(r["write_reorders"] for r in grp),
            "write_close_pairs": sum(r["write_close_pairs"] for r in grp),
            "reorder_pushes": sum(r["reorder_pushes"] for r in grp),
        }
        res.append(entry)
    return res


def run_sensitivity(out_dir, write_runs, sigma_runs, writer):
    meta = {"write_fault": {"settings": [], "configs": {}},
            "downtime_sigma": {"settings": [], "configs": {}}}
    rows_all = []

    # --- write-fault / reorder
    for cfg_label in WRITE_CONFIGS:
        for st in WRITE_SETTINGS:
            wp = {"write_delay_max": st["write_delay_max"],
                  "write_fail_prob": st["write_fail_prob"],
                  "reorder_mode": st["reorder_mode"]}
            rows = [scenario_b_row(cfg_label, i, write_params=wp,
                                   kind="write_fault", setting=st["setting"])
                    for i in range(write_runs)]
            for r in rows:
                writer.writerow(r)
            rows_all.extend(rows)
            meta["write_fault"]["settings"].append(
                {"kind": "write_fault", "setting": st["setting"],
                 "config": cfg_label, "write_delay_max": st["write_delay_max"],
                 "write_fail_prob": st["write_fail_prob"],
                 "reorder_mode": st["reorder_mode"],
                 "n_runs": write_runs})
            print("  SENS write %-12s %-24s down=%.3fh mmStuck=%.3fh "
                  "fail=%.2f reord=%.2f pushes=%.2f"
                  % (st["setting"], cfg_label,
                     sum(r["dataplane_down_s"] for r in rows) / write_runs / 3600.0,
                     sum(r["mismatch_stuck_forwarding_s"] for r in rows)
                     / write_runs / 3600.0,
                     sum(r["psk_write_failures"] for r in rows) / write_runs,
                     sum(r["write_reorders"] for r in rows) / write_runs,
                     sum(r["reorder_pushes"] for r in rows) / write_runs))

    # --- downtime sigma
    for cfg_label in SIGMA_CONFIGS:
        for sig in SIGMA_SETTINGS:
            st_label = "sigma=%g" % sig
            rows = [scenario_b_row(cfg_label, i, sigma=sig,
                                   kind="downtime_sigma", setting=st_label)
                    for i in range(sigma_runs)]
            for r in rows:
                writer.writerow(r)
            rows_all.extend(rows)
            meta["downtime_sigma"]["settings"].append(
                {"kind": "downtime_sigma", "setting": st_label,
                 "config": cfg_label, "downtime_sigma": sig,
                 "downtime_median_s": DOWNTIME_MEDIAN_S,
                 "n_runs": sigma_runs})
            print("  SENS sigma=%-4g %-24s down=%.3fh frozen=%.2fh "
                  "kappa=%.3fh maxKappa=%.0fs"
                  % (sig, cfg_label,
                     sum(r["dataplane_down_s"] for r in rows) / sigma_runs / 3600.0,
                     sum(r["frozen_s"] for r in rows) / sigma_runs / 3600.0,
                     sum(r["kappa_gt180_s"] for r in rows) / sigma_runs / 3600.0,
                     sum(r["max_kappa_s"] for r in rows) / sigma_runs))

    meta["write_fault"]["summary"] = _sens_summary(
        [r for r in rows_all if r["kind"] == "write_fault"],
        ["setting", "config"],
        ["dataplane_down_s", "mismatch_forwarding_s",
         "mismatch_stuck_forwarding_s", "frozen_s", "one_stopped_s",
         "kappa_gt180_s", "osk_age_gt180_s", "max_osk_age_s", "max_kappa_s",
         "psk_writes", "psk_write_failures", "write_reorders",
         "write_close_pairs", "reorder_pushes", "wg_keypair_replacements"])
    meta["downtime_sigma"]["summary"] = _sens_summary(
        [r for r in rows_all if r["kind"] == "downtime_sigma"],
        ["setting", "config"],
        ["dataplane_down_s", "frozen_s", "one_stopped_s", "kappa_gt180_s",
         "osk_age_gt180_s", "max_osk_age_s", "max_kappa_s",
         "mismatch_stuck_forwarding_s", "n_crashes",
         "n_crashes_with_outage"])
    # per-config metadata for sensitivity configs
    for label in set(WRITE_CONFIGS + SIGMA_CONFIGS):
        meta["write_fault"]["configs"][label] = _meta_from_label(label)
        meta["downtime_sigma"]["configs"][label] = _meta_from_label(label)
    return meta, rows_all


# ============================================================ checks
def run_checks(a_cells, b_configs, b_rows, sens_rows, lat_cells, smoke):
    checks = {}
    # --- scenario A
    max_w = 0.0
    max_w_cell = None
    w_gt60 = 0
    w_gt60_cells = {}
    zero_ok = True
    p0_ok = True
    p0_att = None
    for key, cell in a_cells.items():
        if cell["arm"] == "epoch":
            continue
        w = cell["windows"]["max"]
        if w > max_w:
            max_w = w
            max_w_cell = key
        gt = cell.get("w_gt_60_count", 0)
        if gt:
            w_gt60 += gt
            w_gt60_cells[key] = {"count": gt, "max_s": r6(w)}
        if cell["p"] == 0.0 and cell["arm"] == "src":
            if cell["zero_window_count"] != 0:
                zero_ok = False
            p0_att = cell["attempts_by_type"]["attempts"]
            if not (abs(cell["windows"]["mean"] - 1.5) < 1e-6
                    and abs(p0_att - 9.0) < 0.5):
                p0_ok = False
    checks["a_max_silent_window_s"] = r6(max_w)
    checks["a_max_silent_window_cell"] = max_w_cell
    checks["a_w_gt_60_cycles"] = int(w_gt60)
    checks["a_w_gt_60_cells"] = w_gt60_cells
    checks["a_w_hard_bound_s"] = r6(HS_EPOCH + DEFAULT_LATENCY)
    checks["a_window_within_hard_bound"] = bool(
        max_w <= HS_EPOCH + DEFAULT_LATENCY + 1e-6)
    checks["a_w_gt_60_note"] = A_W_GT_60_NOTE
    checks["a_p0_zero_window_count_is_0"] = zero_ok
    checks["a_p0_mean_window_is_1.5"] = p0_ok
    checks["a_p0_mean_attempts"] = r6(p0_att) if p0_att is not None else None
    checks["a_p0_attempts_note"] = (
        "L=0.5 s > first retry delay [0.25,0.5) s: InitHello/RespHello/"
        "InitConf/EmptyData each ~2.25, total ~9; at L=0 total is 4 and W=0")

    # --- scenario B
    max_tk = max((r["max_transport_key_age_s"] for r in b_rows), default=0.0)
    tk_gt = max((r["transport_key_age_gt_180_s"] for r in b_rows), default=0.0)
    frozen_bad = sum(1 for r in b_rows
                     if r["frozen_s"] > r["one_stopped_s"] + 1e-6)
    pair_frozen_bad = 0
    pair_down = 0.0
    pair_crash_means = {}
    for label, cfg in b_configs.items():
        if cfg["crash_mode"] == "paired":
            rows = [r for r in b_rows if r["config"] == label]
            for r in rows:
                if abs(r["frozen_s"] - r["one_stopped_s"]) > 1e-6:
                    pair_frozen_bad += 1
            pair_down = max(pair_down,
                            cfg["metrics"]["dataplane_down_s"]["mean"])
            pair_crash_means[label] = cfg["observed_mean_crashes_per_run"]
    checks["b_max_transport_key_age_s"] = r6(max_tk)
    checks["b_transport_key_age_gt_180_s"] = r6(tk_gt)
    checks["b_transport_key_age_bounded"] = bool(tk_gt <= 1e-9)
    checks["b_frozen_le_one_stopped_violations"] = int(frozen_bad)
    checks["b_paired_frozen_eq_one_stopped_violations"] = int(pair_frozen_bad)
    checks["b_paired_max_down_hours"] = r6(pair_down / 3600.0)
    checks["b_paired_observed_crashes_per_run"] = pair_crash_means
    # healthy decomposition sums to 24 h
    max_seg_err = 0.0
    for r in b_rows:
        tot = (r["classic_pq_unprotected_s"] + r["kappa_gt180_s"]
               + r["mismatch_stuck_forwarding_s"] + r["dataplane_down_s"]
               + r["healthy_residual_s"])
        max_seg_err = max(max_seg_err, abs(tot - SCENARIO_B_RUN_SECONDS))
    checks["b_max_five_segment_sum_error_s"] = r6(max_seg_err)
    checks["b_five_segments_sum_to_24h"] = bool(max_seg_err <= 1e-3)
    # monotonicity relations
    checks["b_stuck_le_total_mismatch_violations"] = sum(
        1 for r in b_rows
        if r["mismatch_stuck_forwarding_s"] > r["mismatch_forwarding_s"] + 1e-6)
    checks["b_crash_out_le_crashes_violations"] = sum(
        1 for r in b_rows if r["n_crashes_with_outage"] > r["n_crashes"])
    checks["b_erasures_out_le_erasures_violations"] = sum(
        1 for r in b_rows if r["erasures_with_outage"] > r["n_erasures"])
    checks["b_never_rows"] = sum(r["never_mode"] for r in b_rows)
    # non-finite check
    nonfinite = 0
    for r in b_rows + sens_rows:
        for k, v in r.items():
            if isinstance(v, float) and not math.isfinite(v):
                nonfinite += 1
    checks["nonfinite_values"] = nonfinite
    # latency sensitivity: W is bounded by the handshake lifetime, not 60 s
    lat_ok = True
    lat_max = 0.0
    for key, cell in lat_cells.items():
        w = cell["windows"]["max"]
        lat_max = max(lat_max, w)
        if w > HS_EPOCH + cell["latency_s"] + 1e-6:
            lat_ok = False
    checks["latency_max_window_s"] = r6(lat_max)
    checks["latency_window_within_hard_bound"] = lat_ok
    return checks


# ============================================================ main
def build_meta(seed, runs_a, runs_b, smoke, elapsed, constants_extra=None,
               burst_runs=None):
    if burst_runs is None:
        burst_runs = BURST_RUNS
    meta = {
        "script": "data/sim_v4.py",
        "model": "data/rp_model.py",
        "model_name": "source-derived two-peer Rosenpass/WireGuard refresh model (v4)",
        "warning": "output of an abstract model, not a measurement of a deployment",
        "seed": seed,
        "smoke": bool(smoke),
        "elapsed_s": r6(elapsed),
        "scenario_a": {
            "runs_per_cell": runs_a,
            "burst_runs_per_cell": burst_runs,
            "run_seconds": SCENARIO_A_RUN_SECONDS,
            "hard_extra_s": SCENARIO_A_HARD_EXTRA,
            "latency_s": DEFAULT_LATENCY,
            "arms": ARMS,
            "independent_loss_levels": LOSS_LEVELS,
            "burst_betas_s": BURST_BETAS,
            "burst_loss_levels": BURST_LOSSES,
            "burst_extra_beta10_losses": BURST_EXTRA_LOSSES,
            "phase_betas_s": PHASE_BETAS,
            "phase_loss_levels": PHASE_LOSSES,
            "phase_note": "stationary rows are in the burst scan; only up rows "
                          "are emitted by the phase sensitivity",
            "epoch_note": "v2 abstraction: one attempt = 3 messages, joint "
                          "success (1-p)^3, monotonic backoff, no latency, no "
                          "split writes; used only to quantify model error",
            "perstage_note": "old v3 reading: as if RespHello were stored and "
                             "retransmitted by the responder; runs and cell "
                             "summary are emitted, cycles are not",
            "cycle_file_note": "scenario_a_cycles.csv holds a reduced set of "
                               "src-arm cells: independent p in {0,5,10,20,30,"
                               "40,50}% (1000 runs each) and burst beta in "
                               "{10,80} s at p=30%, stationary and up (500 runs "
                               "each).  All other cells (incl. perstage, epoch, "
                               "other burst/phase cells) are fully present in "
                               "scenario_a_runs.csv and in the cell summaries "
                               "(windows, attempts by type, erasure counts); "
                               "pass --all-cycles to emit every src cycle.  "
                               "Epoch/perstage per-cycle rows are never "
                               "written.",
            "cycle_window_note": A_WINDOW_NOTE,
        },
        "scenario_b": {
            "runs_per_config": runs_b,
            "run_seconds": SCENARIO_B_RUN_SECONDS,
            "crash_rate_base": "per-peer per hour of uptime (independent), "
                               "per-pair per hour of uptime (paired); clocks are "
                               "suspended during downtime, so observed counts "
                               "are below rate*24h",
            "downtime_median_s": DOWNTIME_MEDIAN_S,
            "downtime_sigma": DOWNTIME_SIGMA,
            "downtime_mean_s": r6(DOWNTIME_MEDIAN_S
                                  * math.exp(DOWNTIME_SIGMA ** 2 / 2.0)),
            "never_negotiated": "drawn randomly per run (pair-level); q is the "
                                "nominal probability; realised fraction and "
                                "exact n are in configs",
            "crash_conversion_definition": "n_crashes_with_outage counts crash "
                                           "events for which an unattributed "
                                           "data-plane down interval starts "
                                           "within 400 s after the crash while "
                                           "the configured PSKs disagree; "
                                           "greedy one-to-one, paired events "
                                           "counted once",
            "erasure_outage_definition": "erasures_with_outage counts down "
                                         "intervals whose onset follows an "
                                         "erasure write in the same disagreement "
                                         "episode within 180+5 s (+write delay)",
            "mismatch_note": "mismatch_forwarding_s includes the ~L split-write "
                             "transient of every refresh; "
                             "mismatch_stuck_forwarding_s is persistent mismatch "
                             "(erasure or unmatched OSK write); "
                             "mismatch_erasure_forwarding_s is the erasure subset",
            "healthy_note": "healthy_residual_s = 24h - (classic + kappa_gt180 "
                            "+ mismatch_stuck + down), includes normal split "
                            "transients; healthy_forwarding_s excludes all "
                            "mismatch; five segments (classic, kappa_gt180, "
                            "mismatch_stuck, down, healthy_residual) sum to 24h",
        },
        "sensitivity": {
            "write_fault": {"settings": [s["setting"] for s in WRITE_SETTINGS],
                            "configs": WRITE_CONFIGS,
                            "runs": SENS_WRITE_RUNS,
                            "reorder_setting": "D=0.5,f=0; if a write to a peer "
                                               "is issued within 2.0 s after an "
                                               "earlier pending write to the "
                                               "same peer, the earlier write's "
                                               "completion is pushed to at least "
                                               "0.25 s after the later write's "
                                               "completion (adds 2.6 s; "
                                               "mirrors E5's delayed-first "
                                               "wg set child)",
                            "paired_with_scenario_b": "same base seeds as "
                                                      "scenario_b; D=0,f=0 rows "
                                                      "equal scenario_b rows"},
            "downtime_sigma": {"sigmas": SIGMA_SETTINGS,
                               "median_s": DOWNTIME_MEDIAN_S,
                               "configs": SIGMA_CONFIGS,
                               "runs": SENS_SIGMA_RUNS,
                               "paired_with_scenario_b": "sigma=0.8 rows equal "
                                                         "scenario_b rows"},
            "latency": {"levels_s": LATENCY_LEVELS,
                        "loss": LATENCY_LOSS,
                        "channels": ["independent", "burst beta=10"],
                        "runs": LATENCY_RUNS,
                        "file": "sensitivity_v4_latency.csv"},
        },
        "constants": {
            "rp_rekey_after_responder_s": RP_REKEY_AFTER_RESPONDER,
            "rp_rekey_after_initiator_s": RP_REKEY_AFTER_INITIATOR,
            "rp_reject_after_s": RP_REJECT_AFTER,
            "hs_epoch_s": HS_EPOCH,
            "rt_delay_begin_s": 0.5,
            "rt_delay_growth": 2.0,
            "rt_delay_end_s": 10.0,
            "rt_delay_jitter": 0.5,
            "wg_rekey_after_s": WG_REKEY_AFTER,
            "wg_reject_after_s": WG_REJECT_AFTER,
            "wg_rekey_timeout_s": WG_REKEY_TIMEOUT,
            "one_way_latency_s": DEFAULT_LATENCY,
            "crash_outage_window_s": CRASH_OUTAGE_WINDOW_S,
            "reorder_window_s": 2.0,
            "reorder_extra_s": 2.6,
        },
    }
    if constants_extra:
        meta["constants"].update(constants_extra)
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--only", choices=["a", "b", "sens", "all"], default="all")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--all-cycles", action="store_true",
                    help="write every src cycle (large ~115 MB); default is "
                         "the reduced CYCLES_FILTER set")
    args = ap.parse_args()

    here = pathlib.Path(__file__).resolve().parent
    if args.out_dir:
        out = pathlib.Path(args.out_dir)
    else:
        out = here / "sim_v4_smoke" if args.smoke else here
    out.mkdir(parents=True, exist_ok=True)

    runs_a = 20 if args.smoke else SCENARIO_A_RUNS
    burst_runs = 20 if args.smoke else BURST_RUNS
    runs_b = 4 if args.smoke else SCENARIO_B_RUNS
    write_runs = 5 if args.smoke else SENS_WRITE_RUNS
    sigma_runs = 5 if args.smoke else SENS_SIGMA_RUNS
    lat_runs = 10 if args.smoke else LATENCY_RUNS

    t0 = time.time()
    summary = {"meta": {}, "checks": {}}
    a_cells = {}
    b_configs = {}
    b_rows = []
    sens_rows = []
    lat_cells = {}

    if args.only in ("a", "all"):
        ta = time.time()
        with (out / "scenario_a_runs.csv").open("w", newline="\n",
                                                encoding="utf-8") as fr, \
             (out / "scenario_a_cycles.csv").open("w", newline="\n",
                                                  encoding="utf-8") as fc:
            rw = csv.DictWriter(fr, fieldnames=A_RUN_FIELDS, lineterminator="\n",
                                extrasaction="ignore")
            cw = csv.DictWriter(fc, fieldnames=A_CYCLE_FIELDS, lineterminator="\n",
                                extrasaction="ignore")
            rw.writeheader()
            cw.writeheader()
            run_scenario_a(out, runs_a, rw, cw, a_cells,
                           all_cycles=args.all_cycles, burst_runs=burst_runs)
        print("scenario A done in %.1f s" % (time.time() - ta))

    if args.only in ("a", "all"):
        ta = time.time()
        lat_cells = run_latency_sensitivity(out, lat_runs, {})
        print("latency sensitivity done in %.1f s" % (time.time() - ta))

    if args.only in ("b", "all"):
        tb = time.time()
        with (out / "scenario_b_runs.csv").open("w", newline="\n",
                                                encoding="utf-8") as fb:
            bw = csv.DictWriter(fb, fieldnames=B_FIELDS, lineterminator="\n")
            bw.writeheader()
            b_configs = run_scenario_b(out, runs_b, bw)
        b_rows = []
        print("scenario B done in %.1f s" % (time.time() - tb))

    if args.only in ("sens", "all"):
        ts = time.time()
        with (out / "sensitivity_v4_runs.csv").open("w", newline="\n",
                                                    encoding="utf-8") as fs:
            sw = csv.DictWriter(fs, fieldnames=B_FIELDS, lineterminator="\n")
            sw.writeheader()
            sens_meta, sens_rows = run_sensitivity(out, write_runs,
                                                   sigma_runs, sw)
        summary["sensitivity"] = sens_meta
        print("sensitivity done in %.1f s" % (time.time() - ts))
        # gather b rows if scenario B was run in this invocation
        if args.only == "all":
            with (out / "scenario_b_runs.csv").open("r", encoding="utf-8",
                                                    newline="") as fb:
                b_rows = list(csv.DictReader(fb))
            for r in b_rows:
                for k in ("frozen_s", "one_stopped_s", "dataplane_down_s",
                          "kappa_gt180_s", "mismatch_forwarding_s",
                          "mismatch_stuck_forwarding_s",
                          "transport_key_age_gt_180_s",
                          "max_transport_key_age_s", "n_crashes",
                          "n_crashes_with_outage", "n_erasures",
                          "erasures_with_outage", "never_mode",
                          "healthy_residual_s", "classic_pq_unprotected_s",
                          "psk_writes", "wg_keypair_replacements"):
                    r[k] = float(r[k])
    else:
        # checks over b rows read back from file when only b/sens was run
        if args.only == "b" and (out / "scenario_b_runs.csv").exists():
            with (out / "scenario_b_runs.csv").open("r", encoding="utf-8",
                                                    newline="") as fb:
                b_rows = list(csv.DictReader(fb))
            for r in b_rows:
                for k in ("frozen_s", "one_stopped_s", "dataplane_down_s",
                          "kappa_gt180_s", "mismatch_forwarding_s",
                          "mismatch_stuck_forwarding_s",
                          "transport_key_age_gt_180_s",
                          "max_transport_key_age_s", "n_crashes",
                          "n_crashes_with_outage", "n_erasures",
                          "erasures_with_outage", "never_mode",
                          "healthy_residual_s", "classic_pq_unprotected_s",
                          "psk_writes", "wg_keypair_replacements"):
                    r[k] = float(r[k])

    elapsed = time.time() - t0
    meta = build_meta(SEED, runs_a, runs_b, args.smoke, elapsed,
                      burst_runs=burst_runs)
    if args.only in ("a", "all"):
        summary["scenario_a"] = {"cells": a_cells}
    if args.only in ("b", "all"):
        summary["scenario_b"] = {"configs": b_configs}
    if args.only in ("a", "all"):
        summary["sensitivity_latency"] = {"cells": lat_cells}
    summary["checks"] = run_checks(a_cells, b_configs, b_rows, sens_rows,
                                   lat_cells, args.smoke)
    summary["meta"] = meta

    (out / "sim_v4_summary.json").write_text(
        json.dumps(summary, indent=1, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")

    print("checks:")
    for k in sorted(summary["checks"]):
        print("  %-44s %s" % (k, summary["checks"][k]))
    print("done in %.1f s -> %s" % (elapsed, out))


if __name__ == "__main__":
    main()
