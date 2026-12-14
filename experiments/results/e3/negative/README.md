# E3 negative control: egress (OUTPUT) DROP

`e3_negative_20261214T151724Z.log` / `.csv` are from
`experiments/e3_negative_egress.sh` (one run, single-initiator Rosenpass
configuration, `verbosity=Quiet`, no outfile, baseline keypair forced fresh
under the shared OSK). The trigger is
`iptables -I OUTPUT -p udp --dport 9999 -j DROP` in both namespaces.

Why it is kept: it is **not** evidence about a blocked port. On this kernel,
dropping locally generated packets makes `sendto(2)` return `EPERM`; Rosenpass
0.2.3 propagates the send error out of its event loop, so the initiator exits
at ~T_stale (here 126.1 s after the block) with
`Operation not permitted (os error 1)` (76 bytes in `a.rp.log`). Only the
responder (B) erases; the initiator's kernel keeps the old PSK, the tunnel goes
down at ~296.5 s after the block, and after unblocking there is no recovery
within 20 s because the initiator is gone. It documents why `e3_block_port.sh`
drops on **ingress only** (`INPUT --dport 9999`), so every `sendto` succeeds
and the datagrams die on arrival.

Summary fields parsed into `results/summary.json` under `e3.negative_egress`
(`a_exit_s=126.132`, `b_erase_s=177.180`, `block_to_down_s=296.539`,
`erase_to_down_s=119.358`, `last_hs_to_down_s=180.640`, `a_exit_eperm=true`,
`recovered="0"`, `log_bytes_a=76`, `log_bytes_b=0`).

The old 2026-12-13 egress note (whose log was not committed) is superseded and
lives in `results/legacy/negative/README.md`.
