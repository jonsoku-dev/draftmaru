---- MODULE LiveChangeFence ----
EXTENDS Naturals

CONSTANTS Missing, CheckStableRead, CheckClaimScope, CheckCurrentBatch, CheckSourceCursor

VARIABLES capable, native, server, batch, claimedScope, before, proof, phase, applied

vars == <<capable, native, server, batch, claimedScope, before, proof, phase, applied>>
Incarnations == 1..2
Cursors == Incarnations \X (0..2)
View == [scope : Incarnations, cursor : Cursors \cup {Missing}, revision : 0..3]
Samples == [scope : Incarnations, cursor : Cursors]
Proofs == [scope : Incarnations, cursor : Cursors, stable : BOOLEAN]
Sample == [scope |-> native.scope, cursor |-> <<native.scope, native.seq>>]

Init ==
    /\ capable \in BOOLEAN
    /\ native = [scope |-> 1, seq |-> 1, acknowledged |-> 1, listening |-> TRUE]
    /\ server = [scope |-> 1, cursor |-> <<1, 1>>, revision |-> 1]
    /\ batch = Missing
    /\ claimedScope = Missing
    /\ before = Missing
    /\ proof = Missing
    /\ phase = "idle"
    /\ applied = Missing

QueueNativeChange ==
    /\ native.listening /\ native.seq < 2
    /\ native' = [native EXCEPT !.seq = @ + 1]
    /\ UNCHANGED <<capable, server, batch, claimedScope, before, proof, phase, applied>>

MoveOrRestart(listening) ==
    /\ native.scope = 1
    /\ native' = [scope |-> 2, seq |-> 0, acknowledged |-> 0, listening |-> listening]
    /\ UNCHANGED <<capable, server, batch, claimedScope, before, proof, phase, applied>>

RelayChanges ==
    /\ server.revision < 3
    /\ LET cursor == IF native.listening THEN Sample.cursor ELSE Missing
       IN /\ <<server.scope, server.cursor>> # <<native.scope, cursor>>
          /\ server' = [scope |-> native.scope, cursor |-> cursor,
                        revision |-> server.revision + 1]
    /\ UNCHANGED <<capable, native, batch, claimedScope, before, proof, phase, applied>>

ReceiveAcknowledgement ==
    /\ server.cursor # Missing
    /\ server.cursor[1] = native.scope
    /\ server.cursor[2] > native.acknowledged
    /\ native' = [native EXCEPT !.acknowledged = server.cursor[2]]
    /\ UNCHANGED <<capable, server, batch, claimedScope, before, proof, phase, applied>>

JournalGap ==
    /\ phase # "idle"
    /\ server.revision < 3
    /\ server' = [server EXCEPT !.revision = @ + 1]
    /\ UNCHANGED <<capable, native, batch, claimedScope, before, proof, phase, applied>>

TakeBatch ==
    /\ phase = "idle"
    /\ batch' = server
    /\ phase' = "batch"
    /\ UNCHANGED <<capable, native, server, claimedScope, before, proof, applied>>

CanSample == capable /\ native.listening /\ native.seq = native.acknowledged

BeginRead ==
    /\ phase = "batch"
    /\ claimedScope' = server.scope
    /\ before' = IF CanSample THEN Sample ELSE Missing
    /\ phase' = "reading"
    /\ UNCHANGED <<capable, native, server, batch, proof, applied>>

StableRead == CanSample /\ before = Sample

FinishRead ==
    /\ phase = "reading"
    /\ proof' = IF StableRead \/ ~CheckStableRead
                THEN [scope |-> Sample.scope, cursor |-> Sample.cursor, stable |-> StableRead]
                ELSE Missing
    /\ phase' = "native-read"
    /\ UNCHANGED <<capable, native, server, batch, claimedScope, before, applied>>

AcceptResult ==
    /\ phase = "native-read"
    /\ (IF proof = Missing THEN TRUE ELSE ~CheckClaimScope \/ proof.scope = claimedScope)
    /\ phase' = "read"
    /\ UNCHANGED <<capable, native, server, batch, claimedScope, before, proof, applied>>

MatchingSource ==
    /\ capable /\ proof # Missing
    /\ proof.scope = batch.scope
    /\ proof.cursor = batch.cursor
    /\ proof.cursor = server.cursor

CurrentBatch == batch.scope = server.scope /\ batch.revision = server.revision

Publish ==
    /\ phase = "read"
    /\ (~CheckCurrentBatch \/ CurrentBatch)
    /\ (~CheckSourceCursor \/ MatchingSource)
    /\ applied' = [currentBatch |-> CurrentBatch, matchingSource |-> MatchingSource]
    /\ phase' = "applied"
    /\ UNCHANGED <<capable, native, server, batch, claimedScope, before, proof>>

Next ==
    \/ QueueNativeChange \/ RelayChanges \/ ReceiveAcknowledgement \/ JournalGap
    \/ \E listening \in BOOLEAN : MoveOrRestart(listening)
    \/ TakeBatch \/ BeginRead \/ FinishRead \/ AcceptResult \/ Publish

Spec == Init /\ [][Next]_vars

TypeOK ==
    /\ capable \in BOOLEAN
    /\ native \in [scope : Incarnations, seq : 0..2, acknowledged : 0..2, listening : BOOLEAN]
    /\ native.acknowledged <= native.seq
    /\ server \in View
    /\ batch \in View \cup {Missing}
    /\ claimedScope \in Incarnations \cup {Missing}
    /\ before \in Samples \cup {Missing}
    /\ proof \in Proofs \cup {Missing}
    /\ phase \in {"idle", "batch", "reading", "native-read", "read", "applied"}
    /\ applied \in [currentBatch : BOOLEAN, matchingSource : BOOLEAN] \cup {Missing}

StableSample == proof # Missing => proof.stable
ScopeMatchesClaim == phase \in {"read", "applied"} /\ proof # Missing => proof.scope = claimedScope
CurrentBatchAtApply == applied # Missing => applied.currentBatch
MatchingSourceAtApply == applied # Missing => applied.matchingSource
====
