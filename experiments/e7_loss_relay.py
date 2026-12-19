#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E7: real Rosenpass 0.2.3 daemons behind a logging UDP relay.

This is a single-host, three-namespace experiment.  WireGuard's data/control
path stays on a direct veth pair; the Rosenpass UDP port (9999) is routed
through a relay namespace, where a userspace relay can

  * add a fixed one-way delay (default 0.5 s, matching the model's L);
  * drop all packets (clean baseline);
  * drop the first occurrence of one message type (targeted semantics test);
  * drop each packet independently with probability p;
  * alternate between up and down bursts (exponential durations, mean down
    ``beta`` and mean up ``beta*(1-p)/p``).

The relay classifies a datagram by its first payload byte, which is the
plaintext Rosenpass message type (msgs.rs: 0x81 InitHello, 0x82 RespHello,
0x83 InitConf, 0x84 EmptyData).  It logs every decision to packets.csv.

The Rosenpass configuration is two-sided (both peers have an endpoint), the
same regime as the source-derived model's role alternation.  A fresh two-sided
startup would make both peers initiate at t=0 and hit the simultaneous-
initiation path; the relay therefore drops B->A InitHello silently until the
first shared OSK is observed (startup stagger).  After that first handshake
the 120 s/130 s role offset alternates the initiator as in the model.  The
legacy single-initiator configuration is still available with
--single-initiator for comparison.

The daemons run with verbosity = "Verbose" and RUST_LOG=info so that the
daemon log carries the implementation's own output_key reasons
("Exchanged key with peer", "Erasing outdated key from peer").  A monitor
thread samples both peers' wg PSK fingerprints and latest-handshakes and
stamps each new daemon-log line with host receive time.

No key material is written to the output: only 16-hex truncated SHA-256
fingerprints of the base64 PSK strings, plus handshake epochs.

Outputs (in --out DIR):
  packets.csv      t,dir,msg_type,size,action,channel
  psk.csv          t,fp_a,fp_b,hs_a,hs_b (on change + heartbeats)
  events.csv       t,side,kind,line
  a.daemon.log / b.daemon.log / relay.log
  run.log          human-readable orchestration log
  meta.json        topology, constants, timings, seed, counts

Usage:
  sudo python3 e7_loss_relay.py --mode clean    --out /tmp/e7-clean
  sudo python3 e7_loss_relay.py --mode targeted --dropfirst RespHello --out ...
  sudo python3 e7_loss_relay.py --mode burst --loss 0.30 --beta 80 --run-seconds 7200 --instance 0 --out ...
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import heapq
import json
import os
import random
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

MSG_NAMES = {0x81: "InitHello", 0x82: "RespHello",
             0x83: "InitConf", 0x84: "EmptyData"}
RP_PORT = 9999
ZERO_RAW = {"(none)", ""}


def now() -> float:
    return time.time()


def fp_of(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# ===========================================================================
# Relay (runs as a child process inside the relay namespace)
# ===========================================================================
def relay_main(args):
    out = args.out
    rng = random.Random(args.seed)
    sock_a = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock_b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock_a.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock_b.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock_a.bind((args.sock_a, RP_PORT))
    sock_b.bind((args.sock_b, RP_PORT))
    sock_a.setblocking(False)
    sock_b.setblocking(False)
    dst_a = (args.dst_a, RP_PORT)   # where packets for A go
    dst_b = (args.dst_b, RP_PORT)   # where packets for B go

    pkt_f = open(os.path.join(out, "packets.csv"), "w", newline="")
    pkt_w = csv.writer(pkt_f)
    pkt_w.writerow(["t", "dir", "msg_type", "size", "action", "channel"])
    pkt_f.flush()
    chan_f = open(os.path.join(out, "relay.log"), "w", buffering=1)
    meta_f = open(os.path.join(out, "relay_meta.json"), "w")

    state = {
        "active": args.mode == "targeted" or args.mode == "clean",
        "channel": "up",
        "next_change": None,
        "counts": {},
    }
    loss_mode = args.mode in ("indep", "burst")
    if loss_mode:
        state["active"] = False

    def log(msg):
        chan_f.write("%.6f %s\n" % (now(), msg))

    def maybe_activate(t):
        if state["active"] or not loss_mode:
            return
        if os.path.exists(args.control):
            state["active"] = True
            if args.mode == "burst":
                # stationary initial phase: down with probability p
                if rng.random() < args.loss:
                    state["channel"] = "down"
                    mean = args.beta
                else:
                    state["channel"] = "up"
                    mean = args.beta * (1.0 - args.loss) / args.loss
                state["next_change"] = t + rng.expovariate(1.0 / mean)
            log("LOSS_ACTIVE t=%.6f mode=%s p=%.4f beta=%.3f" %
                (t, args.mode, args.loss, args.beta))
            state["activated_at"] = t

    def channel_at(t):
        """Advance the burst channel to time t; return up/down."""
        if args.mode != "burst":
            return "up"
        while state["next_change"] is not None and t >= state["next_change"]:
            tc = state["next_change"]
            if state["channel"] == "up":
                state["channel"] = "down"
                mean = args.beta
            else:
                state["channel"] = "up"
                mean = args.beta * (1.0 - args.loss) / args.loss
            state["next_change"] = tc + rng.expovariate(1.0 / mean)
            log("CHANNEL %.6f -> %s" % (tc, state["channel"]))
        return state["channel"]

    def decide(t, direction, mtype):
        """Return (action, channel)."""
        key = (direction, mtype)
        state["counts"][key] = state["counts"].get(key, 0) + 1
        n = state["counts"][key]
        if args.mode == "block":
            if args.block_control and not os.path.exists(args.block_control):
                return "drop", "block"
            return "forward", "up"
        if args.mode == "clean":
            return "forward", "up"
        if args.mode == "targeted":
            if n == 1 and args.dropfirst and MSG_NAMES.get(mtype) == args.dropfirst:
                return "drop", "up"
            return "forward", "up"
        if not state["active"]:
            return "forward", "up"
        if args.mode == "indep":
            if rng.random() < args.loss:
                return "drop", "up"
            return "forward", "up"
        ch = channel_at(t)
        if ch == "down":
            return "drop", "down"
        return "forward", "up"

    heap = []
    seq = 0
    stop = False
    t_end = None
    if args.relay_seconds and args.relay_seconds > 0:
        t_end = now() + args.relay_seconds

    def flush_sends(t):
        nonlocal seq
        while heap and heap[0][0] <= t:
            due, _s, out_sock, dst, data = heapq.heappop(heap)
            try:
                out_sock.sendto(data, dst)
            except OSError as e:
                log("SEND_ERR %s" % e)

    while not stop:
        t = now()
        if t_end is not None and t >= t_end:
            break
        maybe_activate(t)
        flush_sends(t)
        timeout = 0.01
        if heap:
            timeout = max(0.0, min(0.01, heap[0][0] - now()))
        try:
            r, _, _ = select.select([sock_a, sock_b], [], [], timeout)
        except OSError:
            break
        for s in r:
            while True:
                try:
                    data, addr = s.recvfrom(65535)
                except BlockingIOError:
                    break
                except OSError:
                    break
                if not data:
                    continue
                t = now()
                # sock_b receives A->B (dest is B-facing addr); sock_a B->A
                if s is sock_b:
                    direction = "AtoB"
                    out_sock, dst = sock_a, dst_b
                else:
                    direction = "BtoA"
                    out_sock, dst = sock_b, dst_a
                mtype = data[0]
                if (args.stagger_control and direction == "BtoA"
                        and mtype == 0x81
                        and not os.path.exists(args.stagger_control)):
                    # startup stagger gate: not a measured channel decision
                    log("STAGGER_DROP t=%.6f BtoA InitHello" % t)
                    continue
                action, ch = decide(t, direction, mtype)
                pkt_w.writerow(["%.6f" % t, direction,
                                MSG_NAMES.get(mtype, "0x%02x" % mtype),
                                len(data), action, ch])
                if action == "forward":
                    if args.delay > 0:
                        seq += 1
                        heapq.heappush(heap, (t + args.delay, seq, out_sock,
                                              dst, data))
                    else:
                        try:
                            out_sock.sendto(data, dst)
                        except OSError as e:
                            log("SEND_ERR %s" % e)
        flush_sends(now())
        pkt_f.flush()
    pkt_f.flush()
    pkt_f.close()
    json.dump({"rng_seed": args.seed, "mode": args.mode,
               "loss": args.loss, "beta": args.beta, "delay": args.delay,
               "counts": {"%s|%s" % (d, MSG_NAMES.get(m, str(m))): n
                          for (d, m), n in state["counts"].items()},
               "activated_at": state.get("activated_at")},
              meta_f, indent=1)
    meta_f.close()
    return 0


# ===========================================================================
# Orchestrator
# ===========================================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["clean", "targeted", "indep", "burst",
                                       "block"],
                    default="clean")
    ap.add_argument("--out", default="/tmp/e7-out")
    ap.add_argument("--instance", type=int, default=0)
    ap.add_argument("--delay", type=float, default=0.5)
    ap.add_argument("--loss", type=float, default=0.5)
    ap.add_argument("--beta", type=float, default=80.0)
    ap.add_argument("--seed", type=int, default=20261215)
    ap.add_argument("--run-seconds", type=float, default=0.0)
    ap.add_argument("--cycles", type=int, default=2)
    ap.add_argument("--dropfirst", default="")
    ap.add_argument("--poll", type=float, default=0.25)
    ap.add_argument("--relay-seconds", type=float, default=0.0)
    # hidden relay args
    ap.add_argument("--relay", action="store_true")
    ap.add_argument("--sock-a", default="")
    ap.add_argument("--sock-b", default="")
    ap.add_argument("--dst-a", default="")
    ap.add_argument("--dst-b", default="")
    ap.add_argument("--control", default="")
    ap.add_argument("--block-control", default="")
    ap.add_argument("--stagger-control", default="")
    ap.add_argument("--single-initiator", action="store_true",
                    help="legacy config: B has no endpoint")
    args = ap.parse_args()
    if args.relay:
        sys.exit(relay_main(args))

    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    i = args.instance
    nsA, nsB, nsR = "e7%da" % i, "e7%db" % i, "e7%dr" % i
    v_ar, v_ra = "e7%dar" % i, "e7%dra" % i
    v_br, v_rb = "e7%dbr" % i, "e7%drb" % i
    v_ab, v_ba = "e7%dab" % i, "e7%dba" % i
    oct2 = 100 + i
    ip_a, ip_ra = "10.%d.0.1" % oct2, "10.%d.0.2" % oct2
    ip_b, ip_rb = "10.%d.1.1" % oct2, "10.%d.1.2" % oct2
    ip_ab_a, ip_ab_b = "10.%d.2.1" % oct2, "10.%d.2.2" % oct2
    tun_a, tun_b = "10.%d.3.1" % oct2, "10.%d.3.2" % oct2
    wg_port_a, wg_port_b = "53001", "53002"

    logf = open(os.path.join(out, "run.log"), "w", buffering=1)

    def say(msg):
        line = "%.3f %s" % (now(), msg)
        logf.write(line + "\n")
        print(line, flush=True)

    work = os.path.join(out, "work")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work, mode=0o700, exist_ok=True)
    os.chmod(work, 0o700)

    def sh(cmd, check=True, timeout=20):
        p = subprocess.run(cmd, shell=isinstance(cmd, str),
                           capture_output=True, text=True, timeout=timeout)
        if check and p.returncode != 0:
            raise RuntimeError("cmd failed: %s\n%s\n%s" % (cmd, p.stdout, p.stderr))
        return p

    def ns_cmd(ns, *cmd):
        return ["ip", "netns", "exec", ns] + list(cmd)

    procs = []
    relay_proc = None
    stop_evt = threading.Event()
    mon = None
    t_start = now()
    try:
        # ---- cleanup any stale objects of this instance ----
        for ns in (nsA, nsB, nsR):
            sh(["ip", "netns", "del", ns], check=False)
        for v in (v_ar, v_br, v_ab):
            sh(["ip", "link", "del", v], check=False)

        # ---- keys ----
        wd = os.path.join(work, "keys")
        os.makedirs(wd)
        for side in ("a", "b"):
            sec = os.path.join(wd, side + ".wg.sec")
            pub = os.path.join(wd, side + ".wg.pub")
            key = sh(["wg", "genkey"]).stdout.strip()
            with open(sec, "w") as f:
                f.write(key + "\n")
            os.chmod(sec, 0o600)
            p = subprocess.run(["wg", "pubkey"], input=key + "\n",
                               capture_output=True, text=True, timeout=10)
            if p.returncode != 0:
                raise RuntimeError("wg pubkey failed: " + p.stderr)
            with open(pub, "w") as f:
                f.write(p.stdout.strip() + "\n")
            sh(["rosenpass", "gen-keys", "--public-key",
                os.path.join(wd, side + ".rp.pub"), "--secret-key",
                os.path.join(wd, side + ".rp.sec")])
        pub_a = open(os.path.join(wd, "a.wg.pub")).read().strip()
        pub_b = open(os.path.join(wd, "b.wg.pub")).read().strip()

        # ---- topology ----
        for ns in (nsA, nsB, nsR):
            sh(["ip", "netns", "add", ns])
        sh(["ip", "link", "add", v_ar, "type", "veth", "peer", "name", v_ra])
        sh(["ip", "link", "set", v_ar, "netns", nsA])
        sh(["ip", "link", "set", v_ra, "netns", nsR])
        sh(["ip", "link", "add", v_br, "type", "veth", "peer", "name", v_rb])
        sh(["ip", "link", "set", v_br, "netns", nsB])
        sh(["ip", "link", "set", v_rb, "netns", nsR])
        sh(["ip", "link", "add", v_ab, "type", "veth", "peer", "name", v_ba])
        sh(["ip", "link", "set", v_ab, "netns", nsA])
        sh(["ip", "link", "set", v_ba, "netns", nsB])

        sh(["ip", "-n", nsA, "addr", "add", ip_a + "/24", "dev", v_ar])
        sh(["ip", "-n", nsA, "addr", "add", ip_ab_a + "/24", "dev", v_ab])
        sh(["ip", "-n", nsB, "addr", "add", ip_b + "/24", "dev", v_br])
        sh(["ip", "-n", nsB, "addr", "add", ip_ab_b + "/24", "dev", v_ba])
        sh(["ip", "-n", nsR, "addr", "add", ip_ra + "/24", "dev", v_ra])
        sh(["ip", "-n", nsR, "addr", "add", ip_rb + "/24", "dev", v_rb])
        for ns in (nsA, nsB, nsR):
            sh(["ip", "-n", ns, "link", "set", "lo", "up"])
        sh(["ip", "-n", nsA, "link", "set", v_ar, "up"])
        sh(["ip", "-n", nsA, "link", "set", v_ab, "up"])
        sh(["ip", "-n", nsB, "link", "set", v_br, "up"])
        sh(["ip", "-n", nsB, "link", "set", v_ba, "up"])
        sh(["ip", "-n", nsR, "link", "set", v_ra, "up"])
        sh(["ip", "-n", nsR, "link", "set", v_rb, "up"])
        # default routes: A and B reach the relay address on the far side
        sh(["ip", "-n", nsA, "route", "add", "default", "via", ip_ra])
        sh(["ip", "-n", nsB, "route", "add", "default", "via", ip_rb])
        # disable rp_filter inside R (packets are delivered locally after routing)
        sh(["ip", "netns", "exec", nsR, "sysctl", "-qw",
            "net.ipv4.conf.all.rp_filter=0"])
        sh(["ip", "netns", "exec", nsR, "sysctl", "-qw",
            "net.ipv4.conf.default.rp_filter=0"])

        # ---- WireGuard interface on the direct veth pair ----
        for ns, tun, priv, pub, listen, ep_ip, ep_port in (
                (nsA, tun_a, "a.wg.sec", pub_b, wg_port_a, ip_ab_b, wg_port_b),
                (nsB, tun_b, "b.wg.sec", pub_a, wg_port_b, ip_ab_a, wg_port_a)):
            sh(["ip", "-n", ns, "link", "add", "wg0", "type", "wireguard"])
            sh(["ip", "-n", ns, "addr", "add", tun + "/32", "dev", "wg0"])
            sh(ns_cmd(ns, "wg", "set", "wg0",
                      "private-key", os.path.join(wd, priv),
                      "listen-port", listen,
                      "peer", pub, "allowed-ips", tun.replace(".1", ".2") + "/32"
                      if tun.endswith(".1") else tun.replace(".2", ".1") + "/32",
                      "endpoint", ep_ip + ":" + ep_port,
                      "persistent-keepalive", "5"))
            sh(["ip", "-n", ns, "link", "set", "wg0", "up"])
        sh(["ip", "-n", nsA, "route", "add", tun_b + "/32", "dev", "wg0"])
        sh(["ip", "-n", nsB, "route", "add", tun_a + "/32", "dev", "wg0"])

        # ---- rosenpass configs (both directions via relay) ----
        cfg_a = os.path.join(work, "a.toml")
        cfg_b = os.path.join(work, "b.toml")
        with open(cfg_a, "w") as f:
            f.write(f'''public_key = "{os.path.join(wd, "a.rp.pub")}"
secret_key = "{os.path.join(wd, "a.rp.sec")}"
listen = ["{ip_a}:{RP_PORT}"]
verbosity = "Verbose"

[[peers]]
public_key = "{os.path.join(wd, "b.rp.pub")}"
endpoint = "{ip_rb}:{RP_PORT}"
device = "wg0"
peer = "{pub_b}"
''')
        with open(cfg_b, "w") as f:
            # Two-sided by default: both peers have endpoints and alternate the
            # initiator role via the 120/130 s offset.  The legacy
            # --single-initiator mode omits B's endpoint (B can only respond).
            b_ep = "" if args.single_initiator else f'endpoint = "{ip_ra}:{RP_PORT}"\n'
            f.write(f'''public_key = "{os.path.join(wd, "b.rp.pub")}"
secret_key = "{os.path.join(wd, "b.rp.sec")}"
listen = ["{ip_b}:{RP_PORT}"]
verbosity = "Verbose"

[[peers]]
public_key = "{os.path.join(wd, "a.rp.pub")}"
{b_ep}device = "wg0"
peer = "{pub_a}"
''')
        os.chmod(cfg_a, 0o600)
        os.chmod(cfg_b, 0o600)

        # ---- start relay inside nsR ----
        control = os.path.join(work, "go")
        relay_log = open(os.path.join(out, "relay.stdout.log"), "w")
        stagger_control = os.path.join(work, "stagger_go")
        relay_cmd = ["ip", "netns", "exec", nsR, sys.executable, "-u",
                     os.path.abspath(__file__), "--relay",
                     "--out", out, "--mode", args.mode,
                     "--delay", str(args.delay), "--loss", str(args.loss),
                     "--beta", str(args.beta), "--seed", str(args.seed),
                     "--sock-a", ip_ra, "--sock-b", ip_rb,
                     "--dst-a", ip_a, "--dst-b", ip_b,
                     "--control", control, "--dropfirst", args.dropfirst]
        if not args.single_initiator:
            relay_cmd += ["--stagger-control", stagger_control]
        if args.run_seconds > 0:
            relay_cmd += ["--relay-seconds", str(args.run_seconds + 60)]
        else:
            relay_cmd += ["--relay-seconds", "300"]
        relay_proc = subprocess.Popen(relay_cmd, stdout=relay_log,
                                      stderr=subprocess.STDOUT)
        time.sleep(0.3)
        if relay_proc.poll() is not None:
            raise RuntimeError("relay exited early: see relay.stdout.log")

        # ---- monitor thread ----
        ev_f = open(os.path.join(out, "events.csv"), "w", newline="", buffering=1)
        ev_w = csv.writer(ev_f)
        ev_w.writerow(["t", "side", "kind", "line"])
        psk_f = open(os.path.join(out, "psk.csv"), "w", newline="", buffering=1)
        psk_w = csv.writer(psk_f)
        psk_w.writerow(["t", "fp_a", "fp_b", "hs_a", "hs_b"])
        logs = {
            "a": os.path.join(out, "a.daemon.log"),
            "b": os.path.join(out, "b.daemon.log"),
        }
        for p in logs.values():
            open(p, "w").close()
        pos = {"a": 0, "b": 0}
        shared = {"fp_a": "", "fp_b": "", "hs_a": "", "hs_b": "",
                  "exchanges": {"a": [], "b": []},
                  "erases": {"a": [], "b": []},
                  "last_row": (None, None, None, None), "last_write": 0.0,
                  "lock": threading.Lock()}

        def read_wg(ns):
            out_txt = sh(ns_cmd(ns, "sh", "-c",
                                "wg show wg0 preshared-keys; wg show wg0 latest-handshakes"),
                         check=False, timeout=3).stdout
            lines = [l for l in out_txt.splitlines() if l.strip()]
            raw, hs = "", ""
            if len(lines) >= 1:
                parts = lines[0].split()
                raw = parts[-1] if parts else ""
            if len(lines) >= 2:
                parts = lines[1].split()
                hs = parts[-1] if parts else ""
            if raw in ZERO_RAW:
                fp = "none"
            else:
                fp = fp_of(raw)
            return fp, hs

        def tail_log(side, t):
            p = logs[side]
            try:
                size = os.path.getsize(p)
                if size > pos[side]:
                    with open(p, "r", errors="replace") as f:
                        f.seek(pos[side])
                        chunk = f.read()
                        pos[side] = f.tell()
                    for line in chunk.splitlines():
                        if not line.strip():
                            continue
                        kind = "other"
                        if "Exchanged key with peer" in line:
                            kind = "exchange"
                            with shared["lock"]:
                                shared["exchanges"][side].append(t)
                        elif "Erasing outdated key from peer" in line:
                            kind = "erase"
                            with shared["lock"]:
                                shared["erases"][side].append(t)
                        elif "could not pass psk" in line or "wait failed" in line:
                            kind = "wg_error"
                        ev_w.writerow(["%.6f" % t, side, kind, line.strip()])
            except FileNotFoundError:
                pass

        def monitor():
            while not stop_evt.is_set():
                t = now()
                fa, ha = read_wg(nsA)
                fb, hb = read_wg(nsB)
                with shared["lock"]:
                    shared["fp_a"], shared["fp_b"] = fa, fb
                    shared["hs_a"], shared["hs_b"] = ha, hb
                    cur = (fa, fb, ha, hb)
                    if cur != shared["last_row"] or (t - shared["last_write"] >= 5.0):
                        psk_w.writerow(["%.6f" % t, fa, fb, ha, hb])
                        shared["last_row"] = cur
                        shared["last_write"] = t
                tail_log("a", t)
                tail_log("b", t)
                time.sleep(args.poll)

        mon = threading.Thread(target=monitor, daemon=True)
        mon.start()

        # ---- load / steal sampler (for the serial-run record) ----
        load_f = open(os.path.join(out, "load.csv"), "w", newline="", buffering=1)
        load_w = csv.writer(load_f)
        load_w.writerow(["t", "load1", "load5", "load15", "steal_ticks"])

        def read_load():
            try:
                l1, l5, l15 = open("/proc/loadavg").read().split()[:3]
            except Exception:
                l1 = l5 = l15 = "nan"
            steal = ""
            try:
                with open("/proc/stat") as f:
                    parts = f.readline().split()
                if len(parts) > 8:
                    steal = parts[8]
            except Exception:
                pass
            return l1, l5, l15, steal

        def load_monitor():
            while not stop_evt.is_set():
                l1, l5, l15, steal = read_load()
                load_w.writerow(["%.3f" % now(), l1, l5, l15, steal])
                stop_evt.wait(5.0)

        lmon = threading.Thread(target=load_monitor, daemon=True)
        lmon.start()

        # ---- start daemons ----
        env = os.environ.copy()
        env["RUST_LOG"] = "info"
        dae = {}
        for side, ns, cfg in (("a", nsA, cfg_a), ("b", nsB, cfg_b)):
            fo = open(logs[side], "w")
            p = subprocess.Popen(ns_cmd(ns, "rosenpass", "exchange-config", cfg),
                                 stdout=fo, stderr=subprocess.STDOUT, env=env)
            procs.append(p)
            dae[side] = p
        say("started daemons a=%d b=%d mode=%s delay=%.2f loss=%.3f beta=%.1f seed=%d"
            % (dae["a"].pid, dae["b"].pid, args.mode, args.delay, args.loss,
               args.beta, args.seed))
        time.sleep(0.5)
        for s, p in dae.items():
            if p.poll() is not None:
                raise RuntimeError("daemon %s exited at startup rc=%s" % (s, p.returncode))

        def wait_shared(timeout):
            dl = now() + timeout
            while now() < dl:
                with shared["lock"]:
                    fa, fb = shared["fp_a"], shared["fp_b"]
                if fa != "none" and fa == fb:
                    return True
                time.sleep(0.2)
            return False

        def wait_events(side, kind, count, timeout):
            dl = now() + timeout
            while now() < dl:
                with shared["lock"]:
                    evs = shared[kind][side]
                    if len(evs) >= count:
                        return evs[:count]
                time.sleep(0.1)
            with shared["lock"]:
                return shared[kind][side]

        if not args.single_initiator:
            if not wait_shared(20):
                raise RuntimeError("no shared OSK for startup stagger release")
            with open(stagger_control, "w") as f:
                f.write("%.6f\n" % now())
            say("startup stagger released after first shared OSK at %.3f" % now())

        _l1, _l5, _l15, _st = read_load()
        meta = {"instance": i, "mode": args.mode, "out": out,
                "load_start": {"load1": _l1, "load5": _l5, "load15": _l15,
                               "steal_ticks": _st},
                "argv": sys.argv, "seed": args.seed, "delay": args.delay,
                "loss": args.loss, "beta": args.beta,
                "dropfirst": args.dropfirst,
                "t_start": t_start,
                "namespaces": [nsA, nsB, nsR],
                "underlay": {"A": ip_a, "B": ip_b, "R_a": ip_ra, "R_b": ip_rb},
                "tunnel": {"A": tun_a, "B": tun_b},
                "daemon_verbosity": "Verbose", "rust_log": "info",
                "config": ("single-initiator (B has no endpoint) via relay"
                           if args.single_initiator else
                           "two-sided (both endpoints; startup stagger via relay)")}

        if args.mode == "clean":
            evs = wait_events("b", "exchanges", 1, 20)
            if len(evs) < 1:
                raise RuntimeError("no initial Exchange event")
            t0 = evs[0]
            meta["t_cycle_start"] = t0
            say("cycle start (B exchanged #1) at %.3f" % t0)
            evs = wait_events("b", "exchanges", args.cycles, 260)
            if len(evs) < args.cycles:
                raise RuntimeError("did not observe %d completions" % args.cycles)
            meta["t_cycle_end"] = evs[args.cycles - 1]
            time.sleep(1.5)
            say("cycle end (B exchanged #%d) at %.3f" % (args.cycles, evs[args.cycles - 1]))
        elif args.mode == "targeted":
            ok = wait_shared(15)
            if not ok:
                say("WARN: shared PSK not observed within 15 s")
            time.sleep(1.5)
            meta["t_done"] = now()
        else:  # indep / burst
            if not wait_shared(20):
                raise RuntimeError("no clean baseline shared PSK before loss")
            t_base = now()
            # write control file to activate loss
            with open(control, "w") as f:
                f.write("%.6f\n" % now())
            t_loss = now()
            meta["t_baseline"] = t_base
            meta["t_loss_start_requested"] = t_loss
            say("baseline shared; loss activated at %.3f; running %.1f s"
                % (t_loss, args.run_seconds))
            dl = t_loss + args.run_seconds
            while now() < dl:
                stop_evt.wait(min(5.0, max(0.1, dl - now())))
            meta["t_end"] = now()
            time.sleep(0.5)

        # final snapshot
        _l1, _l5, _l15, _st = read_load()
        meta["load_end"] = {"load1": _l1, "load5": _l5, "load15": _l15,
                            "steal_ticks": _st}
        try:
            load_f.flush()
            load_f.close()
        except Exception:
            pass
        with shared["lock"]:
            meta["final_psk_fp"] = [shared["fp_a"], shared["fp_b"]]
            meta["b_exchanges"] = shared["exchanges"]["b"]
            meta["a_exchanges"] = shared["exchanges"]["a"]
            meta["a_erases"] = shared["erases"]["a"]
            meta["b_erases"] = shared["erases"]["b"]
        say("exchanges: A=%d B=%d ; erases: A=%d B=%d"
            % (len(meta["a_exchanges"]), len(meta["b_exchanges"]),
               len(meta["a_erases"]), len(meta["b_erases"])))
    except Exception as e:
        say("ERROR: %s" % e)
        with open(os.path.join(out, "meta.json"), "w") as f:
            json.dump({"error": str(e)}, f, indent=1)
        return 1
    finally:
        stop_evt.set()
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass
        time.sleep(0.3)
        for p in procs:
            try:
                if p.poll() is None:
                    p.kill()
            except Exception:
                pass
        if relay_proc is not None:
            try:
                relay_proc.terminate()
                relay_proc.wait(timeout=2)
            except Exception:
                try:
                    relay_proc.kill()
                except Exception:
                    pass
        for ns in (nsA, nsB, nsR):
            sh(["ip", "netns", "del", ns], check=False)
        try:
            logf.close()
        except Exception:
            pass
        # make outputs readable for collection (no keys are copied)
        for fn in os.listdir(out):
            p = os.path.join(out, fn)
            if os.path.isfile(p):
                try:
                    os.chmod(p, 0o644)
                except Exception:
                    pass
        # remove ephemeral key directory
        try:
            if os.path.isdir(work):
                shutil.rmtree(work)
        except Exception:
            pass
    # write meta outside try
    try:
        with open(os.path.join(out, "meta.json"), "w") as f:
            json.dump(meta, f, indent=1)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
