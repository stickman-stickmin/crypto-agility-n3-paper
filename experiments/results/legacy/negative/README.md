# Runs that are kept on purpose, and why they are not evidence

## `e3_20261213T130322_egress-drop.log`

First attempt at E3. The trigger dropped the RP port on **OUTPUT**, i.e. it
discarded packets the daemon itself was emitting. On this kernel that makes
`sendto(2)` return `EPERM` instead of silently dropping the datagram, and
Rosenpass 0.2.3 propagates a send error out of its event loop — so the
*initiator* exited at `T_stale` (about 120 s after the block) with
`Operation not permitted (os error 1)`, long before its own erasure. The run
therefore measured the trigger, not a blocked port: only the responder erased,
and recovery after unblocking was impossible because the initiator was gone.

`e3_block_port.sh` now drops on **INGRESS only** (`--dport 9999` on INPUT,
both namespaces). Every `sendto` then succeeds, the datagrams die on arrival,
and both daemons stay alive to walk their timers. The reported run is
`../e3_20261213T132206.log`.

This file is kept because the difference between the two runs is the kind of
mistake a reader should be able to check without redoing it.
