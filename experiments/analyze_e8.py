#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parse the committed E8 raw outputs into experiments/results/e8/summary.json.

Inputs (under --root):
  restart_blocked/   E8(a): both daemons restarted, relay blocks RP >=480 s,
                     then released; observe convergence
  single_restart/    E8(b): both stopped, only A restarted (sessionless),
                     B dead; observe >=480 s

Output: summary.json with the numbers used by paper/tables/make_numbers.py.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib


def read_csv(p):
    with open(p, newline="", encoding="utf-8", errors="replace") as f:
        return list(csv.DictReader(f))


def load_rows(p):
    if not os.path.exists(p):
        return []
    rows = read_csv(p)
    for r in rows:
        try:
            r["t"] = float(r["t"])
        except Exception:
            pass
    return rows


def summarize_a(d):
    meta_p = os.path.join(d, "meta.json")
    if not os.path.exists(meta_p):
        return {"present": False}
    meta = json.load(open(meta_p))
    mon = load_rows(os.path.join(d, "monitor.csv"))
    ping = load_rows(os.path.join(d, "ping.csv"))
    pk = load_rows(os.path.join(d, "packets.csv"))
    base = meta.get("fp_base")
    t_rel = meta.get("t_release")
    t_base = meta.get("t_base")
    t_block_end = meta.get("t_block_end")
    blocked = [r for r in mon if r.get("phase") == "blocked"]
    released = [r for r in mon if r.get("phase") == "released"]
    ping_blocked = [r for r in ping if r.get("phase") == "blocked"]
    ping_released = [r for r in ping if r.get("phase") == "released"]
    out = {
        "present": True,
        "error": meta.get("error"),
        "baseline_fp": base,
        "t_base": t_base,
        "t_kill": meta.get("t_kill"),
        "t_restart": meta.get("t_restart"),
        "t_block_end": t_block_end,
        "t_release": t_rel,
        "t_end": meta.get("t_end"),
        "block_seconds": (t_block_end - meta["t_restart"])
        if t_block_end and meta.get("t_restart") else None,
        "post_seconds": (meta["t_end"] - t_rel)
        if meta.get("t_end") and t_rel else None,
        "old_psk_age_at_block_end_s": (t_block_end - t_base)
        if t_block_end and t_base else None,
        "block_monitor_rows": len(blocked),
        "daemons_alive_throughout_block": bool(blocked) and all(
            r.get("alive_a") == "1" and r.get("alive_b") == "1" for r in blocked),
        "fp_unchanged_during_block": bool(blocked) and all(
            r.get("fp_a") == base and r.get("fp_b") == base for r in blocked),
        "fp_equal_during_block": bool(blocked) and all(
            r.get("fp_a") == r.get("fp_b") for r in blocked),
        "ping_polls_blocked": len(ping_blocked),
        "ping_ok_during_block": bool(ping_blocked) and all(
            r.get("a2b") == "1" and r.get("b2a") == "1" for r in ping_blocked),
        "log_bytes_block": meta.get("log_bytes_block"),
        "alive_end": meta.get("alive_end"),
        "final_fp": meta.get("final_fp"),
        "final_equal": bool(meta.get("final_fp")) and meta["final_fp"][0] == meta["final_fp"][1],
        "final_changed": bool(meta.get("final_fp")) and meta["final_fp"][0] != base,
        "log_bytes_end": meta.get("log_bytes_end_final"),
        "ping_polls_released": len(ping_released),
        "ping_ok_released": bool(ping_released) and all(
            r.get("a2b") == "1" and r.get("b2a") == "1" for r in ping_released),
    }
    # released timeline
    first_change = None
    first_shared_new = None
    mismatch_s = 0.0
    mismatch_seen = False
    prev_t = None
    prev_mis = False
    episode_start = None
    episodes = []
    fps_seen = []
    shared_vals = []
    for r in released:
        fa, fb = r.get("fp_a"), r.get("fp_b")
        t = r["t"]
        if first_change is None and (fa != base or fb != base) and fa not in ("", "none"):
            first_change = t
        if (first_shared_new is None and fa == fb and fa not in (base, "", "none")):
            first_shared_new = t
        if (fa == fb and fa not in ("", "none") and fa != base
                and fa not in shared_vals):
            shared_vals.append(fa)
        mis = bool(fa and fb and fa not in ("none", "") and fb not in ("none", "")
                   and fa != fb)
        if mis:
            mismatch_seen = True
            if episode_start is None:
                episode_start = t
        elif episode_start is not None:
            episodes.append(t - episode_start)
            episode_start = None
        if prev_t is not None and prev_mis:
            mismatch_s += max(0.0, t - prev_t)
        prev_t, prev_mis = t, mis
        for v in (fa, fb):
            if v and v != "none" and v not in fps_seen:
                fps_seen.append(v)
    if episode_start is not None and released:
        episodes.append(released[-1]["t"] - episode_start)
    out.update({
        "time_to_first_change_s": (first_change - t_rel)
        if first_change and t_rel else None,
        "time_to_first_shared_new_s": (first_shared_new - t_rel)
        if first_shared_new and t_rel else None,
        "mismatch_seen_after_release": mismatch_seen,
        "mismatch_seconds_after_release": round(mismatch_s, 3),
        "mismatch_episodes": len(episodes),
        "longest_mismatch_episode_s": round(max(episodes), 3) if episodes else 0.0,
        "distinct_fps_after_release": len(fps_seen),
        "new_shared_osk_values": len(shared_vals),
        "converged_after_release": out["final_equal"] and out["final_changed"],
    })
    post_pk = [r for r in pk if t_rel is not None and float(r["t"]) >= t_rel]
    def cnt(direction, mtype):
        return sum(1 for r in post_pk if r.get("dir") == direction
                   and r.get("msg_type") == mtype)
    out.update({
        "post_release_packets": len(post_pk),
        "post_inithello_a2b": cnt("AtoB", "InitHello"),
        "post_inithello_b2a": cnt("BtoA", "InitHello"),
        "post_resphello_a2b": cnt("AtoB", "RespHello"),
        "post_resphello_b2a": cnt("BtoA", "RespHello"),
        "post_initconf_a2b": cnt("AtoB", "InitConf"),
        "post_initconf_b2a": cnt("BtoA", "InitConf"),
        "post_emptydata_a2b": cnt("AtoB", "EmptyData"),
        "post_emptydata_b2a": cnt("BtoA", "EmptyData"),
    })
    # simultaneous InitHello check: both directions within 2 s of each other
    ih_a = [float(r["t"]) for r in post_pk if r.get("dir") == "AtoB"
            and r.get("msg_type") == "InitHello"]
    ih_b = [float(r["t"]) for r in post_pk if r.get("dir") == "BtoA"
            and r.get("msg_type") == "InitHello"]
    sim = any(abs(a - b) <= 2.0 for a in ih_a for b in ih_b)
    out["both_directions_inithello_within_2s"] = sim
    # block packet count
    out["blocked_packets"] = sum(1 for r in pk if r.get("channel") == "block"
                                 or r.get("action") == "drop")
    return out


def summarize_b(d):
    meta_p = os.path.join(d, "meta.json")
    if not os.path.exists(meta_p):
        return {"present": False}
    meta = json.load(open(meta_p))
    mon = load_rows(os.path.join(d, "monitor.csv"))
    ping = load_rows(os.path.join(d, "ping.csv"))
    pk = load_rows(os.path.join(d, "packets.csv"))
    base = meta.get("fp_base")
    t_restart = meta.get("t_restart")
    t_base = meta.get("t_base")
    t_end = meta.get("t_end")
    rows = [r for r in mon if r.get("phase") == "sessionless"]
    pings = [r for r in ping if r.get("phase") == "sessionless"]
    out = {
        "present": True,
        "error": meta.get("error"),
        "baseline_fp": base,
        "t_base": t_base,
        "t_restart": t_restart,
        "t_end": t_end,
        "observe_seconds": (t_end - t_restart) if t_end and t_restart else None,
        "old_psk_age_at_end_s": (t_end - t_base) if t_end and t_base else None,
        "monitor_rows": len(rows),
        "a_alive_throughout": bool(rows) and all(r.get("alive_a") == "1" for r in rows),
        "b_dead_throughout": bool(rows) and all(r.get("alive_b") == "0" for r in rows),
        "fp_a_unchanged": bool(rows) and all(r.get("fp_a") == base for r in rows),
        "fp_b_unchanged": bool(rows) and all(r.get("fp_b") == base for r in rows),
        "fp_equal_throughout": bool(rows) and all(
            r.get("fp_a") == r.get("fp_b") for r in rows),
        "ping_polls": len(pings),
        "ping_ok_throughout": bool(pings) and all(
            r.get("a2b") == "1" and r.get("b2a") == "1" for r in pings),
        "alive_end": meta.get("alive_end"),
        "final_fp": meta.get("final_fp"),
        "log_bytes_end": meta.get("log_bytes_end_final"),
        "log_bytes_a_end": (meta.get("log_bytes_end") or [None])[0],
    }
    post_pk = [r for r in pk if t_restart is not None and float(r["t"]) >= t_restart]
    out["post_restart_packets"] = len(post_pk)
    out["post_inithello_a2b"] = sum(1 for r in post_pk if r.get("dir") == "AtoB"
                                    and r.get("msg_type") == "InitHello")
    out["post_b2a_packets"] = sum(1 for r in post_pk if r.get("dir") == "BtoA")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(pathlib.Path(__file__).resolve().parent /
                                          "results" / "e8"))
    a = ap.parse_args()
    root = a.root
    summary = {"_schema": "e8-v1",
               "_notes": {
                   "a": "both daemons SIGKILLed and restarted together; relay drops all RP datagrams for block-seconds (default 480 s), then forwards again; daemons at default Quiet verbosity, no outfile",
                   "b": "both daemons stopped, only A restarted (fresh process, no session), B stays dead; observe >=480 s",
               },
               "a": summarize_a(os.path.join(root, "restart_blocked")),
               "b": summarize_b(os.path.join(root, "single_restart"))}
    out = os.path.join(root, "summary.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    print("wrote", out)
    print(json.dumps(summary, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
