#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E8: daemon restart and the sessionless state, on the real Rosenpass binary.

Two scenarios, both in the same three-namespace topology as E7 (WireGuard on
a direct veth; Rosenpass UDP/9999 through a logging userspace relay), with the
two-sided configuration (both peers have an endpoint):

  a  both-restart + blocked control port:
     establish a shared OSK, SIGKILL both daemons, immediately restart both
     (fresh processes, no session, old OSK still in the kernel), and keep the
     relay dropping every Rosenpass datagram for --block-seconds (default
     480 s).  Observe that both daemons run, the tunnel forwards, the old
     shared OSK is unchanged and older than 180 s, and the default-verbosity
     daemon logs stay 0 bytes.  Then release the relay and observe how the
     two sessionless peers converge (first new shared OSK, mismatches,
     simultaneous-initiation outcome).

  b  single restart, peer without a session:
     establish a shared OSK, stop both daemons, restart only A.  A has no
     session and no die_at timer; B is dead.  Observe for --observe-seconds
     (default 480 s) that A stays alive, the old shared OSK is not erased
     (fingerprints unchanged), the tunnel still forwards, and A's daemon log
     stays 0 bytes.

The relay is the same program as E7 (e7_loss_relay.py --relay --mode block),
so packet decisions are logged in packets.csv and the block is released by
creating the block-control file.

Outputs in --out DIR:
  packets.csv, relay.log, relay_meta.json   (relay child)
  monitor.csv   t,phase,fp_a,fp_b,hs_a,hs_b,alive_a,alive_b
  ping.csv      t,phase,a2b,b2a
  load.csv      t,load1,load5,load15,steal_ticks
  events.csv    t,event,detail
  a.daemon.log / b.daemon.log
  run.log, meta.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=["a", "b"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--instance", type=int, default=0)
    ap.add_argument("--delay", type=float, default=0.5)
    ap.add_argument("--block-seconds", type=float, default=480.0)
    ap.add_argument("--post-seconds", type=float, default=300.0)
    ap.add_argument("--observe-seconds", type=float, default=480.0)
    ap.add_argument("--poll", type=float, default=0.25)
    ap.add_argument("--ping-interval", type=float, default=2.0)
    ap.add_argument("--seed", type=int, default=20261218)
    args = ap.parse_args()

    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    i = args.instance
    nsA, nsB, nsR = "e8%da" % i, "e8%db" % i, "e8%dr" % i
    v_ar, v_ra = "e8%dar" % i, "e8%dra" % i
    v_br, v_rb = "e8%dbr" % i, "e8%drb" % i
    v_ab, v_ba = "e8%dab" % i, "e8%dba" % i
    oct2 = 200 + i
    ip_a, ip_ra = "10.%d.0.1" % oct2, "10.%d.0.2" % oct2
    ip_b, ip_rb = "10.%d.1.1" % oct2, "10.%d.1.2" % oct2
    ip_ab_a, ip_ab_b = "10.%d.2.1" % oct2, "10.%d.2.2" % oct2
    tun_a, tun_b = "10.%d.3.1" % oct2, "10.%d.3.2" % oct2
    wg_port_a, wg_port_b = "53101", "53102"

    logf = open(os.path.join(out, "run.log"), "w", buffering=1)

    def say(msg):
        line = "%.3f %s" % (now(), msg)
        logf.write(line + "\n")
        print(line, flush=True)

    ev_f = open(os.path.join(out, "events.csv"), "w", newline="", buffering=1)
    ev_w = csv.writer(ev_f)
    ev_w.writerow(["t", "event", "detail"])

    def event(name, detail=""):
        ev_w.writerow(["%.6f" % now(), name, detail])
        say("EVENT %s %s" % (name, detail))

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
    t_start = now()
    meta = {"scenario": args.scenario, "instance": i, "out": out,
            "argv": sys.argv, "t_start": t_start, "delay": args.delay,
            "block_seconds": args.block_seconds,
            "post_seconds": args.post_seconds,
            "observe_seconds": args.observe_seconds,
            "daemon_verbosity": "Quiet (default; no outfile)",
            "config": "two-sided (both endpoints; startup stagger via relay)",
            "namespaces": [nsA, nsB, nsR]}
    dae = {"a": None, "b": None}
    dae_log_fh = {"a": None, "b": None}
    shared = {"fp_a": "", "fp_b": "", "hs_a": "", "hs_b": "",
              "phase": "init", "lock": threading.Lock()}
    phase = {"value": "init"}

    try:
        # ---- cleanup ----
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
        for ns, dev in ((nsA, v_ar), (nsA, v_ab), (nsB, v_br), (nsB, v_ba),
                        (nsR, v_ra), (nsR, v_rb)):
            sh(["ip", "-n", ns, "link", "set", dev, "up"])
        sh(["ip", "-n", nsA, "route", "add", "default", "via", ip_ra])
        sh(["ip", "-n", nsB, "route", "add", "default", "via", ip_rb])
        sh(["ip", "netns", "exec", nsR, "sysctl", "-qw",
            "net.ipv4.conf.all.rp_filter=0"])
        sh(["ip", "netns", "exec", nsR, "sysctl", "-qw",
            "net.ipv4.conf.default.rp_filter=0"])

        # ---- WireGuard ----
        for ns, tun, priv, pub, listen, ep_ip, ep_port, allowed_ip in (
                (nsA, tun_a, "a.wg.sec", pub_b, wg_port_a, ip_ab_b, wg_port_b, tun_b),
                (nsB, tun_b, "b.wg.sec", pub_a, wg_port_b, ip_ab_a, wg_port_a, tun_a)):
            sh(["ip", "-n", ns, "link", "add", "wg0", "type", "wireguard"])
            sh(["ip", "-n", ns, "addr", "add", tun + "/32", "dev", "wg0"])
            allowed = allowed_ip + "/32"
            sh(ns_cmd(ns, "wg", "set", "wg0",
                      "private-key", os.path.join(wd, priv),
                      "listen-port", listen,
                      "peer", pub, "allowed-ips", allowed,
                      "endpoint", ep_ip + ":" + ep_port,
                      "persistent-keepalive", "5"))
            sh(["ip", "-n", ns, "link", "set", "wg0", "up"])
        sh(["ip", "-n", nsA, "route", "add", tun_b + "/32", "dev", "wg0"])
        sh(["ip", "-n", nsB, "route", "add", tun_a + "/32", "dev", "wg0"])

        # ---- Rosenpass configs: two-sided, default Quiet, no outfile ----
        cfg_a = os.path.join(work, "a.toml")
        cfg_b = os.path.join(work, "b.toml")
        with open(cfg_a, "w") as f:
            f.write(f'''public_key = "{os.path.join(wd, "a.rp.pub")}"
secret_key = "{os.path.join(wd, "a.rp.sec")}"
listen = ["{ip_a}:{RP_PORT}"]
verbosity = "Quiet"

[[peers]]
public_key = "{os.path.join(wd, "b.rp.pub")}"
endpoint = "{ip_rb}:{RP_PORT}"
device = "wg0"
peer = "{pub_b}"
''')
        with open(cfg_b, "w") as f:
            f.write(f'''public_key = "{os.path.join(wd, "b.rp.pub")}"
secret_key = "{os.path.join(wd, "b.rp.sec")}"
listen = ["{ip_b}:{RP_PORT}"]
verbosity = "Quiet"

[[peers]]
public_key = "{os.path.join(wd, "a.rp.pub")}"
endpoint = "{ip_ra}:{RP_PORT}"
device = "wg0"
peer = "{pub_a}"
''')
        os.chmod(cfg_a, 0o600)
        os.chmod(cfg_b, 0o600)

        # ---- relay (block-capable) ----
        block_go = os.path.join(work, "block_go")
        stagger_go = os.path.join(work, "stagger_go")
        with open(block_go, "w") as f:
            f.write("forward\n")            # baseline is unblocked
        relay_py = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "e7_loss_relay.py")
        total_seconds = (args.block_seconds + args.post_seconds
                         if args.scenario == "a" else args.observe_seconds)
        relay_log = open(os.path.join(out, "relay.stdout.log"), "w")
        relay_cmd = ["ip", "netns", "exec", nsR, sys.executable, "-u",
                     relay_py, "--relay", "--out", out, "--mode", "block",
                     "--delay", str(args.delay), "--loss", "0", "--beta", "80",
                     "--seed", str(args.seed),
                     "--sock-a", ip_ra, "--sock-b", ip_rb,
                     "--dst-a", ip_a, "--dst-b", ip_b,
                     "--block-control", block_go,
                     "--stagger-control", stagger_go,
                     "--relay-seconds", str(total_seconds + 120)]
        relay_proc = subprocess.Popen(relay_cmd, stdout=relay_log,
                                      stderr=subprocess.STDOUT)
        time.sleep(0.3)
        if relay_proc.poll() is not None:
            raise RuntimeError("relay exited early: see relay.stdout.log")

        # ---- helpers ----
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
            fp = "none" if raw in ZERO_RAW else fp_of(raw)
            return fp, hs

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

        logs = {"a": os.path.join(out, "a.daemon.log"),
                "b": os.path.join(out, "b.daemon.log")}

        def start_daemon(side):
            ns, cfg = (nsA, cfg_a) if side == "a" else (nsB, cfg_b)
            env = os.environ.copy()
            env.pop("RUST_LOG", None)
            if dae_log_fh[side] is not None:
                try:
                    dae_log_fh[side].close()
                except Exception:
                    pass
            fo = open(logs[side], "w")
            dae_log_fh[side] = fo
            p = subprocess.Popen(ns_cmd(ns, "rosenpass", "exchange-config", cfg),
                                 stdout=fo, stderr=subprocess.STDOUT, env=env)
            dae[side] = p
            return p

        def kill_daemon(side):
            p = dae[side]
            if p is None:
                return
            try:
                p.kill()
            except Exception:
                pass
            try:
                p.wait(timeout=3)
            except Exception:
                pass

        def log_size(side):
            try:
                return os.path.getsize(logs[side])
            except OSError:
                return -1

        # ---- monitor + ping + load threads ----
        mon_f = open(os.path.join(out, "monitor.csv"), "w", newline="", buffering=1)
        mon_w = csv.writer(mon_f)
        mon_w.writerow(["t", "phase", "fp_a", "fp_b", "hs_a", "hs_b",
                        "alive_a", "alive_b"])
        ping_f = open(os.path.join(out, "ping.csv"), "w", newline="", buffering=1)
        ping_w = csv.writer(ping_f)
        ping_w.writerow(["t", "phase", "a2b", "b2a"])
        load_f = open(os.path.join(out, "load.csv"), "w", newline="", buffering=1)
        load_w = csv.writer(load_f)
        load_w.writerow(["t", "load1", "load5", "load15", "steal_ticks"])

        def monitor():
            while not stop_evt.is_set():
                t = now()
                try:
                    fa, ha = read_wg(nsA)
                    fb, hb = read_wg(nsB)
                except Exception:
                    fa = fb = ha = hb = ""
                alive_a = int(dae["a"] is not None and dae["a"].poll() is None)
                alive_b = int(dae["b"] is not None and dae["b"].poll() is None)
                with shared["lock"]:
                    shared["fp_a"], shared["fp_b"] = fa, fb
                    shared["hs_a"], shared["hs_b"] = ha, hb
                mon_w.writerow(["%.6f" % t, phase["value"], fa, fb, ha, hb,
                                alive_a, alive_b])
                stop_evt.wait(args.poll)

        def pinger():
            while not stop_evt.is_set():
                t = now()
                pa = subprocess.run(ns_cmd(nsA, "ping", "-c", "1", "-W", "1", tun_b),
                                    capture_output=True, timeout=3)
                pb = subprocess.run(ns_cmd(nsB, "ping", "-c", "1", "-W", "1", tun_a),
                                    capture_output=True, timeout=3)
                ping_w.writerow(["%.6f" % t, phase["value"],
                                 int(pa.returncode == 0), int(pb.returncode == 0)])
                stop_evt.wait(args.ping_interval)

        def load_mon():
            while not stop_evt.is_set():
                l1, l5, l15, st = read_load()
                load_w.writerow(["%.3f" % now(), l1, l5, l15, st])
                stop_evt.wait(5.0)

        threading.Thread(target=monitor, daemon=True).start()
        threading.Thread(target=pinger, daemon=True).start()
        threading.Thread(target=load_mon, daemon=True).start()

        def wait_shared(timeout):
            dl = now() + timeout
            while now() < dl:
                with shared["lock"]:
                    fa, fb = shared["fp_a"], shared["fp_b"]
                if fa != "none" and fa == fb:
                    return True
                time.sleep(0.1)
            return False

        # ---- baseline ----
        phase["value"] = "baseline"
        start_daemon("a")
        time.sleep(0.2)
        start_daemon("b")
        time.sleep(0.5)
        if dae["a"].poll() is not None or dae["b"].poll() is not None:
            raise RuntimeError("daemon exited at startup")
        if not wait_shared(20):
            raise RuntimeError("no shared OSK baseline within 20 s")
        with open(stagger_go, "w") as f:
            f.write("go\n")
        # wait for tunnel ping both ways
        t_dl = now() + 15
        p_ok = False
        while now() < t_dl:
            pa = subprocess.run(ns_cmd(nsA, "ping", "-c", "1", "-W", "1", tun_b),
                                capture_output=True, timeout=3)
            pb = subprocess.run(ns_cmd(nsB, "ping", "-c", "1", "-W", "1", tun_a),
                                capture_output=True, timeout=3)
            if pa.returncode == 0 and pb.returncode == 0:
                p_ok = True
                break
            time.sleep(0.3)
        with shared["lock"]:
            fp_base_a, fp_base_b = shared["fp_a"], shared["fp_b"]
        meta["t_base"] = now()
        meta["fp_base"] = fp_base_a
        meta["baseline_ping_ok"] = p_ok
        event("baseline", "fp=%s ping_ok=%s" % (fp_base_a, p_ok))
        if not p_ok:
            dbg = []
            for ns in (nsA, nsB):
                dbg.append("== %s wg show ==\n%s" % (ns, sh(ns_cmd(ns, "wg", "show", "wg0"), check=False).stdout))
                dbg.append("== %s route ==\n%s" % (ns, sh(ns_cmd(ns, "ip", "route"), check=False).stdout))
            pa = subprocess.run(ns_cmd(nsA, "ping", "-c", "1", "-W", "2", tun_b),
                                capture_output=True, text=True, timeout=4)
            dbg.append("ping: %s %s" % (pa.stdout, pa.stderr))
            open(os.path.join(out, "debug.txt"), "w").write("\n".join(dbg))
            raise RuntimeError("baseline tunnel did not forward")

        if args.scenario == "a":
            # ---- stop both, block control port, restart both ----
            phase["value"] = "restart"
            t_kill = now()
            kill_daemon("a")
            kill_daemon("b")
            os.remove(block_go)            # relay now drops every RP datagram
            time.sleep(0.2)
            start_daemon("a")
            start_daemon("b")
            t_restart = now()
            meta["t_kill"] = t_kill
            meta["t_restart"] = t_restart
            meta["fp_at_restart"] = fp_base_a
            event("restarted_blocked", "both daemons restarted; relay blocks RP")
            phase["value"] = "blocked"
            dl = t_restart + args.block_seconds
            while now() < dl:
                stop_evt.wait(min(1.0, max(0.05, dl - now())))
            with shared["lock"]:
                fa, fb = shared["fp_a"], shared["fp_b"]
            meta["block_end_fp"] = [fa, fb]
            meta["log_bytes_block"] = [log_size("a"), log_size("b")]
            meta["t_block_end"] = now()
            event("block_end", "fp_a=%s fp_b=%s log_bytes=%s/%s"
                  % (fa, fb, log_size("a"), log_size("b")))
            # release the block
            with open(block_go, "w") as f:
                f.write("forward\n")
            t_release = now()
            meta["t_release"] = t_release
            phase["value"] = "released"
            event("released", "relay forwards RP again")
            dl = t_release + args.post_seconds
            while now() < dl:
                stop_evt.wait(min(1.0, max(0.05, dl - now())))
            meta["t_end"] = now()
        else:
            # ---- single restart: B stops, A is killed and restarted alone ----
            phase["value"] = "restart"
            t_kill = now()
            kill_daemon("b")
            kill_daemon("a")
            time.sleep(0.2)
            start_daemon("a")
            t_restart = now()
            meta["t_kill"] = t_kill
            meta["t_restart"] = t_restart
            meta["fp_at_restart"] = fp_base_a
            event("single_restart", "B dead; A restarted alone (sessionless)")
            phase["value"] = "sessionless"
            dl = t_restart + args.observe_seconds
            while now() < dl:
                stop_evt.wait(min(1.0, max(0.05, dl - now())))
            with shared["lock"]:
                fa, fb = shared["fp_a"], shared["fp_b"]
            meta["observe_end_fp"] = [fa, fb]
            meta["log_bytes_end"] = [log_size("a"), log_size("b")]
            meta["t_end"] = now()
            event("observe_end", "fp_a=%s fp_b=%s log_bytes_a=%s"
                  % (fa, fb, log_size("a")))

        # final snapshot
        with shared["lock"]:
            meta["final_fp"] = [shared["fp_a"], shared["fp_b"]]
            meta["final_hs"] = [shared["hs_a"], shared["hs_b"]]
        meta["alive_end"] = [int(dae["a"] is not None and dae["a"].poll() is None),
                             int(dae["b"] is not None and dae["b"].poll() is None)]
        meta["log_bytes_end_final"] = [log_size("a"), log_size("b")]
        _l1, _l5, _l15, _st = read_load()
        meta["load_end"] = {"load1": _l1, "load5": _l5, "load15": _l15,
                            "steal_ticks": _st}
        say("end: fp=%s alive=%s log_bytes=%s"
            % (meta["final_fp"], meta["alive_end"], meta["log_bytes_end_final"]))
    except Exception as e:
        say("ERROR: %s" % e)
        meta["error"] = str(e)
    finally:
        stop_evt.set()
        for side in ("a", "b"):
            try:
                if dae[side] is not None:
                    dae[side].kill()
            except Exception:
                pass
        time.sleep(0.2)
        for side in ("a", "b"):
            if dae_log_fh[side] is not None:
                try:
                    dae_log_fh[side].close()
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
        for fn in os.listdir(out):
            p = os.path.join(out, fn)
            if os.path.isfile(p):
                try:
                    os.chmod(p, 0o644)
                except Exception:
                    pass
        try:
            if os.path.isdir(work):
                shutil.rmtree(work)
        except Exception:
            pass
        try:
            with open(os.path.join(out, "meta.json"), "w") as f:
                json.dump(meta, f, indent=1)
        except Exception:
            pass
    return 1 if meta.get("error") else 0


if __name__ == "__main__":
    sys.exit(main())
