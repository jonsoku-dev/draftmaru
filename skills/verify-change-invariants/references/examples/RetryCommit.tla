---------------------------- MODULE RetryCommit ----------------------------
EXTENDS Naturals, Sequences

CONSTANTS Ops, ForgetOnRecover
VARIABLES phase, ledger

Phases == {"ready", "prepared", "offline", "done"}
Recorded(op) == \E i \in 1..Len(ledger): ledger[i] = op

Init ==
  /\ phase = [op \in Ops |-> "ready"]
  /\ ledger = <<>>

Prepare(op) ==
  /\ phase[op] = "ready"
  /\ phase' = [phase EXCEPT ![op] = "prepared"]
  /\ UNCHANGED ledger

Commit(op) ==
  /\ phase[op] = "prepared"
  /\ phase' = [phase EXCEPT ![op] = "done"]
  /\ ledger' = Append(ledger, op)

Crash(op) ==
  /\ phase[op] \in {"prepared", "done"}
  /\ phase' = [phase EXCEPT ![op] = "offline"]
  /\ UNCHANGED ledger

Recover(op) ==
  /\ phase[op] = "offline"
  /\ phase' = [phase EXCEPT ![op] =
       IF ~ForgetOnRecover /\ Recorded(op) THEN "done" ELSE "ready"]
  /\ UNCHANGED ledger

Next ==
  \E op \in Ops: Prepare(op) \/ Commit(op) \/ Crash(op) \/ Recover(op)

Spec == Init /\ [][Next]_<<phase, ledger>>

TypeOK == phase \in [Ops -> Phases] /\ ledger \in Seq(Ops)
DoneHasCommit == \A op \in Ops: phase[op] = "done" => Recorded(op)
NoDuplicateCommit ==
  \A i, j \in 1..Len(ledger): ledger[i] = ledger[j] => i = j

=============================================================================
