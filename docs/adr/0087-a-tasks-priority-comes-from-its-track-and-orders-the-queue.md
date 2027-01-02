# A Task's Priority comes from its Track, and orders the Queue

Status: accepted, to be built with T-1260. Amends [ADR-0035](0035-agent-steps-run-in-parallel-and-conflicts-are-shown-not-prevented.md) (a Run going straight on to its next step no longer passes every older Run) and [ADR-0039](0039-a-run-on-a-blocked-task-waits-in-the-queue.md) (Runs take their turn by Priority first, then by when they were begun).

The Queue was strictly oldest first. With one file-changing Agent step at a time in a Project, a bug fix waited behind every feature begun before it, and behind all the remaining steps of the one that was running.

**A Priority is Urgent, High, Normal or Low. Each Track has one, and a Task has its Track's** unless you set another on the Task itself. Every Track starts as Normal, so the order changes only in a Project that asks for it. An untriaged Task is Normal. The Priority is the Task's, whichever Workflow runs on it. A Child Run has its Parent Run's, unless you set one on the Child Task.

**It decides only who gets a free place.** Within a Priority the oldest Run goes first. A running step is never stopped for a higher one, but between two steps a Run gives its place up to a Queued Run of higher Priority that could use it. A Run that can't start, or needs no place (At a Gate, Asking, blocked), holds back no other. The order is strict: a Low Run may wait for as long as higher ones keep coming.

**The levels mean the same in every Project**, so they are compared across Projects where the Agent step ceiling or the local limit is shared.

**It is worked out when the Queue is read, not kept on the Run**, so a change to a Track or a Task moves Runs that are already Queued.

**Only you set it.** An Agent can read a Task's Priority, and may propose those of Tracks in a Project's Draft ([ADR-0065](0065-agents-may-draft-a-projects-kinds-areas-and-tracks.md)), which you save.

## Considered Options

- **A Priority on each Task only**: you would set by hand what is nearly always a rule about the sort of work.
- **A Priority in the Workflow file**: Projects can share a file and still rank it differently.
- **Triage gives the Priority**: Triage describes and the Project's Tracks decide ([ADR-0061](0061-triage-assesses-and-a-projects-tracks-route.md)). Its Kind, Effort and Areas already lead to one. Whether it may suggest one for a single Task is left to T-1287.
- **The order of the Tracks as the ranking**: that order already decides which Track matches first.
- **Raising Runs that have waited long**: nothing would starve, but the order would be hard to predict. You can raise the Task instead.
- **A blocker taking the Priority of the Task it blocks**: the same. The blocked Run says what it waits for.
- **Lower Runs waiting until the higher ones are finished**: a bug fix At a Gate would leave the machine idle until you answered.
- **Sorting Next by Priority**: the order of its Cards is yours. Dispatching the Column still begins Runs in that order, which then counts within a Priority.
