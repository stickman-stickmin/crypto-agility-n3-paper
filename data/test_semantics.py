#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""test_semantics.py -- scripted loss-trajectory tests for rp_model.py (v4).

Each case runs the two-peer state machine with one-way latency L=0 and a
scripted channel that drops specific transmissions (or transmissions in a time
range), then asserts the exact transmission sequence and the resulting
PSK/session state.  L=0 isolates the message-level state machine; the default
L=0.5 s only adds the spurious early retry (which is tested separately in
sim_v4.py's p=0 cell and the latency sensitivity).

Exit 0 on success, nonzero on failure; prints PASS/FAIL per case.

Coverage:
  1  all delivered
  2  InitHello #1 lost
  3  RespHello #1 lost: next initiator tx is InitHello, backoff index continues,
     responder never retransmits RespHello on its own timer
  4  RespHello #1-#3 lost (same, deeper; InitHello retry indices 0,1,2,3)
  5  InitConf #1 lost (InitConf retry index restarts at 0 after RespHello)
  6  InitConf lost until handshake death (hs dies at 300, erasures, new hs)
  7  EmptyData #1 lost (InitConf retransmit -> duplicate InitConf re-ack only,
     OSK written exactly once per peer)
  8  EmptyData #1-#2 lost (two duplicate acks, still one OSK write per peer)
  9  mixed InitHello+RespHello+InitConf #1 lost
 10  paired crash: shared downtime draw, n_crashes counted once, frozen==one_stopped
"""

import sys

from rp_model import (PairSimulation, analyze_timeline, make_rngs,
                      A_SIDE, B_SIDE)

RESULTS = []


class ScriptedChannel:
    """Channel with scripted drops; records the send sequence."""

    def __init__(self, drop=None, drop_ranges=None):
        self.drop = set(drop or [])            # {(msg_type, occurrence_no)}
        self.drop_ranges = list(drop_ranges or [])  # [(msg_type, lo, hi)]
        self.counts = {}
        self.sequence = []

    def allow(self, t, msg_type=None, hs_id=None):
        n = self.counts.get(msg_type, 0) + 1
        self.counts[msg_type] = n
        self.sequence.append((t, msg_type, n))
        if (msg_type, n) in self.drop:
            return False
        for (mt, lo, hi) in self.drop_ranges:
            if mt == msg_type and lo <= t < hi:
                return False
        return True


def run_case(name, run_seconds=142.0, L=0.0, **overrides):
    ch = overrides.pop("channel", ScriptedChannel())
    cfg = {"scenario": "b", "run_seconds": run_seconds, "latency": L,
           "start_negotiated": True, "arm": "src", "channel": "independent",
           "loss": 0.0, "crash_rate": 0.0, "write_delay_max": 0.0,
           "write_fail_prob": 0.0, "channel_obj": ch}
    cfg.update(overrides)
    sim = PairSimulation(cfg, make_rngs("test|" + name))
    rp = sim.run()
    return rp, ch


def msgs(rp, msg_type=None, side=None):
    out = rp["tx_log"]
    if msg_type is not None:
        out = [m for m in out if m["msg_type"] == msg_type]
    if side is not None:
        out = [m for m in out if m["side"] == side]
    return out


def check(case, cond, detail=""):
    if cond:
        RESULTS.append((case, True, detail))
    else:
        RESULTS.append((case, False, detail))
    print("%s  %-46s %s" % ("PASS" if cond else "FAIL", case, detail))


def case_all_delivered():
    c = "all-delivered (p=0, L=0): exact 4 messages"
    ch = ScriptedChannel()
    rp, _ = run_case("all", run_seconds=130.0, channel=ch)
    types = [m["msg_type"] for m in rp["tx_log"]]
    check(c, types == ["InitHello", "RespHello", "InitConf", "EmptyData"],
          "types=%s" % types)
    check(c + " [all delivered]", all(m["delivered"] for m in rp["tx_log"]))
    hi = rp["tx_log"][0]
    check(c + " [initiator tx]", hi["side"] == B_SIDE,
          "initiator=%s (B retires first at 120)" % ("B" if hi["side"] == 1 else "A"))
    check(c + " [times all 120]", all(abs(m["t"] - 120.0) < 1e-9
                                      for m in rp["tx_log"]))
    check(c + " [retry indices]",
          [m["retry_index"] for m in rp["tx_log"]] == [None, None, None, None]
          and [m["next_retry_index"] for m in rp["tx_log"]] == [0, None, 0, None],
          "retry=%s next=%s" % ([m["retry_index"] for m in rp["tx_log"]],
                                [m["next_retry_index"] for m in rp["tx_log"]]))
    check(c + " [1 completion at 120]",
          len(rp["completions"]) == 1
          and abs(rp["completions"][0]["t"] - 120.0) < 1e-9)
    check(c + " [no erasures]", len(rp["erasure_events"]) == 0)
    check(c + " [2 OSK writes, one per peer]",
          rp["psk_writes"] == 2 and rp["psk_writes_osk"] == 2
          and rp["psk_writes_erased"] == 0)
    osk = rp["completions"][0]["osk_id"]
    check(c + " [both peers agree on new OSK]",
          rp["psk_hist"][A_SIDE][-1][1] == osk
          and rp["psk_hist"][B_SIDE][-1][1] == osk)


def case_init_hello_1_lost():
    c = "InitHello #1 lost"
    ch = ScriptedChannel(drop={("InitHello", 1)})
    rp, _ = run_case("ih1", channel=ch)
    ih = msgs(rp, "InitHello")
    check(c, len(ih) == 2, "InitHello sends=%d" % len(ih))
    check(c + " [backoff indices]",
          [m["retry_index"] for m in ih] == [None, 0]
          and [m["next_retry_index"] for m in ih] == [0, 1],
          "retry=%s next=%s" % ([m["retry_index"] for m in ih],
                                [m["next_retry_index"] for m in ih]))
    check(c + " [first lost, second delivered]",
          ih[0]["delivered"] is False and ih[1]["delivered"] is True)
    check(c + " [one RespHello/InitConf/EmptyData]",
          len(msgs(rp, "RespHello")) == 1 and len(msgs(rp, "InitConf")) == 1
          and len(msgs(rp, "EmptyData")) == 1)
    check(c + " [completion at retry time]",
          len(rp["completions"]) == 1
          and abs(rp["completions"][0]["t"] - ih[1]["t"]) < 1e-9,
          "t_comp=%.4f t_retry=%.4f" % (rp["completions"][0]["t"], ih[1]["t"]))


def case_resp_hello_1_lost():
    c = "RespHello #1 lost: recovered by InitHello retry"
    ch = ScriptedChannel(drop={("RespHello", 1)})
    rp, _ = run_case("rh1", channel=ch)
    ih = msgs(rp, "InitHello")
    rh = msgs(rp, "RespHello")
    check(c + " [InitHello sends=2 with continuing index]",
          len(ih) == 2
          and [m["retry_index"] for m in ih] == [None, 0]
          and [m["next_retry_index"] for m in ih] == [0, 1]
          and [m["delivered"] for m in ih] == [True, True],
          "retry=%s next=%s" % ([m["retry_index"] for m in ih],
                                [m["next_retry_index"] for m in ih]))
    check(c + " [initiator sends InitHello, not RespHello, after loss]",
          ih[1]["side"] == ih[0]["side"] and ih[1]["side"] == B_SIDE,
          "initiator side=%s" % ih[1]["side"])
    check(c + " [responder sends 2 fresh RespHellos, one per InitHello]",
          len(rh) == 2 and all(m["side"] == A_SIDE for m in rh)
          and [m["delivered"] for m in rh] == [False, True],
          "resp sends=%d" % len(rh))
    check(c + " [responder never retransmits RespHello on its own timer]",
          sorted(m["t"] for m in rh) == sorted(m["t"] for m in ih),
          "rh_t=%s ih_t=%s" % ([round(m["t"], 4) for m in rh],
                               [round(m["t"], 4) for m in ih]))
    init_tx = [m for m in rp["tx_log"] if m["side"] == B_SIDE]
    check(c + " [next initiator tx after lost RespHello is InitHello]",
          [(m["msg_type"], m["retry_index"]) for m in init_tx[:2]]
          == [("InitHello", None), ("InitHello", 0)],
          "initiator seq=%s" % [(m["msg_type"], m["retry_index"]) for m in init_tx])
    ic = msgs(rp, "InitConf")
    check(c + " [InitConf backoff restarts at 0 after RespHello accepted]",
          len(ic) == 1 and ic[0]["retry_index"] is None
          and ic[0]["next_retry_index"] == 0,
          "InitConf next_retry=%s" % [m["next_retry_index"] for m in ic])
    check(c + " [one completion at second InitHello time]",
          len(rp["completions"]) == 1
          and abs(rp["completions"][0]["t"] - ih[1]["t"]) < 1e-9)
    check(c + " [OSK written once per peer]",
          rp["psk_writes"] == 2 and rp["psk_writes_osk"] == 2)


def case_resp_hello_1_2_3_lost():
    c = "RespHello #1-#3 lost"
    ch = ScriptedChannel(drop={("RespHello", 1), ("RespHello", 2),
                               ("RespHello", 3)})
    rp, _ = run_case("rh123", run_seconds=150.0, channel=ch)
    ih = msgs(rp, "InitHello")
    rh = msgs(rp, "RespHello")
    check(c + " [4 InitHellos, indices 0,1,2,3]",
          len(ih) == 4
          and [m["retry_index"] for m in ih] == [None, 0, 1, 2]
          and [m["next_retry_index"] for m in ih] == [0, 1, 2, 3],
          "retry=%s next=%s" % ([m["retry_index"] for m in ih],
                                [m["next_retry_index"] for m in ih]))
    check(c + " [4 RespHellos, first 3 lost, all from responder]",
          len(rh) == 4 and all(m["side"] == A_SIDE for m in rh)
          and [m["delivered"] for m in rh] == [False, False, False, True])
    check(c + " [RespHello times == delivered InitHello times]",
          sorted(m["t"] for m in rh) == sorted(m["t"] for m in ih))
    check(c + " [completion at 4th InitHello time]",
          len(rp["completions"]) == 1
          and abs(rp["completions"][0]["t"] - ih[3]["t"]) < 1e-9,
          "t_comp=%.4f" % rp["completions"][0]["t"])
    check(c + " [no erasures, OSK written once per peer]",
          len(rp["erasure_events"]) == 0 and rp["psk_writes"] == 2)


def case_init_conf_1_lost():
    c = "InitConf #1 lost: retry index restarts at 0"
    ch = ScriptedChannel(drop={("InitConf", 1)})
    rp, _ = run_case("ic1", channel=ch)
    ic = msgs(rp, "InitConf")
    check(c + " [InitConf sends=2, indices None,0]",
          len(ic) == 2
          and [m["retry_index"] for m in ic] == [None, 0]
          and [m["next_retry_index"] for m in ic] == [0, 1]
          and [m["delivered"] for m in ic] == [False, True],
          "retry=%s next=%s" % ([m["retry_index"] for m in ic],
                                [m["next_retry_index"] for m in ic]))
    check(c + " [InitHello/RespHello/EmptyData once]",
          len(msgs(rp, "InitHello")) == 1 and len(msgs(rp, "RespHello")) == 1
          and len(msgs(rp, "EmptyData")) == 1)
    w = rp["writes"]
    w_init = [x for x in w if x["kind"] == "osk" and x["side"] == B_SIDE]
    w_resp = [x for x in w if x["kind"] == "osk" and x["side"] == A_SIDE]
    check(c + " [initiator writes at RespHello receipt, responder at InitConf]",
          len(w_init) == 1 and len(w_resp) == 1
          and abs(w_init[0]["apply_t"] - 120.0) < 1e-9
          and abs(w_resp[0]["apply_t"] - ic[1]["t"]) < 1e-9,
          "t_init=%.3f t_resp=%.3f" % (w_init[0]["apply_t"], w_resp[0]["apply_t"]))
    check(c + " [completion at retried InitConf]",
          len(rp["completions"]) == 1
          and abs(rp["completions"][0]["t"] - ic[1]["t"]) < 1e-9)


def case_init_conf_lost_until_hs_death():
    c = "InitConf lost until handshake death"
    ch = ScriptedChannel(drop_ranges=[("InitConf", 0.0, 299.0)])
    rp, _ = run_case("icdead", run_seconds=400.0, channel=ch)
    ic1 = [m for m in msgs(rp, "InitConf") if m["hs_id"] == 1]
    check(c + " [hs1 InitConf retried with growing index]",
          len(ic1) >= 10
          and [m["retry_index"] for m in ic1] == [None] + list(range(len(ic1) - 1))
          and [m["next_retry_index"] for m in ic1] == list(range(len(ic1))),
          "n=%d first/last next=%s/%s" % (len(ic1), ic1[0]["next_retry_index"],
                                          ic1[-1]["next_retry_index"]))
    check(c + " [hs1 expires at 300]",
          rp["hs_expirations"] == 1
          and len(rp["completions"]) >= 1
          and rp["completions"][0]["t"] >= 300.0 - 1e-9,
          "expirations=%d first_comp=%.1f" % (rp["hs_expirations"],
                                              rp["completions"][0]["t"]))
    init1 = [m for m in msgs(rp, "InitHello") if m["hs_id"] == 1]
    check(c + " [no InitHello retransmission after RespHello accepted]",
          len(init1) == 1 and init1[0]["t"] == 120.0)
    er = rp["erasure_events"]
    check(c + " [initial sessions erase at 180 and 300]",
          len(er) == 2 and abs(er[0] - 180.0) < 1e-9
          and abs(er[1] - 300.0) < 1e-9,
          "erasures=%s" % [round(x, 3) for x in er])
    ih2 = [m for m in msgs(rp, "InitHello") if m["hs_id"] == 2]
    check(c + " [new handshake at 300, initiated by A (priority)]",
          len(ih2) == 1 and abs(ih2[0]["t"] - 300.0) < 1e-9
          and ih2[0]["side"] == A_SIDE,
          "hs2 InitHello side=%s t=%.1f" % (ih2[0]["side"], ih2[0]["t"]))
    check(c + " [hs2 completes at 300, OSK written]",
          abs(rp["completions"][0]["t"] - 300.0) < 1e-9
          and rp["completions"][0]["hs_id"] == 2
          and rp["completions"][0]["initiator"] == A_SIDE)


def case_empty_data_1_lost():
    c = "EmptyData #1 lost: duplicate InitConf re-acks only"
    ch = ScriptedChannel(drop={("EmptyData", 1)})
    rp, _ = run_case("ed1", channel=ch)
    ed = msgs(rp, "EmptyData")
    ic = msgs(rp, "InitConf")
    check(c + " [two EmptyData, two InitConf]",
          len(ed) == 2 and len(ic) == 2,
          "EmptyData=%d InitConf=%d" % (len(ed), len(ic)))
    check(c + " [InitConf retried at index 0]",
          [m["retry_index"] for m in ic] == [None, 0]
          and [m["delivered"] for m in ic] == [True, True])
    check(c + " [exactly one duplicate InitConf]",
          rp["duplicate_initconfs"] == 1)
    w_resp = [x for x in rp["writes"] if x["kind"] == "osk" and x["side"] == A_SIDE]
    check(c + " [responder writes OSK exactly once, at first InitConf]",
          len(w_resp) == 1 and abs(w_resp[0]["apply_t"] - 120.0) < 1e-9,
          "resp osk writes=%d" % len(w_resp))
    check(c + " [one completion only (duplicate does not complete again)]",
          len(rp["completions"]) == 1
          and abs(rp["completions"][0]["t"] - 120.0) < 1e-9)
    check(c + " [two OSK writes total, peers agree]",
          rp["psk_writes"] == 2 and rp["psk_writes_osk"] == 2
          and rp["psk_hist"][A_SIDE][-1][1] == rp["psk_hist"][B_SIDE][-1][1] == 2)


def case_empty_data_1_2_lost():
    c = "EmptyData #1-#2 lost: two duplicate acks, still one OSK write"
    ch = ScriptedChannel(drop={("EmptyData", 1), ("EmptyData", 2)})
    rp, _ = run_case("ed12", run_seconds=145.0, channel=ch)
    ed = msgs(rp, "EmptyData")
    ic = msgs(rp, "InitConf")
    check(c + " [three EmptyData, three InitConf]",
          len(ed) == 3 and len(ic) == 3,
          "EmptyData=%d InitConf=%d" % (len(ed), len(ic)))
    check(c + " [two duplicate InitConfs]",
          rp["duplicate_initconfs"] == 2)
    check(c + " [InitConf indices 0,1]",
          [m["retry_index"] for m in ic] == [None, 0, 1]
          and [m["next_retry_index"] for m in ic] == [0, 1, 2])
    w_resp = [x for x in rp["writes"] if x["kind"] == "osk" and x["side"] == A_SIDE]
    check(c + " [responder OSK write still exactly once]",
          len(w_resp) == 1 and abs(w_resp[0]["apply_t"] - 120.0) < 1e-9)
    check(c + " [one completion, no erasure]",
          len(rp["completions"]) == 1 and len(rp["erasure_events"]) == 0)


def case_mixed():
    c = "mixed: InitHello#1 + RespHello#1 + InitConf#1 lost"
    ch = ScriptedChannel(drop={("InitHello", 1), ("RespHello", 1),
                               ("InitConf", 1)})
    rp, _ = run_case("mixed", run_seconds=160.0, channel=ch)
    ih = msgs(rp, "InitHello")
    rh = msgs(rp, "RespHello")
    ic = msgs(rp, "InitConf")
    check(c + " [3 InitHello, 2 RespHello, 2 InitConf, 1 EmptyData]",
          len(ih) == 3 and len(rh) == 2 and len(ic) == 2
          and len(msgs(rp, "EmptyData")) == 1,
          "ih=%d rh=%d ic=%d ed=%d" % (len(ih), len(rh), len(ic),
                                       len(msgs(rp, "EmptyData"))))
    check(c + " [InitHello indices 0,1; InitConf restarts at 0]",
          [m["retry_index"] for m in ih] == [None, 0, 1]
          and [m["retry_index"] for m in ic] == [None, 0])
    check(c + " [responder RespHello times == delivered InitHello times]",
          sorted(m["t"] for m in rh)
          == sorted(m["t"] for m in ih if m["delivered"]))
    check(c + " [one completion, no erasure, OSK agreed]",
          len(rp["completions"]) == 1 and len(rp["erasure_events"]) == 0
          and rp["psk_writes"] == 2
          and rp["psk_hist"][A_SIDE][-1][1] == rp["psk_hist"][B_SIDE][-1][1])


def case_paired_crash():
    c = "paired crash: shared downtime, counted once, frozen==one_stopped"
    rp, _ = run_case("paired", run_seconds=10000.0, crash_rate=5.0,
                     crash_mode="paired", channel=ScriptedChannel())
    dA = rp["dead_intervals"][A_SIDE]
    dB = rp["dead_intervals"][B_SIDE]
    check(c + " [at least one crash]", len(rp["crash_events"]) >= 1,
          "crashes=%d" % len(rp["crash_events"]))
    check(c + " [n_crashes counts pair events once and equals interval count]",
          len(rp["crash_events"]) == len(dA) == len(dB),
          "events=%d dA=%d dB=%d" % (len(rp["crash_events"]), len(dA), len(dB)))
    check(c + " [shared downtime draw: A and B dead intervals identical]",
          dA == dB)
    tl = analyze_timeline(rp, rp["actual_end"])
    check(c + " [frozen == one_stopped in paired mode]",
          tl["frozen"] == tl["one_stopped"]
          and abs(sum(b - a for a, b in tl["frozen"])
                  - sum(b - a for a, b in dA)) < 1e-6,
          "frozen=%.3f one_stopped=%.3f" % (
              sum(b - a for a, b in tl["frozen"]),
              sum(b - a for a, b in tl["one_stopped"])))
    # no erasures should cause a data-plane down in paired mode
    check(c + " [paired crash: no mismatch, no data-plane down]",
          tl["mismatch_forwarding_s"] < 1e-9
          and tl["dataplane_down_s"] < 1e-9,
          "mismatch=%.3f down=%.3f" % (tl["mismatch_forwarding_s"],
                                       tl["dataplane_down_s"]))


def case_single_initiator():
    c = "single-initiator (scenario a, L=0.5): only A initiates"
    rp, _ = run_case("single", run_seconds=300.0, L=0.5, scenario="a",
                     single_initiator=True)
    ih_b = msgs(rp, "InitHello", B_SIDE)
    ih_a = msgs(rp, "InitHello", A_SIDE)
    check(c + " [no InitHello from B; A initiates]", len(ih_b) == 0 and len(ih_a) > 0,
          "A=%d B=%d" % (len(ih_a), len(ih_b)))
    comps = rp["completions"]
    check(c + " [all completions initiated by A]",
          len(comps) >= 2 and all(x["initiator"] == A_SIDE for x in comps),
          "completions=%d" % len(comps))
    check(c + " [cycle period 131.0 s = 130 + 2L]",
          len(comps) >= 2 and abs((comps[1]["t"] - comps[0]["t"]) - 131.0) < 1e-6,
          "gap=%.6f" % (comps[1]["t"] - comps[0]["t"]) if len(comps) >= 2 else "n/a")


CASES = [
    case_all_delivered,
    case_init_hello_1_lost,
    case_resp_hello_1_lost,
    case_resp_hello_1_2_3_lost,
    case_init_conf_1_lost,
    case_init_conf_lost_until_hs_death,
    case_empty_data_1_lost,
    case_empty_data_1_2_lost,
    case_mixed,
    case_paired_crash,
    case_single_initiator,
]


def main():
    for fn in CASES:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            check(fn.__name__ + " [exception]", False, repr(exc))
            import traceback
            traceback.print_exc()
    failed = [r for r in RESULTS if not r[1]]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
    if failed:
        print("FAIL")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
