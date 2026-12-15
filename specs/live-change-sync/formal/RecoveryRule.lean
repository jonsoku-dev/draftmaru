/- The pure digest rule. File reads, locks, rendering and writes are checked separately. -/
def recoverDigest {Hash : Type} [DecidableEq Hash]
    (graph expectedGraph : Hash) (before current : Option Hash) (projection : Hash) :
    Option Hash :=
  if graph = expectedGraph then
    if current = before ∨ current = some projection then some projection else current
  else current

theorem staleGraphPreserved {Hash : Type} [DecidableEq Hash]
    (graph expectedGraph projection : Hash) (before current : Option Hash)
    (stale : graph ≠ expectedGraph) :
    recoverDigest graph expectedGraph before current projection = current := by
  unfold recoverDigest
  rw [ite_eq_right stale]

theorem unknownWebPreserved {Hash : Type} [DecidableEq Hash]
    (graph expectedGraph projection : Hash) (before current : Option Hash)
    (changed : current ≠ before) (notPublished : current ≠ some projection) :
    recoverDigest graph expectedGraph before current projection = current := by
  have notKnown : ¬ (current = before ∨ current = some projection) :=
    fun known => known.elim changed notPublished
  by_cases graphMatches : graph = expectedGraph
  · unfold recoverDigest
    rw [ite_eq_left graphMatches, ite_eq_right notKnown]
  · exact staleGraphPreserved graph expectedGraph projection before current graphMatches

theorem recoveryIsIdempotent {Hash : Type} [DecidableEq Hash]
    (graph expectedGraph projection : Hash) (before current : Option Hash) :
    recoverDigest graph expectedGraph before
      (recoverDigest graph expectedGraph before current projection) projection =
    recoverDigest graph expectedGraph before current projection := by
  by_cases graphMatches : graph = expectedGraph
  · by_cases webMatches : current = before ∨ current = some projection
    · have first : recoverDigest graph expectedGraph before current projection = some projection := by
        unfold recoverDigest
        rw [ite_eq_left graphMatches, ite_eq_left webMatches]
      have already : some projection = before ∨ some projection = some projection := Or.inr rfl
      rw [first]
      unfold recoverDigest
      rw [ite_eq_left graphMatches, ite_eq_left already]
    · have first : recoverDigest graph expectedGraph before current projection = current := by
        unfold recoverDigest
        rw [ite_eq_left graphMatches, ite_eq_right webMatches]
      rw [first, first]
  · have first := staleGraphPreserved graph expectedGraph projection before current graphMatches
    rw [first, first]

#print axioms staleGraphPreserved
#print axioms unknownWebPreserved
#print axioms recoveryIsIdempotent
