#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parse the committed E7 raw outputs into experiments/results/e7/summary.json.

Inputs (under --root):
  clean/                 one clean run (two handshakes, delay 0.5 s)
  targeted/<MsgType>/    one drop-first-MsgType run each
  long/inst*/            long high-loss burst runs

Output:
  summary.json           all numbers used by paper/tables/make_numbers.py

No value is typed by hand: all numbers are derived from packets.csv,
events.csv, psk.csv, meta.json and relay.log.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import pathlib
import re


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


def summarize_clean(d):
    pk = packets(d)
    if not pk:
        return {"present": False}
    gs = group_handshakes(pk)
    hands = []
    for g in gs:
        cnt = {}
        for r in g:
            cnt[r["msg_type"]] = cnt.get(r["msg_type"], 0) + 1
        # first InitConf arrival at relay marks responder completion path
        initconfs = [r["t"] for r in g if r["msg_type"] == "InitConf"]
        hands.append({
            "t_first": g[0]["t"],
            "t_last": g[-1]["t"],
            "t_first_initconf": initconfs[0] if initconfs else None,
            "total": len(g),
            "counts": cnt,
            "durations": {
                "span_s": g[-1]["t"] - g[0]["t"],
            },
        })
    out = {"present": True, "handshakes": hands}
    if len(hands) >= 2:
        out["cycle_packets"] = hands[1]["total"]
        out["cycle_counts"] = hands[1]["counts"]
        out["cycle_initial_packets"] = hands[0]["total"]
        out["cycle_interval_s"] = (hands[1]["t_first_initconf"] -
                                   hands[0]["t_first_initconf"]
                                   if hands[0]["t_first_initconf"] is not None and
                                   hands[1]["t_first_initconf"] is not None
                                   else None)
        out["cycle_start_gap_s"] = hands[1]["t_first"] - hands[0]["t_first"]
    return out


def summarize_targeted(d):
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
    # next packet in the dropped message's direction and type
    same = [r for r in pk if r["t"] > td + 1e-6 and r["dir"] == dr["dir"]
            and r["msg_type"] == mtype and r["action"] == "forward"]
    # next AtoB InitHello / InitConf after the drop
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
    # daemon events: one exchange per side on a recovered handshake
    ex_a = exchanges(evs, "a")
    ex_b = exchanges(evs, "b")
    out["exchanges_a"] = len(ex_a)
    out["exchanges_b"] = len(ex_b)
    if ex_b:
        out["drop_to_b_completion_event_s"] = ex_b[0] - td
        out["first_b_completion_event"] = ex_b[0]
    # final PSK agreement from psk.csv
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


def summarize_long(d):
    meta_p = os.path.join(d, "meta.json")
    if not os.path.exists(meta_p):
        return {"present": False}
    meta = json.load(open(meta_p))
    if "t_loss_start_requested" not in meta:
        return {"present": False}
    evs = events(d)
    t0 = float(meta["t_loss_start_requested"])
    # baseline completion = last B exchange at/before t0 (there is one at baseline)
    b_all = exchanges(evs, "b")
    a_all = exchanges(evs, "a")
    before_b = [t for t in b_all if t <= t0 + 0.05]
    start0 = max(before_b) if before_b else t0
    comp = [t for t in b_all if t > t0 + 0.05]
    a_post = [t for t in a_all if t > t0 + 0.05]
    er_a = [t for t in exchanges(evs, "a", "erase") if t > t0 + 0.05]
    er_b = [t for t in exchanges(evs, "b", "erase") if t > t0 + 0.05]
    er = sorted(er_a + er_b)
    bounds = [start0] + comp
    cycles = []
    for k in range(len(bounds) - 1):
        s, e = bounds[k], bounds[k + 1]
        cycles.append((s, e))
    end = meta.get("t_end", max([t0] + comp + er))
    cycles.append((bounds[-1], end))  # open final cycle
    erased = 0
    erased_by = {"a": 0, "b": 0}
    for s, e in cycles:
        hit = [t for t in er if s < t < e]
        if hit:
            erased += 1
            for t in hit:
                if t in er_a:
                    erased_by["a"] += 1
                if t in er_b:
                    erased_by["b"] += 1
    durations = [e - s for s, e in cycles]
    return {
        "present": True,
        "instance": meta.get("instance"),
        "seed": meta.get("seed"),
        "loss": meta.get("loss"),
        "beta": meta.get("beta"),
        "delay": meta.get("delay"),
        "run_seconds": round(end - t0, 1),
        "cycles": len(cycles),
        "erased_cycles": erased,
        "erasure_events": len(er),
        "erasure_events_a": len(er_a),
        "erasure_events_b": len(er_b),
        "completions": len(comp),
        "a_exchanges_after_loss": len(a_post),
        "b_exchanges_after_loss": len(comp),
        "cycle_duration_mean_s": round(sum(durations) / len(durations), 1),
        "cycle_duration_median_s": round(sorted(durations)[len(durations) // 2], 1),
        "t_loss_start": t0,
        "t_end": end,
        "erasure_times_rel_s": [round(t - t0, 1) for t in er],
        "completion_times_rel_s": [round(t - t0, 1) for t in comp],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(pathlib.Path(__file__).resolve().parent /
                                          "results" / "e7"))
    a = ap.parse_args()
    root = a.root
    summary = {"_schema": "e7-v1",
               "_notes": {
                   "clean": "two consecutive clean handshakes behind the logging relay, one-way delay 0.5 s; counts from packets.csv grouped by idle gap >30 s",
                   "targeted": "first occurrence of the named message type dropped; daemon events stamped by the monitor poll (<=poll interval)",
                   "long": "burst channel mean down beta, mean up beta*(1-p)/p, stationary initial phase; cycles are intervals between B completions (responder accepts InitConf), with one final open cycle; erased cycle = cycle containing at least one daemon 'Erasing outdated key' event",
               }}
    clean = os.path.join(root, "clean")
    summary["clean"] = summarize_clean(clean) if os.path.isdir(clean) else {"present": False}
    summary["targeted"] = {}
    tdir = os.path.join(root, "targeted")
    if os.path.isdir(tdir):
        for name in sorted(os.listdir(tdir)):
            p = os.path.join(tdir, name)
            if os.path.isdir(p):
                summary["targeted"][name] = summarize_targeted(p)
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
        lo, hi = wilson(te, tc)
        summary["long"].update({
            "n_instances": len(long_list),
            "cycles": tc,
            "erased_cycles": te,
            "erasure_events": terv,
            "rate": (te / tc) if tc else None,
            "rate_pct": 100.0 * te / tc if tc else None,
            "rate_wilson95": [100.0 * lo, 100.0 * hi],
            "total_run_seconds": sum(s["run_seconds"] for s in long_list),
        })
    out = os.path.join(root, "summary.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    print("wrote", out)
    print(json.dumps(summary.get("long", {}), indent=1))


if __name__ == "__main__":
    main()
