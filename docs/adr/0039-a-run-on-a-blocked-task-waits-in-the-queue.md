# A Run on a Blocked Task waits in the Queue

Status: accepted, all built. Amends ADR-0018, ADR-0026 and ADR-0036. Amended by [ADR-0040's addendum Your own act asks first](0040-a-waiting-run-needs-its-blockers-merged-not-only-done.md#addendum-your-own-act-asks-first): a `wontfix` that you set, or finish with, and that would Cancel a waiting Run asks first, and an Agent's is refused.

Amended by [ADR-0087](0087-a-tasks-priority-comes-from-its-track-and-orders-the-queue.md): once freed, a Run takes its turn by Priority first, then by when it was begun.

Blockers are how you say which Task goes after which, but cdeck refused a Dispatch on a Blocked Task and dropped a Label added to one. You had to come back after every merge to begin the next Task. Now the Run begins its wait at once: you set the blockers, Dispatch each Task, and each starts by itself when its turn comes.

**It is a Queued Run.** A Dispatch, **▷ Run**, a Trigger or a Follow-on Run on a Task that is held by a blocker makes a Run that is Queued and has reached no Step, not even a Gate or a Notify step. All Workflows wait alike, Triage and other read-only ones included. It is the Task's one Unfinished Run and you can Cancel it. It takes no place under any limit and holds up no other Run. Once freed it takes its turn by when it was begun, as any Queued Run does. ADR-0040 says what frees it.

**It holds what you approved.** The Run keeps the Task's text, Notes and Workflow file as they were when you Dispatched or added the Label (ADR-0013), however long it waits. Its page says if the Task's text has changed since.

**Blockers count until its first Step begins.** They are read afresh until then, so one added meanwhile holds the Run, and one that leaves Done holds it again. After that no blocker stops the Run, and Retry doesn't look at them.

**A dropped blocker Cancels it.** When a blocker reaches Done as `wontfix` while the Run waits, the work it was to build on will never exist. cdeck Cancels the Run at once, whatever its other blockers, and lists it as needing you. You may Dispatch again. Where your own act sets the `wontfix`, cdeck asks first (ADR-0040's addendum). A blocker already dropped when the Run was begun doesn't count, as you could see it then.

Child Runs are left out: they wait for the Child Runs of their blockers (ADR-0024, ADR-0037). Run children is still refused on a Blocked Parent Task.

## Considered Options

- **Refusing, as before**: never runs on text you approved days ago, but makes you the scheduler.
- **A scheduled Dispatch that becomes a Run later**: keeps "Run" for what has begun, but needs a second thing to list, Cancel and store, and the Queue would not show the whole plan.
- **Reading the text and the Workflow file when the Run starts**: the newest text, but nobody would have approved it.
- **Letting Triage run while the Task is Blocked**: gives the Track early, but judges code the blocker is about to change, and makes the rule differ by Workflow.
- **Starting anyway after a `wontfix` blocker**: that is what Blocked means for a Session, where you are there to see the warning. Nobody is there when a Run starts by itself.

## Consequences

- A Run can stay Unfinished for days. Meanwhile what an Unfinished Run refuses stays refused: changing the Task's Track, another Dispatch, and an Agent finishing the Task. Cancel the Run first.
- To give a waiting Run newer text, Cancel it and Dispatch again.
- A Label's occurrence is still dropped for every other reason in ADR-0018.
- Taking the Label off doesn't Cancel a waiting Run, as with any triggered Run.
- A Task that already has a branch keeps it as it is, so that branch may lack the blocker's work. The Run's page says so, and cdeck merges nothing into it.
