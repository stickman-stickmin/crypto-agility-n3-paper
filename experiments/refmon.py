#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""refmon.py -- minimal external reference monitor (M5-2 prototype).

The monitor runs outside the data plane and polls two peers, one network
namespace each:

  * ``wg show <dev> preshared-keys``    -> PSK fingerprint (SHA-256 prefix of
                                            the base64 value; the key itself is
                                            never persisted),
  * ``wg show <dev> latest-handshakes`` -> epoch seconds of the last handshake,
  * ``ip netns pids <ns>``              -> Rosenpass daemon PIDs (cmdline
                                            filtered),
  * optionally the write-outcome log written by the patched binary
    (ROSENPASS_WRITE_LOG: one JSON line per completed ``wg set``).

State kept across polls: per-side PSK fingerprint, per-side daemon PID
generation, last shared PSK fingerprint and when it changed.  Alert rules:

  BOTH_STOPPED  both daemon sets empty for >= --stop-grace while a PSK is
                configured (the frozen state; old shared OSK stays in kernel)
  SESSIONLESS   a side was restarted >= --restart-grace ago and no new shared
                PSK has been observed since (restarted daemon, no session)
  PSK_MISMATCH  both PSKs present and different for >= --mismatch-grace
  WRITE_FAILED  a write-outcome record with a non-zero exit code

Outputs in --out DIR:
  refmon_samples.csv  t,fp_a,fp_b,hs_a,hs_b,pid_a,pid_b,gen_a,gen_b,shared,
                      pending_a,pending_b
  refmon_alerts.csv   rule,side,since,raised_t,cleared_t,duration_s,detail
  refmon_writes.csv   t_recv,side,t,peer,reason,dev,exit_code
  refmon.log          human-readable raise/clear lines
  refmon_meta.json    summary counts

Exit: on SIGTERM/SIGINT or after --run-seconds.  Must run as root (netns).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import signal
import subprocess
import sys
import time

ZERO_RAW = {"(none)", ""}


def now() -> float:
    return time.time()


def fp_of(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--ns-a", required=True)
    ap.add_argument("--ns-b", required=True)
    ap.add_argument("--dev", default="wg0")
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--stop-grace", type=float, default=10.0)
    ap.add_argument("--restart-grace", type=float, default=10.0)
    ap.add_argument("--mismatch-grace", type=float, default=5.0)
    ap.add_argument("--write-log-a", default="")
    ap.add_argument("--write-log-b", default="")
    ap.add_argument("--daemon-match", default="rosenpass")
    ap.add_argument("--run-seconds", type=float, default=0.0)
    args = ap.parse_args()

    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    logf = open(os.path.join(out, "refmon.log"), "w", buffering=1)
    alerts_f = open(os.path.join(out, "refmon_alerts.csv"), "w", newline="",
                    buffering=1)
    alerts_w = csv.writer(alerts_f)
    alerts_w.writerow(["rule", "side", "since", "raised_t", "cleared_t",
                       "duration_s", "detail"])
    samples_f = open(os.path.join(out, "refmon_samples.csv"), "w", newline="",
                     buffering=1)
    samples_w = csv.writer(samples_f)
    samples_w.writerow(["t", "fp_a", "fp_b", "hs_a", "hs_b", "pid_a", "pid_b",
                        "gen_a", "gen_b", "shared", "pending_a", "pending_b"])
    writes_f = open(os.path.join(out, "refmon_writes.csv"), "w", newline="",
                    buffering=1)
    writes_w = csv.writer(writes_f)
    writes_w.writerow(["t_recv", "side", "t", "peer", "reason", "dev",
                       "exit_code"])

    def say(msg):
        line = "%.3f %s" % (now(), msg)
        logf.write(line + "\n")
        print(line, flush=True)

    stop = {"v": False}

    def on_sig(signum, frame):
        stop["v"] = True

    signal.signal(signal.SIGTERM, on_sig)
    signal.signal(signal.SIGINT, on_sig)

    def run(cmd, timeout=3):
        try:
            return subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=timeout)
        except Exception:
            return None

    def read_pids(ns):
        p = run(["ip", "netns", "pids", ns])
        if p is None or p.returncode != 0:
            return []
        res = []
        for tok in p.stdout.split():
            if not tok.isdigit():
                continue
            try:
                with open("/proc/%s/cmdline" % tok, "rb") as f:
                    cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
            except OSError:
                continue
            if args.daemon_match in cmd:
                res.append(int(tok))
        return sorted(res)

    def read_wg(ns):
        p = run(["ip", "netns", "exec", ns, "sh", "-c",
                 "wg show %s preshared-keys; wg show %s latest-handshakes"
                 % (args.dev, args.dev)])
        if p is None or p.returncode != 0:
            return "none", ""
        lines = [l for l in p.stdout.splitlines() if l.strip()]
        raw, hs = "", ""
        if len(lines) >= 1:
            parts = lines[0].split()
            raw = parts[-1] if parts else ""
        if len(lines) >= 2:
            parts = lines[1].split()
            hs = parts[-1] if parts else ""
        return ("none" if raw in ZERO_RAW else fp_of(raw)), hs

    class Tail:
        def __init__(self, path):
            self.path = path
            self.off = 0

        def new_lines(self):
            if not self.path or not os.path.exists(self.path):
                return []
            try:
                size = os.path.getsize(self.path)
            except OSError:
                return []
            if size < self.off:
                self.off = 0
            try:
                with open(self.path, "r", errors="replace") as f:
                    f.seek(self.off)
                    chunk = f.read()
            except OSError:
                return []
            # only consume complete lines
            if "\n" not in chunk:
                return []
            head, tail = chunk.rsplit("\n", 1)
            self.off += len(chunk) - len(tail)
            return [l for l in head.split("\n") if l.strip()]

    tails = {"a": Tail(args.write_log_a), "b": Tail(args.write_log_b)}

    gen = {"a": 0, "b": 0}
    prev_pids = {"a": [], "b": []}
    pending = {"a": None, "b": None}
    last_shared = {"fp": None, "since_change": None, "changes": 0}
    active = {}
    onset = {}
    completed = []
    counts = {"polls": 0, "restarts": 0, "shared_changes": 0,
              "writes_seen": 0, "write_failures": 0}
    t_start = now()

    def clear(key, t, detail=""):
        ep = active.pop(key, None)
        if ep is None:
            return
        dur = max(0.0, t - ep["since"])
        completed.append((key[0], key[1], ep["since"], ep["raised_t"], t,
                          dur, ep["detail"]))
        alerts_w.writerow([key[0], key[1], "%.6f" % ep["since"],
                           "%.6f" % ep["raised_t"], "%.6f" % t,
                           "%.3f" % dur, ep["detail"]])
        say("CLEAR %s side=%s since=%.3f raised=%.3f dur=%.3f %s"
            % (key[0], key[1], ep["since"], ep["raised_t"], dur, detail))

    def raise_(key, since, t, detail):
        if key in active:
            return
        active[key] = {"since": since, "raised_t": t, "detail": detail}
        say("RAISE %s side=%s since=%.3f delay=%.3f %s"
            % (key[0], key[1], since, t - since, detail))

    while not stop["v"]:
        t = now()
        if args.run_seconds > 0 and t - t_start >= args.run_seconds:
            break
        counts["polls"] += 1

        # ---- daemon liveness / restarts ----
        pids = {"a": read_pids(args.ns_a), "b": read_pids(args.ns_b)}
        for s in ("a", "b"):
            if pids[s]:
                if not prev_pids[s] or set(pids[s]) != set(prev_pids[s]):
                    # a new daemon process generation appeared
                    gen[s] += 1
                    counts["restarts"] += 1
                    if last_shared["fp"] is not None:
                        pending[s] = t
                        say("RESTART side=%s gen=%d pids=%s old_fp=%s"
                            % (s, gen[s], pids[s], last_shared["fp"]))
                    else:
                        say("START side=%s gen=%d pids=%s"
                            % (s, gen[s], pids[s]))
            else:
                # no daemon running: clear sessionless episode/pending for side
                pending[s] = None
                clear(("SESSIONLESS", s), t, "daemon not running")
            prev_pids[s] = pids[s]

        # ---- PSK fingerprints / handshake epochs ----
        fp_a, hs_a = read_wg(args.ns_a)
        fp_b, hs_b = read_wg(args.ns_b)
        shared = None
        if fp_a == fp_b and fp_a not in ("none", ""):
            shared = fp_a
        if shared is not None and shared != last_shared["fp"]:
            if last_shared["fp"] is not None:
                counts["shared_changes"] += 1
                say("SHARED_CHANGED old=%s new=%s"
                    % (last_shared["fp"], shared))
            last_shared["fp"] = shared
            last_shared["since_change"] = t
            # a new shared OSK ends any sessionless pending state
            for s in ("a", "b"):
                if pending[s] is not None:
                    pending[s] = None
                clear(("SESSIONLESS", s), t, "new shared OSK observed")

        # ---- rule: BOTH_STOPPED ----
        key = ("BOTH_STOPPED", "a+b")
        if (not pids["a"] and not pids["b"]
                and last_shared["fp"] is not None):
            if key not in onset:
                onset[key] = t
            if (t - onset[key] >= args.stop_grace and key not in active):
                raise_(key, onset[key], t,
                       "both daemon sets empty, configured PSK fingerprint %s"
                       % last_shared["fp"])
        else:
            onset.pop(key, None)
            clear(key, t, "a daemon is running")

        # ---- rule: SESSIONLESS ----
        for s in ("a", "b"):
            if pending[s] is not None and pids[s]:
                since = pending[s]
                if t - since >= args.restart_grace:
                    raise_(("SESSIONLESS", s), since, t,
                           "restarted pid gen %d, no new shared PSK since "
                           "restart, old shared fingerprint %s"
                           % (gen[s], last_shared["fp"]))
            else:
                clear(("SESSIONLESS", s), t, "no pending restart")

        # ---- rule: PSK_MISMATCH ----
        key = ("PSK_MISMATCH", "a/b")
        if (fp_a not in ("none", "") and fp_b not in ("none", "")
                and fp_a != fp_b):
            if key not in onset:
                onset[key] = t
            if (t - onset[key] >= args.mismatch_grace and key not in active):
                raise_(key, onset[key], t, "fp_a=%s fp_b=%s" % (fp_a, fp_b))
        else:
            onset.pop(key, None)
            clear(key, t, "PSKs agree or absent")

        # ---- rule: WRITE_FAILED (event; reads patched write-outcome log) ----
        for s, path in (("a", args.write_log_a), ("b", args.write_log_b)):
            if not path:
                continue
            for line in tails[s].new_lines():
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                counts["writes_seen"] += 1
                code = int(rec.get("exit_code", 0))
                writes_w.writerow(["%.6f" % t, s,
                                   "%.3f" % float(rec.get("t", t)),
                                   rec.get("peer", ""), rec.get("reason", ""),
                                   rec.get("dev", ""), code])
                if code != 0:
                    counts["write_failures"] += 1
                    tw = float(rec.get("t", t))
                    completed.append(("WRITE_FAILED", s, tw, t, t, 0.0,
                                      "exit_code=%d reason=%s dev=%s"
                                      % (code, rec.get("reason", ""),
                                         rec.get("dev", ""))))
                    alerts_w.writerow(["WRITE_FAILED", s, "%.6f" % tw,
                                       "%.6f" % t, "%.6f" % t, "0.000",
                                       "exit_code=%d reason=%s dev=%s"
                                       % (code, rec.get("reason", ""),
                                          rec.get("dev", ""))])
                    say("ALERT WRITE_FAILED side=%s exit_code=%d reason=%s dev=%s"
                        % (s, code, rec.get("reason", ""), rec.get("dev", "")))

        samples_w.writerow(["%.6f" % t, fp_a, fp_b, hs_a, hs_b,
                            ",".join(str(x) for x in pids["a"]),
                            ",".join(str(x) for x in pids["b"]),
                            gen["a"], gen["b"], shared or "",
                            "" if pending["a"] is None else "%.3f" % pending["a"],
                            "" if pending["b"] is None else "%.3f" % pending["b"]])
        time.sleep(max(0.05, args.interval))

    t_end = now()
    for key in list(active.keys()):
        clear(key, t_end, "monitor stopped")
    try:
        alerts_f.close()
        samples_f.close()
        writes_f.close()
    except Exception:
        pass
    meta = {"t_start": t_start, "t_end": t_end, "argv": sys.argv,
            "interval_s": args.interval, "stop_grace_s": args.stop_grace,
            "restart_grace_s": args.restart_grace,
            "mismatch_grace_s": args.mismatch_grace,
            "write_log_a": args.write_log_a, "write_log_b": args.write_log_b,
            "counts": counts,
            "alerts_raised": [list(x) for x in completed]}
    with open(os.path.join(out, "refmon_meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    say("stopped polls=%d restarts=%d writes=%d failures=%d"
        % (counts["polls"], counts["restarts"], counts["writes_seen"],
           counts["write_failures"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
