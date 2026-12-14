#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Trace tests for the handshake machine in sim_v3.py.

WHY THIS EXISTS
    Review 3 found that the simulation's retransmission machine did not match
    protocol.rs: it gave all three messages a timer, while the source stores
    only InitHello (L740) and InitConf (L811-812) and generates RespHello on
    demand.  Fixing the numbers without fixing the machine would have made
    wrong numbers look better, so the machine is now driven by a scripted
    channel here and the transmission sequence is asserted at each loss
    position.

    The oracle is the pair of store_msg_for_retransmission call sites, read
    from the pinned source.  This test does not execute the Rust; what it
    checks is that the script implements the machine those two call sites
    imply, which is a weaker and a checkable claim.

WHAT IS ASSERTED (source semantics)
    A1  A RespHello is never transmitted twice in a row: recovery from a lost
        reply goes through another InitHello.
    A2  Every RespHello is transmitted at the same instant as the InitHello
        that caused it (zero-latency model: the reply is generated in the
        receive path).
    A3  No InitHello is transmitted after the first InitConf: storing InitConf
        replaces the stored message.
    A4  The first InitConf retransmission falls in [0.25, 0.5) s, i.e. the
        backoff index restarts at zero even when the first phase took tens of
        seconds.
    A5  A lost RespHello does not reset the InitHello index: the next
        InitHello delay is in the n=1 band [0.5, 1.0) s, not [0.25, 0.5).

WHAT IS ASSERTED (negative control)
    The same scripts, run with the per-message semantics that the previous
    revision used, must violate A1/A2/A5.  A test that passes on both models
    would be decoration, so the discriminating power is itself checked.

Usage: python test_semantics.py        (exit 0 = all assertions hold)
"""

import sys
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import sim_v3 as S  # noqa: E402

RT_BEGIN = S.RT_DELAY_BEGIN          # 0.5
RT_JIT = S.RT_DELAY_JITTER           # 0.5
RT_GROWTH = S.RT_DELAY_GROWTH        # 2.0

PAD = [True] * 8                     # enough deliveries for any script below


def run(script, semantics="src"):
    """One handshake at t=120 with the given delivery pattern."""
    trace = []
    cfg = {
        "loss": 0.0,                     # unused: the script decides delivery
        "channel": "independent",
        "script": list(script) + PAD,
        "semantics": semantics,
        "burst": S.BURST_MEAN_S,
        "run_seconds": 130.0,            # stop just after the first handshake
        "hard_end": 200.0,
        "start_negotiated": True,
        "crash_rate": 0.0,
        "crash_mode": None,
        "block": None,
        "reachable_at": None,
        "collect_cycles": True,
        "trace": trace,
    }
    import random
    S.simulate_pair(cfg, random.Random(1))
    return trace


def gap_text(trace):
    """Gaps between consecutive transmissions, grouped by message name."""
    out = []
    for nm in ("InitHello", "RespHello", "InitConf"):
        t = times(trace, nm)
        if len(t) > 1:
            out.append("%s %s" % (nm, ["%.2f" % (b - a)
                                       for a, b in zip(t, t[1:])]))
    return "; ".join(out) if out else "(none)"


def names(trace):
    return [t[1] for t in trace]


def times(trace, name):
    return [t[0] for t in trace if t[1] == name]


def band(n):
    """[lo, hi) for retransmission index n, before jitter."""
    base = RT_BEGIN * (RT_GROWTH ** min(n, S.RT_N_CAP))
    return base * RT_JIT, base * RT_JIT * 2.0


def a1_no_repeated_resphello(tr):
    n = names(tr)
    return all(not (n[i] == "RespHello" and n[i + 1] == "RespHello")
               for i in range(len(n) - 1))


def a2_resphello_immediate(tr):
    """Each RespHello sits at the timestamp of the preceding InitHello."""
    last_init = None
    for t, name, ok in tr:
        if name == "InitHello":
            last_init = t if ok else None
        elif name == "RespHello":
            if last_init is None or abs(t - last_init) > 1e-9:
                return False
    return True


def a3_no_inithello_after_initconf(tr):
    seen = False
    for _, name, _ in tr:
        if name == "InitConf":
            seen = True
        elif name == "InitHello" and seen:
            return False
    return True


def a4_first_initconf_delay(tr):
    t = times(tr, "InitConf")
    if len(t) < 2:
        return True
    d = t[1] - t[0]
    lo, hi = band(0)
    return lo - 1e-9 <= d < hi + 1e-9


def a5_index_not_reset_by_lost_resphello(tr):
    """The index advances once per InitHello transmission, so the *second*
    gap is in the n=1 band.  A machine that restarted the index whenever a
    reply was lost would put it in the n=0 band again."""
    t = times(tr, "InitHello")
    if len(t) < 3:
        return True
    d = t[2] - t[1]
    lo, hi = band(1)
    return lo - 1e-9 <= d < hi + 1e-9


INVARIANTS = [
    ("A1 no repeated RespHello", a1_no_repeated_resphello),
    ("A2 RespHello immediate", a2_resphello_immediate),
    ("A3 no InitHello after InitConf", a3_no_inithello_after_initconf),
    ("A4 InitConf delay in n=0 band", a4_first_initconf_delay),
    ("A5 lost RespHello keeps index", a5_index_not_reset_by_lost_resphello),
]

# (label, script, which invariants the script is meant to exercise)
CASES = [
    ("nothing lost", [True, True, True], {"A1", "A2", "A3", "A4"}),
    ("InitHello #1 lost", [False, True, True, True],
     {"A1", "A2", "A3", "A4"}),
    ("RespHello #1 lost", [True, False, True, True, True],
     {"A1", "A2", "A5"}),
    ("RespHello #1-#3 lost", [True, False, True, False, True, False,
                              True, True, True],
     {"A1", "A2", "A5"}),
    ("InitConf #1 lost", [True, True, False, True],
     {"A1", "A3", "A4"}),
    ("InitConf #1-#4 lost", [True, True, False, False, False, False, True],
     {"A1", "A3", "A4"}),
    ("RespHello lost, then InitConf lost", [True, False, True, True, False, True],
     {"A1", "A2", "A3", "A4", "A5"}),
    # a first phase that runs most of the 60 s window, then an InitConf loss:
    # the InitConf index must still restart at zero
    ("8 replies lost (long first phase)",
     [True, False] * 8 + [True, True, False, True],
     {"A1", "A4"}),
]


def main():
    fails = 0
    print("source semantics (sim_v3.py, semantics='src')")
    print("%-38s %-6s %s" % ("case", "result", "transmission sequence"))
    for label, script, _ in CASES:
        tr = run(script, "src")
        bad = [nm for nm, fn in INVARIANTS if not fn(tr)]
        ok = not bad
        fails += 0 if ok else 1
        print("%-38s %-6s %s" % (label, "ok" if ok else "FAIL",
                                 " ".join(names(tr))))
        print("    gaps: %s" % gap_text(tr))
        if bad:
            print("    violated: %s" % ", ".join(bad))

    # --- the same cases under the per-message semantics: must fail ----------
    print("\nnegative control: per-message semantics (semantics='perstage')")
    violated_total = 0
    for label, script, _ in CASES:
        tr = run(script, "perstage")
        bad = [nm for nm, fn in INVARIANTS if not fn(tr)]
        violated_total += len(bad)
        print("%-38s %-6s %s" % (label, "differs" if bad else "SAME",
                                 " ".join(names(tr))))
        if bad:
            print("    violated: %s" % ", ".join(bad))
    if violated_total == 0:
        print("\nFAIL: the per-message arm satisfies every invariant, so these "
              "tests cannot tell the two machines apart")
        fails += 1

    print("\n%d case(s) failed" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
