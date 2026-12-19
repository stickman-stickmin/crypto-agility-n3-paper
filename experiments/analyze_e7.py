#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parse the committed E7 raw outputs into experiments/results/e7/summary.json.

Inputs (under --root):
  clean/rep*/              clean runs (two handshakes, delay 0.5 s)
  targeted/<Msg>/rep*/     drop-first-MsgType runs (repeats)
  long/inst*/              long high-loss burst runs, run serially

The legacy single-directory layout (clean/, targeted/<Msg>/, long/inst*) is
also accepted so older trees remain parseable.

Output: summary.json -- every E7 number used by paper/tables/make_numbers.py
is derived here from packets.csv, events.csv, psk.csv, meta.json, load.csv
and relay.log; nothing is typed by hand.  Long-run intervals use the
instance (run) as the cluster, matching the rest of the paper.
"""
from __future__ import annotations

import argparse
import csv
import itertools
import json
import math
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE.parent / "data"
if str(DATA) not in sys.path:
    sys.path.insert(0, str(DATA))
import stats as ST  # noqa: E402


def read_csv(p):
    with open(p, newline="", encoding="utf-8", errors="replace") as f:
        return list(csv.DictReader(f))


def events(d):
    p = os.path.join(d, "events.csv")
    return read_csv(p) if os.path.exists(p) else []


def packets(d):
    p = os.path.join(d, "packets.csv")
    rows = read_csv(p) if os.path.exists(p) else []
    for r in rows:
        r["t"] = float(r["t"])
    return rows


def exchanges(evs, side=None, kind="exchange"):
    out = [float(r["t"]) for r in evs
           if r.get("kind") == kind and (side is None or r.get("side") == side)]
    return sorted(out)


def wilson(k, n, z=1.959963984540054):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1.0 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, c - h), min(1.0, c + h))


def group_handshakes(pkts, gap=30.0):
    """Split packet rows into handshakes when the inter-packet gap exceeds gap."""
    groups = []
    cur = []
    last = None
    for r in pkts:
        if last is not None and r["t"] - last > gap:
            groups.append(cur)
            cur = []
        cur.append(r)
        last = r["t"]
    if cur:
        groups.append(cur)
    return groups


def summarize_clean_run(d):
    pk = packets(d)
    if not pk:
        return {"present": False}
    evs = events(d)
    gs = group_handshakes(pk)
    hands = []
    for g in gs:
        cnt = {}
        for r in g:
            cnt[r["msg_type"]] = cnt.get(r["msg_type"], 0) + 1
        initconfs = [r["t"] for r in g if r["msg_type"] == "InitConf"]
        hands.append({
            "t_first": g[0]["t"],
            "t_last": g[-1]["t"],
            "t_first_initconf": initconfs[0] if initconfs else None,
            "total": len(g),
            "counts": cnt,
            "durations": {"span_s": g[-1]["t"] - g[0]["t"]},
        })
    b_ex = exchanges(evs, "b")
    out = {"present": True, "handshakes": hands}
    # Completion interval: time between the two responder (B) Exchanged
    # events, the same completion boundary used for the long-run cycles.
    out["completion_interval_b_s"] = (b_ex[1] - b_ex[0]
                                       if len(b_ex) >= 2 else None)
    if len(hands) >= 2:
        out["cycle_packets"] = hands[1]["total"]
        out["cycle_counts"] = hands[1]["counts"]
        out["cycle_initial_packets"] = hands[0]["total"]
        # Kept for backward compatibility: first InitConf send separation.
        out["initconf_interval_s"] = (hands[1]["t_first_initconf"] -
                                      hands[0]["t_first_initconf"]
                                      if hands[0]["t_first_initconf"] is not None and
                                      hands[1]["t_first_initconf"] is not None
                                      else None)
        out["cycle_interval_s"] = out["completion_interval_b_s"]
        out["cycle_start_gap_s"] = hands[1]["t_first"] - hands[0]["t_first"]
        out["second_handshake_initiator"] = (
            "B" if gs[1] and gs[1][0]["dir"] == "BtoA" else "A")
    return out


def summarize_clean(d):
    """Aggregate clean/rep*/ (or a single clean/ directory)."""
    if not os.path.isdir(d):
        return {"present": False}
    reps = sorted(x for x in os.listdir(d)
                  if os.path.isdir(os.path.join(d, x)) and x.startswith("rep"))
    dirs = [os.path.join(d, x) for x in reps] if reps else [d]
    runs = []
    for rd in dirs:
        r = summarize_clean_run(rd)
        r["rep"] = os.path.basename(rd)
        runs.append(r)
    ok = [r for r in runs if r.get("present")]
    out = {"present": bool(ok), "runs": runs, "n_runs": len(ok)}
    if ok:
        ivs = [r["cycle_interval_s"] for r in ok
               if r.get("cycle_interval_s") is not None]
        if ivs:
            out["cycle_intervals_s"] = ivs
            out["cycle_interval_mean_s"] = sum(ivs) / len(ivs)
            out["cycle_interval_min_s"] = min(ivs)
            out["cycle_interval_max_s"] = max(ivs)
            out["cycle_interval_s"] = out["cycle_interval_mean_s"]
        icv = [r["initconf_interval_s"] for r in ok
               if r.get("initconf_interval_s") is not None]
        if icv:
            out["initconf_intervals_s"] = icv
            out["initconf_interval_mean_s"] = sum(icv) / len(icv)
            out["initconf_interval_min_s"] = min(icv)
            out["initconf_interval_max_s"] = max(icv)
        hands = [r.get("handshakes", []) for r in ok]
        first_pk = [h[0]["total"] for h in hands if len(h) >= 1]
        second_pk = [h[1]["total"] for h in hands if len(h) >= 2]
        first_cnt = [h[0]["counts"] for h in hands if len(h) >= 1]
        second_cnt = [h[1]["counts"] for h in hands if len(h) >= 2]
        out["first_packets"] = first_pk
        out["second_packets"] = second_pk
        out["first_packets_min"] = min(first_pk) if first_pk else None
        out["first_packets_max"] = max(first_pk) if first_pk else None
        out["second_packets_min"] = min(second_pk) if second_pk else None
        out["second_packets_max"] = max(second_pk) if second_pk else None
        out["first_counts"] = first_cnt[0] if first_cnt else None
        out["second_counts"] = second_cnt[0] if second_cnt else None
        out["second_counts_all"] = second_cnt
        out["cycle_packets"] = ok[0].get("cycle_packets")
        out["cycle_counts"] = ok[0].get("cycle_counts")
        out["all_same_packet_count"] = all(
            r.get("cycle_packets") == ok[0].get("cycle_packets") for r in ok)
        out["second_handshake_initiators"] = [
            r.get("second_handshake_initiator") for r in ok]
        out["all_second_by_b"] = all(
            r.get("second_handshake_initiator") == "B" for r in ok)
        out["n_second_longer"] = sum(
            1 for f, s2 in zip(first_pk, second_pk) if s2 > f)
    return out


def summarize_targeted_run(d):
    pk = packets(d)
    evs = events(d)
    if not pk:
        return {"present": False}
    drops = [r for r in pk if r["action"] == "drop"]
    out = {"present": True, "packets_total": len(pk)}
    if not drops:
        out["error"] = "no drop action recorded"
        return out
    dr = drops[0]
    td = dr["t"]
    out["drop"] = {"t": td, "dir": dr["dir"], "msg_type": dr["msg_type"],
                   "size": int(dr["size"]), "drops": len(drops)}
    mtype = dr["msg_type"]
    same = [r for r in pk if r["t"] > td + 1e-6 and r["dir"] == dr["dir"]
            and r["msg_type"] == mtype and r["action"] == "forward"]
    next_hello = [r for r in pk if r["t"] > td + 1e-6 and
                  r["dir"] == "AtoB" and r["msg_type"] == "InitHello"]
    next_conf = [r for r in pk if r["t"] > td + 1e-6 and
                 r["dir"] == "AtoB" and r["msg_type"] == "InitConf"]
    next_resp = [r for r in pk if r["t"] > td + 1e-6 and
                 r["dir"] == "BtoA" and r["msg_type"] == "RespHello"]
    next_empty = [r for r in pk if r["t"] > td + 1e-6 and
                  r["dir"] == "BtoA" and r["msg_type"] == "EmptyData"]
    if same:
        out["next_same_type_gap_s"] = same[0]["t"] - td
    if next_hello:
        out["next_inithello_gap_s"] = next_hello[0]["t"] - td
    if next_conf:
        out["next_initconf_gap_s"] = next_conf[0]["t"] - td
    if next_resp:
        out["next_resphello_gap_s"] = next_resp[0]["t"] - td
    if next_empty:
        out["next_emptydata_gap_s"] = next_empty[0]["t"] - td
    ex_a = exchanges(evs, "a")
    ex_b = exchanges(evs, "b")
    out["exchanges_a"] = len(ex_a)
    out["exchanges_b"] = len(ex_b)
    if ex_b:
        out["drop_to_b_completion_event_s"] = ex_b[0] - td
        out["first_b_completion_event"] = ex_b[0]
    p = os.path.join(d, "psk.csv")
    if os.path.exists(p):
        rows = read_csv(p)
        if rows:
            last = rows[-1]
            out["final_fp_a"] = last["fp_a"]
            out["final_fp_b"] = last["fp_b"]
            out["final_psk_equal"] = (last["fp_a"] == last["fp_b"] and
                                      last["fp_a"] != "none")
    out["packet_counts"] = {}
    for r in pk:
        k = r["dir"] + ":" + r["msg_type"]
        out["packet_counts"][k] = out["packet_counts"].get(k, 0) + 1
    return out


def summarize_targeted(d):
    """Aggregate targeted/<Msg>/rep*/ (or a single targeted/<Msg>/ dir)."""
    out = {}
    if not os.path.isdir(d):
        return out
    for name in sorted(os.listdir(d)):
        p = os.path.join(d, name)
        if not os.path.isdir(p):
            continue
        reps = sorted(x for x in os.listdir(p)
                      if os.path.isdir(os.path.join(p, x)) and x.startswith("rep"))
        dirs = [os.path.join(p, x) for x in reps] if reps else [p]
        runs = []
        for rd in dirs:
            r = summarize_targeted_run(rd)
            r["rep"] = os.path.basename(rd)
            runs.append(r)
        ok = [r for r in runs if r.get("present")]
        agg = {"n_runs": len(ok), "runs": runs}
        if ok:
            agg["all_recovered"] = all(
                r.get("exchanges_a") == 1 and r.get("exchanges_b") == 1
                and r.get("final_psk_equal") is True for r in ok)
            agg["n_recovered"] = sum(
                1 for r in ok if r.get("exchanges_a") == 1
                and r.get("exchanges_b") == 1 and r.get("final_psk_equal") is True)
            agg["all_single_drop"] = all(
                r.get("drop", {}).get("drops") == 1 for r in ok)
            agg["packets_total_range"] = [min(r["packets_total"] for r in ok),
                                          max(r["packets_total"] for r in ok)]
            gaps = {}
            for key in ("next_inithello_gap_s", "next_initconf_gap_s",
                        "next_resphello_gap_s", "next_emptydata_gap_s",
                        "next_same_type_gap_s"):
                vals = [r[key] for r in ok if key in r]
                if vals:
                    gaps[key] = {"min": min(vals), "max": max(vals),
                                 "mean": sum(vals) / len(vals),
                                 "values": vals}
            agg["gaps"] = gaps
            for key, val in gaps.items():
                agg[key + "_mean"] = val["mean"]
                agg[key + "_min"] = val["min"]
                agg[key + "_max"] = val["max"]
        out[name] = agg
    return out


def read_load_csv(d):
    p = os.path.join(d, "load.csv")
    if not os.path.exists(p):
        return None
    rows = read_csv(p)
    if not rows:
        return None
    l1 = []
    steal = []
    for r in rows:
        try:
            l1.append(float(r["load1"]))
        except Exception:
            pass
        try:
            steal.append(int(r["steal_ticks"]))
        except Exception:
            pass
    out = {"samples": len(rows)}
    if l1:
        out["load1_mean"] = sum(l1) / len(l1)
        out["load1_max"] = max(l1)
    if steal:
        out["steal_start"] = steal[0]
        out["steal_end"] = steal[-1]
        out["steal_delta_ticks"] = steal[-1] - steal[0]
    return out


def _daemon_error_counts(d):
    """Count protocol error lines in the two long-run daemon logs."""
    keys = ("expected_respconf_got_resphello", "respconf_nonexistent",
            "resphello_nonexistent")
    out = {k: 0 for k in keys}
    out["other"] = 0
    for fn in ("a.daemon.log", "b.daemon.log"):
        p = os.path.join(d, fn)
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                if "error processing incoming message" not in line:
                    continue
                if "Expected RespConf, got RespHello" in line:
                    out["expected_respconf_got_resphello"] += 1
                elif "Got RespConf packet for non-existent session" in line:
                    out["respconf_nonexistent"] += 1
                elif "Got RespHello packet for non-existent session" in line:
                    out["resphello_nonexistent"] += 1
                else:
                    out["other"] += 1
    out["total"] = sum(out[k] for k in keys) + out["other"]
    return out


def summarize_long(d, merge_gap_s=10.0):
    """One long run; responder completions within merge_gap_s are one cycle.

    Two concurrent handshakes can make B log two Exchanged lines within <1 s;
    counting both as cycle boundaries manufactures zero-length pseudo-cycles.
    We keep every raw count (raw_*) and use debounced completions as the
    primary cycle boundaries.
    """
    meta_p = os.path.join(d, "meta.json")
    if not os.path.exists(meta_p):
        return {"present": False}
    meta = json.load(open(meta_p))
    if "t_loss_start_requested" not in meta:
        return {"present": False}
    evs = events(d)
    pk = packets(d)
    t0 = float(meta["t_loss_start_requested"])
    b_all = exchanges(evs, "b")
    a_all = exchanges(evs, "a")
    before_b = [t for t in b_all if t <= t0 + 0.05]
    start0 = max(before_b) if before_b else t0
    comp_raw = [t for t in b_all if t > t0 + 0.05]
    comp = []
    for t in comp_raw:
        if not comp or t - comp[-1] >= merge_gap_s:
            comp.append(t)
    short_gaps = [c2 - c1 for c1, c2 in zip(comp_raw, comp_raw[1:])
                  if c2 - c1 < merge_gap_s]
    a_post = [t for t in a_all if t > t0 + 0.05]
    er_a = [t for t in exchanges(evs, "a", "erase") if t > t0 + 0.05]
    er_b = [t for t in exchanges(evs, "b", "erase") if t > t0 + 0.05]
    er = sorted(er_a + er_b)
    end = meta.get("t_end", max([t0] + comp_raw + er))

    def cycles_from(bounds_comp):
        bounds = [start0] + bounds_comp + [end]
        return list(zip(bounds[:-1], bounds[1:]))

    cycles = cycles_from(comp)
    raw_cycles = cycles_from(comp_raw)
    raw_erased = sum(1 for s, e in raw_cycles if any(s < t < e for t in er))

    erased = 0
    erased_by = {"a": 0, "b": 0}
    erased_open_tail = 0
    for idx, (s, e) in enumerate(cycles):
        hit = [t for t in er if s < t < e]
        if hit:
            erased += 1
            if idx == len(cycles) - 1:
                erased_open_tail += 1
            for t in hit:
                if t in er_a:
                    erased_by["a"] += 1
                if t in er_b:
                    erased_by["b"] += 1
    durations = [e - s for s, e in cycles]
    post_start_pk = [r for r in pk if r["t"] > start0]
    by_type = {}
    for r in post_start_pk:
        by_type[r["msg_type"]] = by_type.get(r["msg_type"], 0) + 1
    hello_by_dir = {}
    for r in post_start_pk:
        if r["msg_type"] == "InitHello":
            hello_by_dir[r["dir"]] = hello_by_dir.get(r["dir"], 0) + 1
    # Classify each cleaned cycle by which directions attempted InitHello.
    classes = {"both": 0, "a_only": 0, "b_only": 0, "none": 0, "other": 0}
    erased_in = {k: 0 for k in classes}
    for idx, (s, e) in enumerate(cycles):
        dirs = set(r["dir"] for r in post_start_pk
                   if s < r["t"] < e and r["msg_type"] == "InitHello")
        if dirs == {"AtoB", "BtoA"}:
            k = "both"
        elif dirs == {"AtoB"}:
            k = "a_only"
        elif dirs == {"BtoA"}:
            k = "b_only"
        elif not dirs:
            k = "none"
        else:
            k = "other"
        classes[k] += 1
        if any(s < t < e for t in er):
            erased_in[k] += 1
    load = read_load_csv(d)
    out = {
        "present": True,
        "instance": meta.get("instance"),
        "seed": meta.get("seed"),
        "loss": meta.get("loss"),
        "beta": meta.get("beta"),
        "delay": meta.get("delay"),
        "run_seconds": round(end - t0, 1),
        "merge_gap_s": merge_gap_s,
        "raw_completions": len(comp_raw),
        "merged_completions": len(comp),
        "merged_duplicate_completions": len(comp_raw) - len(comp),
        "short_completion_gaps_s": [round(x, 3) for x in short_gaps],
        "raw_cycles": len(raw_cycles),
        "raw_closed_cycles": len(comp_raw),
        "raw_erased_cycles": raw_erased,
        "raw_rate_pct": 100.0 * raw_erased / len(raw_cycles) if raw_cycles else None,
        "cycles": len(cycles),
        "closed_cycles": len(comp),
        "open_tail_cycles": 1,
        "erased_cycles": erased,
        "erased_open_tail_cycles": erased_open_tail,
        "erasure_events": len(er),
        "erasure_events_a": len(er_a),
        "erasure_events_b": len(er_b),
        "completions": len(comp),
        "a_exchanges_after_loss": len(a_post),
        "b_exchanges_after_loss": len(comp),
        "cycle_duration_mean_s": round(sum(durations) / len(durations), 1),
        "cycle_duration_median_s": round(sorted(durations)[len(durations) // 2], 1),
        "attempts_after_start": len(post_start_pk),
        "attempts_by_type": by_type,
        "inithello_by_dir": hello_by_dir,
        "cycles_by_inithello_dirs": classes,
        "erased_cycles_by_inithello_dirs": erased_in,
        "attempts_per_cycle": round(len(post_start_pk) / len(cycles), 3)
        if cycles else None,
        "attempts_by_type_per_cycle": {
            k: round(v / len(cycles), 3) for k, v in sorted(by_type.items())
        } if cycles else None,
        "daemon_errors": _daemon_error_counts(d),
        "t_loss_start": t0,
        "t_end": end,
        "erasure_times_rel_s": [round(t - t0, 1) for t in er],
        "completion_times_rel_s": [round(t - t0, 1) for t in comp],
        "load": load,
        "config": meta.get("config"),
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(HERE / "results" / "e7"))
    a = ap.parse_args()
    root = a.root
    summary = {"_schema": "e7-v2",
               "_notes": {
                   "clean": "clean/rep*/: two consecutive clean handshakes behind the logging relay, one-way delay 0.5 s, two-sided staggered startup; counts from packets.csv grouped by idle gap >30 s",
                   "targeted": "targeted/<Msg>/rep*/: first occurrence of the named message type dropped; repeats kept as separate runs; daemon events stamped by the monitor poll (<=poll interval)",
                   "long": "long/inst*/: burst channel mean down beta, mean up beta*(1-p)/p, stationary initial phase; cycles are intervals between B completions (responder accepts InitConf) after merging B completions less than 10 s apart (concurrent duplicate completions), with one final open cycle; raw_* fields retain the undebounced boundaries; erased cycle = cycle containing at least one daemon 'Erasing outdated key' event; instances run serially; interval = cluster bootstrap over the four instances (2,000 resamples; discrete, indicative only)",
               }}
    summary["clean"] = summarize_clean(os.path.join(root, "clean"))
    summary["targeted"] = summarize_targeted(os.path.join(root, "targeted"))
    long_list = []
    ldir = os.path.join(root, "long")
    if os.path.isdir(ldir):
        for name in sorted(os.listdir(ldir)):
            p = os.path.join(ldir, name)
            if os.path.isdir(p):
                s = summarize_long(p)
                if s.get("present"):
                    long_list.append(s)
    summary["long"] = {"instances": long_list}
    if long_list:
        tc = sum(s["cycles"] for s in long_list)
        te = sum(s["erased_cycles"] for s in long_list)
        terv = sum(s["erasure_events"] for s in long_list)
        events = [s["erased_cycles"] for s in long_list]
        sizes = [s["cycles"] for s in long_list]
        nboot = 2000
        lo, hi = wilson(te, tc)  # naive contrast only
        boot = ST.cluster_bootstrap_ratio(events, sizes, nboot=nboot,
                                          seed=20261213)
        n_inst = len(long_list)
        distinct_boot = sorted({
            sum(events[i] for i in comb) / sum(sizes[i] for i in comb)
            for comb in itertools.product(range(n_inst), repeat=n_inst)
            if sum(sizes[i] for i in comb) > 0})
        per_inst = [{"instance": s["instance"], "cycles": s["cycles"],
                     "erased_cycles": s["erased_cycles"],
                     "rate_pct": 100.0 * s["erased_cycles"] / s["cycles"]}
                    for s in long_list]
        loads = [s["load"] for s in long_list if s.get("load")]
        load_summary = {}
        if loads:
            load_summary = {
                "load1_mean_max": max(x.get("load1_mean", 0.0) for x in loads),
                "load1_max": max(x.get("load1_max", 0.0) for x in loads),
                "steal_delta_ticks_total": sum(
                    x.get("steal_delta_ticks", 0) for x in loads),
            }
        class_totals = {}
        for key in ("both", "a_only", "b_only", "none", "other"):
            class_totals[key] = sum(
                s["cycles_by_inithello_dirs"].get(key, 0) for s in long_list)
        erased_in = {}
        for key in ("both", "a_only", "b_only", "none", "other"):
            erased_in[key] = sum(
                s["erased_cycles_by_inithello_dirs"].get(key, 0)
                for s in long_list)
        err_totals = {}
        for key in ("total", "expected_respconf_got_resphello",
                    "respconf_nonexistent", "resphello_nonexistent", "other"):
            err_totals[key] = sum(
                s["daemon_errors"].get(key, 0) for s in long_list)
        total_attempts = sum(s["attempts_after_start"] for s in long_list)
        total_by_type = {
            msg: sum(s["attempts_by_type"].get(msg, 0) for s in long_list)
            for msg in ("InitHello", "RespHello", "InitConf", "EmptyData")}
        short_gaps = [g for s in long_list
                      for g in s.get("short_completion_gaps_s", [])]
        summary["long"].update({
            "n_instances": n_inst,
            "merge_gap_s": long_list[0].get("merge_gap_s"),
            "raw_cycles": sum(s["raw_cycles"] for s in long_list),
            "raw_closed_cycles": sum(s["raw_closed_cycles"] for s in long_list),
            "raw_erased_cycles": sum(s["raw_erased_cycles"] for s in long_list),
            "raw_rate_pct": (100.0 * sum(s["raw_erased_cycles"] for s in long_list)
                             / sum(s["raw_cycles"] for s in long_list)),
            "merged_duplicate_completions": sum(
                s["merged_duplicate_completions"] for s in long_list),
            "short_completion_gaps_s": sorted(short_gaps),
            "pseudo_cycle_max_s": max(short_gaps) if short_gaps else 0.0,
            "cycles": tc,
            "closed_cycles": sum(s["closed_cycles"] for s in long_list),
            "open_tail_cycles": len(long_list),
            "erased_open_tail_cycles": sum(
                s["erased_open_tail_cycles"] for s in long_list),
            "erased_cycles": te,
            "erasure_events": terv,
            "rate": (te / tc) if tc else None,
            "rate_pct": 100.0 * te / tc if tc else None,
            "rate_cluster_ci95_pct": [100.0 * boot["lo"], 100.0 * boot["hi"]],
            "rate_cluster_estimate_pct": 100.0 * boot["estimate"],
            "rate_cluster_nboot": nboot,
            "rate_cluster_distinct_values": len(distinct_boot),
            "rate_wilson95_naive_pct": [100.0 * lo, 100.0 * hi],
            "per_instance": per_inst,
            "per_instance_rate_min_pct": min(x["rate_pct"] for x in per_inst),
            "per_instance_rate_max_pct": max(x["rate_pct"] for x in per_inst),
            "cycles_by_inithello_dirs": class_totals,
            "erased_cycles_by_inithello_dirs": erased_in,
            "daemon_errors": err_totals,
            "attempts_per_cycle_mean": sum(
                s["attempts_per_cycle"] for s in long_list) / len(long_list),
            "attempts_per_cycle_pooled": (total_attempts / tc) if tc else None,
            "attempts_by_type_per_cycle_mean": {
                msg: sum(s["attempts_by_type_per_cycle"].get(msg, 0)
                         for s in long_list) / len(long_list)
                for msg in ("InitHello", "RespHello", "InitConf", "EmptyData")},
            "attempts_by_type_per_cycle_pooled": {
                msg: (v / tc) if tc else None
                for msg, v in total_by_type.items()},
            "attempts_total": total_attempts,
            "attempts_total_by_type": total_by_type,
            "total_run_seconds": sum(s["run_seconds"] for s in long_list),
            "run_seconds_each": [s["run_seconds"] for s in long_list],
            "load_summary": load_summary,
        })
    out = os.path.join(root, "summary.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    print("wrote", out)
    print(json.dumps({k: v for k, v in summary.get("long", {}).items()
                      if k != "instances"}, indent=1))


if __name__ == "__main__":
    main()
