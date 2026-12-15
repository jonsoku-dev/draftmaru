---- MODULE ReverseSyncRecovery ----
EXTENDS FiniteSets

CONSTANTS Tokens, Writers, Unlocked, CheckWebPreimage, RetainDisplaced

VARIABLES graph, web, lockOwner, jobs, recovering, retained, staleStarted, overwritten

vars == <<graph, web, lockOwner, jobs, recovering, retained, staleStarted, overwritten>>
Projection(g) == [kind |-> "generated", tokens |-> g]
Empty == [kind |-> "empty", tokens |-> {}]
Foreign == [kind |-> "foreign", tokens |-> {}]
Graphs == SUBSET Tokens
WebFiles == {Projection(g) : g \in Graphs} \cup {Empty, Foreign}
Phases == {"idle", "prepared", "graph-written", "web-written", "interrupted", "complete"}

Init ==
    /\ graph = {}
    /\ web \in {Projection({}), Empty}
    /\ lockOwner = Unlocked
    /\ jobs = [w \in Writers |-> [phase |-> "idle", before |-> {}, after |-> {}, beforeWeb |-> Empty]]
    /\ recovering = FALSE
    /\ retained = {}
    /\ staleStarted = FALSE
    /\ overwritten = FALSE

Prepare(w, t) ==
    /\ jobs[w].phase = "idle"
    /\ jobs' = [jobs EXCEPT ![w] = [phase |-> "prepared", before |-> graph,
                                     after |-> graph \cup {t}, beforeWeb |-> web]]
    /\ UNCHANGED <<graph, web, lockOwner, recovering, retained, staleStarted, overwritten>>

WriteGraph(w) ==
    /\ lockOwner = Unlocked
    /\ jobs[w].phase = "prepared"
    /\ graph = jobs[w].before
    /\ web = jobs[w].beforeWeb
    /\ lockOwner' = w
    /\ graph' = jobs[w].after
    /\ jobs' = [jobs EXCEPT ![w].phase = "graph-written"]
    /\ UNCHANGED <<web, recovering, retained, staleStarted, overwritten>>

WriteWeb(w) ==
    /\ lockOwner = w
    /\ ~recovering
    /\ jobs[w].phase = "graph-written"
    /\ web' = Projection(graph)
    /\ jobs' = [jobs EXCEPT ![w].phase = "web-written"]
    /\ lockOwner' = Unlocked
    /\ UNCHANGED <<graph, recovering, retained, staleStarted, overwritten>>

MarkComplete(w) ==
    /\ jobs[w].phase = "web-written"
    /\ jobs' = [jobs EXCEPT ![w].phase = "complete"]
    /\ UNCHANGED <<graph, web, lockOwner, recovering, retained, staleStarted, overwritten>>

Interrupt(w) ==
    /\ ~recovering
    /\ jobs[w].phase \in {"graph-written", "web-written"}
    /\ jobs' = [jobs EXCEPT ![w].phase = "interrupted"]
    /\ lockOwner' = IF lockOwner = w THEN Unlocked ELSE lockOwner
    /\ UNCHANGED <<graph, web, recovering, retained, staleStarted, overwritten>>

ReplaceWeb(replacement) ==
    /\ (lockOwner = Unlocked \/ recovering)
    /\ web' = replacement
    /\ UNCHANGED <<graph, lockOwner, jobs, recovering, retained, staleStarted, overwritten>>

KnownWeb(w) == web \in {jobs[w].beforeWeb, Projection(jobs[w].after)}

StartRecovery(w) ==
    /\ lockOwner = Unlocked
    /\ jobs[w].phase # "idle"
    /\ graph = jobs[w].after
    /\ (~CheckWebPreimage \/ KnownWeb(w))
    /\ lockOwner' = w
    /\ recovering' = TRUE
    /\ staleStarted' = (staleStarted \/ ~KnownWeb(w))
    /\ UNCHANGED <<graph, web, jobs, retained, overwritten>>

FinishRecovery(w) ==
    /\ lockOwner = w
    /\ recovering
    /\ LET conflict == ~KnownWeb(w)
       IN /\ retained' = IF RetainDisplaced /\ conflict /\ web # Empty THEN retained \cup {web} ELSE retained
          /\ overwritten' = (overwritten \/ (conflict /\ web # Empty /\ web \notin retained'))
          /\ web' = IF RetainDisplaced /\ conflict /\ web = Empty THEN web ELSE Projection(graph)
          /\ jobs' = IF RetainDisplaced /\ conflict THEN jobs ELSE [jobs EXCEPT ![w].phase = "complete"]
    /\ lockOwner' = Unlocked
    /\ recovering' = FALSE
    /\ UNCHANGED <<graph, staleStarted>>

Next ==
    \/ \E w \in Writers, t \in Tokens : Prepare(w, t)
    \/ \E w \in Writers : WriteGraph(w) \/ WriteWeb(w) \/ MarkComplete(w) \/ Interrupt(w)
                        \/ StartRecovery(w) \/ FinishRecovery(w)
    \/ \E replacement \in {Foreign, Empty} : ReplaceWeb(replacement)

Spec == Init /\ [][Next]_vars

TypeOK ==
    /\ graph \in Graphs
    /\ web \in WebFiles
    /\ lockOwner \in Writers \cup {Unlocked}
    /\ jobs \in [Writers -> [phase : Phases, before : Graphs, after : Graphs, beforeWeb : WebFiles]]
    /\ recovering \in BOOLEAN
    /\ recovering => lockOwner \in Writers
    /\ retained \subseteq WebFiles
    /\ staleStarted \in BOOLEAN
    /\ overwritten \in BOOLEAN

NoStaleRecoveryStart == ~staleStarted
NoRecoveryOverwrite == ~overwritten
====
