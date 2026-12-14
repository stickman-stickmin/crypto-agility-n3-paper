/-
  Combiner.lean -- machine-checked core of the hybrid-KEM combiner bound.

  The paper's claim C1 is a NEGATIVE result.  An earlier version of the
  paper claimed that the Rosenpass combiner (two Classic McEliece
  encapsulations, one Kyber-512 encapsulation and the initial PSK, all
  absorbed into a chained HMAC-BLAKE2b key) is IND-CCA as soon as one
  component KEM is IND-CCA, via the reduction of Giacon, Heuer and
  Poettering (PKC 2018).  That claim is withdrawn: what the PRF reading
  supports is the additive bound, and the single-component bound needs a
  per-component extraction step the paper does not give.  Nothing in this
  file proves IND-CCA of anything, and the statement below is arithmetic.

  What is machine-checked here is exactly the *combinatorial* part of that
  reduction, with no external dependencies (no mathlib):

    L1/L2  `hop_le`        -- coupling lemma: if two Boolean games agree on
                              every point outside a set S, their advantages
                              differ by at most |S|.  This is the step that
                              turns "the two games differ when the component
                              KEM is broken" into an additive loss term.
    L3     `telescope`     -- the losses of a chain of hops add up.
    `combiner_advantage`   -- instantiates the chain for the combiner: the
                              advantage of the real game is at most the sum
                              of the two component hop losses.

  Boundary (stated in the paper, see Section IV and Limitations):
  the cryptographic step is *not* formalised, the checked bound has two
  loss terms where the paper's equation has three, and `hop_le` is proved
  but not instantiated by `combiner_bound` (they are formally
  disconnected).  The paper says all three things.  That the S of the McEliece
  hop equals the distinguishing advantage against McEliece, and likewise
  for Kyber, is the content of the GHP18 theorem and is taken as a
  hypothesis here.  There is no sorry and no axiom in this file; check it
  with the `#print axioms` lines at the end.
-/

namespace Combiner

/-! ### Finite Boolean games -/

/-- A game over the sample space `Fin n` is a Boolean predicate on its
points; `true` means "the adversary wins". -/
abbrev Game (n : Nat) := Fin n → Bool

/-- The advantage of `g` counted over an explicit finite sample space. -/
def adv {n : Nat} (sample : List (Fin n)) (g : Game n) : Nat :=
  sample.countP g

/-! ### L1 / L2: the coupling ("hop") lemma -/

/-- **L1, L2.** If `g` and `h` agree on every point where `s` is `false`,
then the advantage of `g` exceeds that of `h` by at most the number of
points where `s` is `true`.

`g` is the real game, `h` the game after the simulated change, and `s` the
"bad set" on which the change is visible: for the combiner, `s` is the set
of randomness on which the adversary distinguishes the component KEM. -/
theorem hop_le {n : Nat} (sample : List (Fin n)) (g h s : Game n)
    (hagree : ∀ x, s x = false → g x = h x) :
    adv sample g ≤ adv sample h + adv sample s := by
  unfold adv
  induction sample with
  | nil => simp
  | cons a t ih =>
    have ih' : List.countP g t ≤ List.countP h t + List.countP s t := ih
    have hhead :
        (if g a then 1 else 0) ≤ (if h a then 1 else 0) + (if s a then 1 else 0) := by
      cases hsa : s a
      · have hg : g a = h a := hagree a hsa
        simp [hg]
      · cases hga : g a
        · simp
        · cases hha : h a <;> simp <;> omega
    simp only [List.countP_cons]
    omega

/-! ### L3: telescoping -/

/-- Sum of the first `k` loss terms. -/
def lossSum : Nat → (Nat → Nat) → Nat
  | 0, _ => 0
  | k + 1, d => lossSum k d + d k

/-- **L3.** If each hop of a chain of games loses at most `d i`, then the
advantage of the last game exceeds that of the first by at most the sum of
the losses.  This is the telescoping step of the hybrid argument. -/
theorem telescope (a : Nat → Nat) (d : Nat → Nat) :
    ∀ k, (∀ i, i < k → a (i + 1) ≤ a i + d i) → a k ≤ a 0 + lossSum k d
  | 0, _ => by simp [lossSum]
  | k + 1, h => by
    have hk : a k ≤ a 0 + lossSum k d :=
      telescope a d k (fun i hi => h i (Nat.lt_trans hi (Nat.lt_succ_self k)))
    have hs : a (k + 1) ≤ a k + d k := h k (Nat.lt_succ_self k)
    simp only [lossSum]
    omega

/-! ### The combiner instantiation -/

/-- **C1, combinatorial core.** The combiner game is reached from the
initial game by two hops, of loss `d 0` (replacing the two McEliece
encapsulations by an ideal key) and `d 1` (replacing the Kyber-512
encapsulation).  Hence its advantage is at most `d 0 + d 1`. -/
theorem combiner_advantage (a d : Nat → Nat)
    (h0 : a 1 ≤ a 0 + d 0) (h1 : a 2 ≤ a 1 + d 1) :
    a 2 ≤ a 0 + d 0 + d 1 := by
  have h := telescope a d 2 (by
    intro i hi
    cases i with
    | zero => simpa using h0
    | succ j =>
      cases j with
      | zero => simpa using h1
      | succ m => omega)
  simp [lossSum] at h
  omega

/-- The same statement when the endpoint of the chain is the ideal game,
whose advantage is zero.  This is the form quoted as (C1) in the paper:
the advantage of the real combiner game is bounded by the sum of the two
component losses. -/
theorem combiner_bound (a d : Nat → Nat)
    (h0 : a 1 ≤ a 0 + d 0) (h1 : a 2 ≤ a 1 + d 1) (hideal : a 0 = 0) :
    a 2 ≤ d 0 + d 1 := by
  have := combiner_advantage a d h0 h1
  omega

/-! ### No-sorry certificate -/

#print axioms hop_le
#print axioms telescope
#print axioms combiner_advantage
#print axioms combiner_bound

end Combiner
