#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parse the E9 reference-monitor demonstration outputs into a summary JSON.

Reads experiments/results/e9/{both_stop,sessionless,writefail}/{meta.json,
refmon/refmon_alerts.csv, refmon/refmon_meta.json, ping.csv, packets.csv}
and writes experiments/results/e9/summary.json.  No value is hand-typed.
"""
from __future__ import annotations

import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "results", "e9")


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def parse_scenario(d, name):
    out = {"present": False}
    mp = os.path.join(d, "meta.json")
    if not os.path.exists(mp):
        return out
    meta = json.load(open(mp))
    out["present"] = "error" not in meta
    if "error" in meta:
        out["error"] = meta["error"]
    out["observe_seconds"] = meta.get("observe_seconds")
    out["t_kill"] = meta.get("t_kill")
    out["t_restart"] = meta.get("t_restart")
    out["t_base"] = meta.get("t_base")
    out["t_end"] = meta.get("t_end")
    out["run_seconds"] = (meta["t_end"] - meta["t_kill"]) if meta.get("t_end") and meta.get("t_kill") else None
    out["fp_base"] = meta.get("fp_base")
    out["final_fp"] = meta.get("final_fp")
    fb = meta.get("fp_base")
    ff = meta.get("final_fp") or [None, None]
    out["psk_unchanged"] = bool(fb and all(x == fb for x in ff if x))
    hs = meta.get("hs_base") or ["", ""]
    epoch = None
    for v in hs:
        try:
            epoch = int(v)
            break
        except Exception:
            continue
    if epoch is not None and meta.get("t_end"):
        # Legacy proxy: time since the last WG handshake epoch.  It is not the
        # OSK installation age; kept for traceability only.
        out["old_hs_age_end_s"] = round(meta["t_end"] - epoch, 3)
        out["old_psk_age_end_s"] = out["old_hs_age_end_s"]
    else:
        out["old_hs_age_end_s"] = None
        out["old_psk_age_end_s"] = None
    # Age from the write-outcome records of the current shared OSK batch:
    # kappa = t - min(t_A, t_B) (the earlier of the two successful writes).
    bw0 = meta.get("baseline_writes", {})
    wt = []
    for side in ("a", "b"):
        for w in bw0.get(side, []) or []:
            try:
                if int(w.get("exit_code", 0)) == 0 and w.get("reason") == "exchanged":
                    wt.append(float(w["t"]))
            except Exception:
                pass
    out["old_shared_write_times"] = sorted(wt)
    if wt and meta.get("t_end"):
        out["old_shared_age_writes_end_s"] = round(meta["t_end"] - min(wt), 3)
    else:
        out["old_shared_age_writes_end_s"] = None
    # Age of the current shared fingerprint as first seen by refmon
    # (since_change is reset on every shared-fingerprint change).
    samples = read_csv(os.path.join(d, "refmon", "refmon_samples.csv"))
    first_shared = None
    for row in samples:
        if row.get("shared"):
            try:
                first_shared = float(row["t"])
            except Exception:
                first_shared = None
            break
    out["shared_first_seen_t"] = first_shared
    if first_shared is not None and meta.get("t_end"):
        out["old_shared_age_refmon_end_s"] = round(meta["t_end"] - first_shared, 3)
    else:
        out["old_shared_age_refmon_end_s"] = None
    out["daemon_log_bytes"] = meta.get("log_bytes_end")
    out["alive_end"] = meta.get("alive_end")
    out["load_end"] = meta.get("load_end")

    # monitor samples / alerts
    rdir = os.path.join(d, "refmon")
    rm = os.path.join(rdir, "refmon_meta.json")
    if os.path.exists(rm):
        m2 = json.load(open(rm))
        out["refmon_polls"] = m2.get("counts", {}).get("polls")
        out["refmon_interval_s"] = m2.get("interval_s")
        out["refmon_stop_grace_s"] = m2.get("stop_grace_s")
        out["refmon_restart_grace_s"] = m2.get("restart_grace_s")
        out["refmon_mismatch_grace_s"] = m2.get("mismatch_grace_s")
    alerts = read_csv(os.path.join(rdir, "refmon_alerts.csv"))
    out["alerts"] = [
        {"rule": r["rule"], "side": r["side"],
         "since": float(r["since"]), "raised_t": float(r["raised_t"]),
         "cleared_t": float(r["cleared_t"]) if r.get("cleared_t") else None,
         "duration_s": float(r["duration_s"]), "detail": r["detail"]}
        for r in alerts]
    if name == "both_stop":
        al = [a for a in out["alerts"] if a["rule"] == "BOTH_STOPPED"]
        if al and meta.get("t_kill"):
            out["alert_raised_t"] = al[0]["raised_t"]
            out["alert_since"] = al[0]["since"]
            out["alert_delay_s"] = round(al[0]["raised_t"] - meta["t_kill"], 3)
            out["alert_detail"] = al[0]["detail"]
            # Lead time from the alert to the first instant kappa could exceed 180 s
            if wt:
                age_at_alert = al[0]["raised_t"] - min(wt)
                out["old_shared_age_at_alert_s"] = round(age_at_alert, 3)
                out["precursor_lead_s"] = round(180.0 - age_at_alert, 1)
    elif name == "sessionless":
        al = [a for a in out["alerts"]
              if a["rule"] == "SESSIONLESS" and a["side"] == "a"]
        if al and meta.get("t_restart"):
            out["alert_raised_t"] = al[0]["raised_t"]
            out["alert_since"] = al[0]["since"]
            out["alert_delay_s"] = round(al[0]["raised_t"] - meta["t_restart"], 3)
            out["alert_detail"] = al[0]["detail"]
    elif name == "writefail":
        al = [a for a in out["alerts"] if a["rule"] == "WRITE_FAILED"]
        if al:
            out["alert_raised_t"] = al[0]["raised_t"]
            out["alert_delay_s"] = round(al[0]["raised_t"] - al[0]["since"], 3)
            out["alert_detail"] = al[0]["detail"]
        sl = [a for a in out["alerts"]
              if a["rule"] == "SESSIONLESS" and a["side"] == "a"]
        out["n_sessionless_alerts"] = len(sl)
        if sl:
            a0 = sl[0]
            out["sessionless_alert"] = {
                "side": a0["side"], "since": a0["since"],
                "raised_t": a0["raised_t"], "cleared_t": a0["cleared_t"],
                "duration_s": a0["duration_s"]}
            if meta.get("t_restart"):
                out["sessionless_alert_delay_s"] = round(
                    a0["raised_t"] - meta["t_restart"], 3)
            if wt:
                out["old_shared_age_at_sessionless_alert_s"] = round(
                    a0["raised_t"] - min(wt), 3)
                out["sessionless_false_alarm"] = bool(
                    out["old_shared_age_at_sessionless_alert_s"] < 180.0)
        # write logs
        wa = meta.get("writes_end", {}).get("a", [])
        wb = meta.get("writes_end", {}).get("b", [])
        out["writes_a"] = wa
        out["writes_b"] = wb
        fails = [w for w in wa + wb if int(w.get("exit_code", 0)) != 0]
        if fails:
            out["first_failure"] = fails[0]
            out["fail_exit_code"] = int(fails[0]["exit_code"])
            out["fail_reason"] = fails[0].get("reason")
            out["fail_record_t"] = float(fails[0]["t"])
            if out.get("alert_raised_t"):
                out["alert_delay_from_write_s"] = round(
                    out["alert_raised_t"] - float(fails[0]["t"]), 3)
        out["n_write_records"] = len(wa) + len(wb)
        out["n_write_failures"] = len(fails)
        bw = meta.get("baseline_writes", {})
        out["baseline_writes_ok"] = bool(
            bw.get("a") and bw.get("b")
            and all(int(w.get("exit_code", 0)) == 0 for w in bw["a"] + bw["b"])
            and all(w.get("reason") == "exchanged" for w in bw["a"] + bw["b"]))
        out["baseline_writes"] = bw

    # baseline write records for the other scenarios
    if name != "writefail":
        bw = meta.get("baseline_writes", {})
        out["baseline_writes"] = bw
        out["baseline_writes_ok"] = bool(
            bw.get("a") and bw.get("b")
            and all(int(w.get("exit_code", 0)) == 0 for w in bw["a"] + bw["b"])
            and all(w.get("reason") == "exchanged" for w in bw["a"] + bw["b"]))
        we = meta.get("writes_end", {})
        out["writes_end"] = {k: len(v) for k, v in we.items()}
        out["writes_end_failures"] = sum(
            1 for v in we.values() for w in v if int(w.get("exit_code", 0)) != 0)
        out["n_write_records_end"] = sum(len(v) for v in we.values())

    # ping polls in the observe phase
    ping = read_csv(os.path.join(d, "ping.csv"))
    if name != "writefail":
        obs = [r for r in ping if r.get("phase") == "observe"]
        out["ping_polls"] = len(obs)
        out["ping_ok_both"] = sum(
            1 for r in obs if r.get("a2b") == "1" and r.get("b2a") == "1")
    # post-restart InitHello attempts A->B (sessionless)
    pk = read_csv(os.path.join(d, "packets.csv"))
    if meta.get("t_restart"):
        out["post_inithello_a2b"] = sum(
            1 for r in pk if r.get("dir") == "AtoB"
            and r.get("msg_type") == "InitHello"
            and float(r.get("t", 0)) > meta["t_restart"])
    return out


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else ROOT
    summary = {"meta": {"interval_s": 0.5},
               "both_stop": parse_scenario(os.path.join(root, "both_stop"), "both_stop"),
               "sessionless": parse_scenario(os.path.join(root, "sessionless"), "sessionless"),
               "writefail": parse_scenario(os.path.join(root, "writefail"), "writefail")}
    # fill meta defaults from the first scenario that has them
    for k in ("refmon_interval_s", "refmon_stop_grace_s",
              "refmon_restart_grace_s", "refmon_mismatch_grace_s"):
        for sc in ("both_stop", "sessionless", "writefail"):
            if summary[sc].get(k) is not None:
                summary["meta"][k.replace("refmon_", "")] = summary[sc][k]
                break
    if summary["writefail"].get("present"):
        summary["meta"]["writefail_seconds"] = round(
            summary["writefail"].get("run_seconds") or 0.0, 1)
    out_path = os.path.join(root, "summary.json")
    with open(out_path, "w") as f:
        json.dump(summary, f, indent=1)
    for sc in ("both_stop", "sessionless", "writefail"):
        s = summary[sc]
        print(sc, "present", s.get("present"), "alerts", len(s.get("alerts", [])),
              "delay", s.get("alert_delay_s"), "age", s.get("old_psk_age_end_s"),
              "pings", s.get("ping_ok_both"), "/", s.get("ping_polls"),
              "logs", s.get("daemon_log_bytes"),
              "fail", s.get("fail_exit_code"), s.get("n_write_failures"))
    print("wrote", out_path)


if __name__ == "__main__":
    main()
