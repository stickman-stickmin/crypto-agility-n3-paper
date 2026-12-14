# Lean development: finite counting arithmetic for a hybrid bound

This directory contains the machine-checked arithmetic that Appendix A of
the paper describes: the combinatorics that turns per-hop loss hypotheses
into the additive bound `a 2 <= d 0 + d 1` (two hop terms).  It is **not** the
paper's three-term sketch `Adv_comb <= 2*eps_M + eps_K + eps_H`: the checked
statement has two hop terms, no extraction/PRF term, and it assumes the
per-hop inequalities rather than deriving them.  The cryptographic reductions
(i.e. that the bad sets of the hops *equal* the component advantages) are
argued on paper and are **not** formalised here; see Appendix A and the
Limitations.  The earlier claim that the combiner is IND-CCA whenever any one
component is has been withdrawn by the paper; nothing in this directory
establishes it.

## What is proved

| Name | Statement |
| --- | --- |
| `Combiner.hop_le` (L1, L2) | If two Boolean games agree on every point where `s` is `false`, then `adv g <= adv h + adv s`. |
| `Combiner.telescope` (L3) | If `a (i+1) <= a i + d i` for all `i < k`, then `a k <= a 0 + sum_{i<k} d i`. |
| `Combiner.combiner_advantage` | Two-hop instantiation of `telescope`. |
| `Combiner.combiner_bound` | Same, with the chain starting at the ideal game of advantage `0`. |

## Build

The development has **no external dependency** -- it imports nothing, so
there is no mathlib and no `lake exe cache get`.  Build with the pinned
toolchain:

```powershell
$env:PATH = 'G:\academic_tools\elan-home\bin;' + $env:PATH
lean Combiner.lean
```

A clean build prints exactly four lines, the `#print axioms` report:

```
'Combiner.hop_le' depends on axioms: [propext, Quot.sound]
'Combiner.telescope' depends on axioms: [propext, Quot.sound]
'Combiner.combiner_advantage' depends on axioms: [propext, Quot.sound]
'Combiner.combiner_bound' depends on axioms: [propext, Quot.sound]
```

`propext` and `Quot.sound` are Lean kernel axioms.  There is **no
`sorryAx`**, i.e. no unfinished proof, and the build exits 0 with no
warnings.  A build log is kept in `build.txt`.

## Toolchain

```
Lean (version 4.36.0, x86_64-w64-windows-gnu,
      commit 611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9, Release)
```

`lakefile.toml` is provided so that the file can be built with `lake build`
inside a normal project.  A `lean-toolchain` file is deliberately **not**
included: on this machine elan already resolves `lean` to the 4.36.0
toolchain and a `lean-toolchain` pin would trigger a redundant toolchain
download.  The exact version string above is the pin.

## Why not VCVio

VCVio (ePrint 2026/899) has the right shape for the full statement -- oracle
effects, KEM and KEM-DEM formalisation, and a mathlib pinned to the same Lean
release.  Reaching the point where a new combiner theorem could be stated
there requires fetching a mathlib cache of gigabyte scale.  That did not
complete within the window allocated to the formalisation, so we took the
dependency-free route and scoped the claim to what compiles.  This is
recorded as a limitation in the paper rather than hidden.
