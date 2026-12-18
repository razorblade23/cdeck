# You can run a Parent Task's children in the order their blockers set

Amended by [ADR-0049](0049-an-agent-may-resolve-a-child-runs-blockers-conflict-and-no-gate-follows.md) (built): a Delegate step's `resolve:` lets an Agent resolve the Conflicts between blockers, with no Gate.

Amended by [ADR-0042](0042-cdeck-merges-a-pull-request-by-your-press-or-a-merge-step.md) (built): the confirmation can also cover merging the combined Pull request.

Status: accepted, all built. Amends ADR-0013, ADR-0020, ADR-0023, ADR-0024 and ADR-0029.

Amended by [ADR-0038](0038-an-agent-may-resolve-a-combine-steps-conflicts-and-a-gate-always-follows.md): when you confirm Run children you may let an Agent resolve the Conflicts of its Combine step, and a Gate then holds the Run until you answer. A Conflict between the blockers of a Child Task stays yours to resolve.

A skill such as `/to-tickets` leaves a Parent Task with `ready-for-agent` Child Tasks, each with any number of blockers. An Agent set those Labels, so none begins a Run (ADR-0036), and ADR-0024 can only carry out a list that a Run made itself, with at most one blocker for each item. **Run children**, an action on the Parent Task, carries out the whole graph after one confirmation.

**It is a Parent Run.** Run children begins a Run on the Parent Task that delegates its existing `ready-for-agent` Child Tasks, waits for them at a Join and combines their branches onto the Parent Task's branch (ADR-0029). You get one branch to review and open one draft Pull request from it. Merging that Pull request moves the combined Child Tasks to Done, and then the Parent Task if no Child Task is left open.

**Your confirmation is the Approval.** It shows the Child Tasks, their order and the Workflow they will run, and approves exactly the children, text and blockers it showed. What anyone changes or adds afterwards is not in it. You choose one Workflow there for the whole set, among those a Delegate step may name, so none that can change a Task's Track (ADR-0026). A Child Task blocked by one that is neither in the set nor in Done can't be carried out, and the confirmation says so.

**A blocker that has Completed lets the next one begin.** Within the Run, a Child Run waits until the Child Runs of all its blockers are Completed, not until you have merged them. A Failed blocker holds back those that depend on it until you Retry it, and a Cancelled one cancels them, as in ADR-0024. Children that don't depend on each other may run side by side, under the Agent step limit.

**A Child Task builds on all its blockers.** With one blocker its branch starts from that blocker's, as before. With several, cdeck starts from the first and merges the others in with git. A blocker whose work the branch already holds adds nothing. On a conflict the Child Run Fails, naming the branches and files, and nothing is left half merged. You resolve it in a Session and Retry. This lifts the limit of one blocker in ADR-0023 and ADR-0024, for a Breakdown as well (#478).

## Considered Options

- **Dispatching only the unblocked children, again and again**: needs nothing new, but the chain stops at every level of the graph until you come back.
- **Beginning a child when its blockers reach Done**: every child would start from merged code, but nothing unattended could get past the first level, as only you merge.
- **Letting an Agent's `ready-for-agent` begin a Run**: no confirmation at all, but an Agent would then approve its own work.
- **The Workflow of each child's Track**: fits the process to the child, but every child would need a Track first, and Child Runs would have to be allowed to Escalate.
- **Separate Runs with no Parent Run**: simpler to begin, but nothing would wait for them all or combine them, and you would review overlapping Pull requests.
- **An Agent that resolves merge conflicts**: fewer stops, but it would settle a disagreement between two others' work with nobody looking. For the Combine step, ADR-0038 later allows it with an opt-in and a Gate; between blockers ADR-0049 allows it, with an opt-in and no Gate.
- **Starting a child with several blockers from the default branch**: no merging, but it would not find the code it builds on.

## Consequences

- One confirmation can begin many Runs. The Plan limits and the step limits are what hold them back.
- The Parent Task has its one Unfinished Run for as long as the children take.
- Run children needs Parallel Sessions on, as every Child Run and the Combine step need a Worktree.
- A conflict between two blockers shows up when the child that needs both begins, earlier than the Combine step would find it.
- An Agent finishing tickets in a Session, as `/implement-spec` does, doesn't use any of this: it asks `cdeck task` for what is unblocked and finishes each one, and a Task is then Blocked or not by what is in Done.
