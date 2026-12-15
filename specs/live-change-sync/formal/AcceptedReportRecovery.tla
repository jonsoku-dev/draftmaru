---- MODULE AcceptedReportRecovery ----
EXTENDS Naturals

CONSTANTS NoHash, CheckAcceptanceBeforeWeb, CheckAcceptance, CheckRecoveryReport, CheckReportPreimage,
          CheckVerifiedWeb, SkipIdenticalReport

VARIABLES graph, expectedAfter, phase, report, prepared, accepted, webVerified, promoted, writes,
          originalWebSafe, recoveryWebSafe

vars == <<graph, expectedAfter, phase, report, prepared, accepted, webVerified, promoted, writes,
          originalWebSafe, recoveryWebSafe>>
Prepared == "prepared-bytes"
Accepted == "applied-bytes"
Changed == "changed"
Digests == {NoHash, Prepared, Accepted, Changed}
GraphValues == {"before", "after"}
VerifiedPhases == {"original-web-verified", "recovery-web-verified"}

Init ==
    /\ graph = "before"
    /\ expectedAfter \in GraphValues
    /\ phase \in {"prepared", "interrupted"}
    /\ report = Prepared
    /\ prepared = IF phase = "prepared" THEN Prepared ELSE NoHash
    /\ accepted = NoHash
    /\ webVerified = FALSE
    /\ promoted = NoHash
    /\ writes = 0
    /\ originalWebSafe = TRUE
    /\ recoveryWebSafe = TRUE

OtherWriterConverges ==
    /\ phase \in {"prepared", "interrupted"}
    /\ graph # expectedAfter
    /\ graph' = expectedAfter
    /\ UNCHANGED <<expectedAfter, phase, report, prepared, accepted, webVerified, promoted, writes,
                   originalWebSafe, recoveryWebSafe>>

CommitGraph ==
    /\ phase = "prepared"
    /\ graph = "before"
    /\ graph' = expectedAfter
    /\ phase' = "graph-locked"
    /\ UNCHANGED <<expectedAfter, report, prepared, accepted, webVerified, promoted, writes,
                   originalWebSafe, recoveryWebSafe>>

RecordAcceptance ==
    /\ phase = "graph-locked"
    /\ phase' = "accepted-locked"
    /\ accepted' = Accepted
    /\ UNCHANGED <<graph, expectedAfter, report, prepared, webVerified, promoted, writes,
                   originalWebSafe, recoveryWebSafe>>

Interrupt ==
    /\ phase \in {"graph-locked", "accepted-locked"} \cup VerifiedPhases
    /\ phase' = "interrupted"
    /\ webVerified' = FALSE
    /\ UNCHANGED <<graph, expectedAfter, report, prepared, accepted, promoted, writes,
                   originalWebSafe, recoveryWebSafe>>

ChangeReport(digest) ==
    /\ phase \in {"interrupted", "recovery-web-verified"}
    /\ report \in {Prepared, Accepted}
    /\ digest \in {NoHash, Changed}
    /\ report' = digest
    /\ UNCHANGED <<graph, expectedAfter, phase, prepared, accepted, webVerified, promoted, writes,
                   originalWebSafe, recoveryWebSafe>>

MatchingReport ==
    /\ prepared = Prepared
    /\ accepted = Accepted
    /\ report \in {prepared, accepted}

VerifyWeb(original) ==
    /\ (IF original THEN phase \in {"graph-locked", "accepted-locked"}
                    ELSE phase \in {"interrupted", "prepared"})
    /\ (~original \/ ~CheckAcceptanceBeforeWeb \/ accepted # NoHash)
    /\ (original \/ ~CheckRecoveryReport \/ accepted = NoHash \/ MatchingReport)
    /\ graph = expectedAfter
    /\ phase' = IF original THEN "original-web-verified" ELSE "recovery-web-verified"
    /\ webVerified' = TRUE
    /\ originalWebSafe' = (originalWebSafe /\ (~original \/ accepted # NoHash))
    /\ recoveryWebSafe' = (recoveryWebSafe /\ (original \/ accepted = NoHash \/ MatchingReport))
    /\ UNCHANGED <<graph, expectedAfter, report, prepared, accepted, promoted, writes>>

PromoteReport ==
    /\ graph = expectedAfter
    /\ phase \in {"interrupted", "prepared", "accepted-locked"} \cup VerifiedPhases
    /\ (~CheckAcceptance \/ accepted # NoHash)
    /\ report # NoHash
    /\ (~CheckReportPreimage \/ accepted = NoHash \/ MatchingReport)
    /\ (~CheckVerifiedWeb \/ webVerified)
    /\ (~SkipIdenticalReport \/ report # Accepted)
    /\ writes < 2
    /\ report' = Accepted
    /\ promoted' = [knownPreimage |-> accepted = NoHash \/ MatchingReport, verified |-> webVerified]
    /\ writes' = writes + 1
    /\ UNCHANGED <<graph, expectedAfter, phase, prepared, accepted, webVerified,
                   originalWebSafe, recoveryWebSafe>>

Next ==
    \/ OtherWriterConverges \/ CommitGraph \/ RecordAcceptance \/ Interrupt \/ PromoteReport
    \/ \E original \in BOOLEAN : VerifyWeb(original)
    \/ \E digest \in Digests : ChangeReport(digest)

Spec == Init /\ [][Next]_vars

TypeOK ==
    /\ graph \in GraphValues
    /\ expectedAfter \in GraphValues
    /\ phase \in {"prepared", "graph-locked", "accepted-locked", "interrupted"} \cup VerifiedPhases
    /\ report \in Digests
    /\ prepared \in {NoHash, Prepared}
    /\ accepted \in {NoHash, Accepted}
    /\ webVerified \in BOOLEAN
    /\ promoted \in [knownPreimage : BOOLEAN, verified : BOOLEAN] \cup {NoHash}
    /\ writes \in 0..2
    /\ originalWebSafe \in BOOLEAN
    /\ recoveryWebSafe \in BOOLEAN

AcceptanceBeforeOriginalWeb == originalWebSafe
CheckedReportBeforeRecoveryWeb == recoveryWebSafe
OnlyAcceptedReport == promoted # NoHash => accepted # NoHash
KeepChangedReport == promoted # NoHash => promoted.knownPreimage
VerifiedBeforePromotion == promoted # NoHash => promoted.verified
IdempotentPromotion == writes <= 1
====
