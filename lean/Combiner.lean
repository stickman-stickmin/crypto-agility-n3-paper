/-
  Combiner.lean -- machine-checked finite counting arithmetic for a hybrid
  KEM bound.  This file is the arithmetic that an earlier version of the
  paper presented as claim C1.  The paper has withdrawn that reading: it
  does NOT prove the Rosenpass combiner IND-CCA, and no IND-CCA reduction
  is claimed or formalised here.

  What is machine-checked is the *combinatorial* part only, with no external
  dependencies (no mathlib):

    L1/L2  `hop_le`        -- counting/coupling inequality: if two Boolean
                              games agree on every point outside a set S,
                              their counted advantages differ by at most |S|.
                              (The paper does not instantiate this lemma.)
    L3     `telescope`     -- the losses of a chain of hops add up.
    `combiner_advantage`   -- two-hop instantiation: the advantage of the
                              final game is at most the sum of the two hop
                              losses; the per-hop inequalities are hypotheses.
    `combiner_bound`       -- the same with an ideal starting game of
                              advantage zero.

  Boundary (paper: Appendix A and Limitations): the cryptographic step is
  *not* formalised.  That the bad sets S of the McEliece and Kyber hops
  correspond to the component distinguishing advantages is the content of
  the GHP18 theorem and is taken as a hypothesis here.  The checked bound
  has two hop terms and no extraction/PRF term.  There is no sorry and no
  axiom in this file; check it with the `#print axioms` lines at the end.
  The L1/L2 reading is a counting inequality over an explicit finite list;
  the paper describes it that way and claims nothing cryptographic for it.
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
