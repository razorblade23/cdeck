# A Run may begin Child Runs that a Gate approved, and wait for them

Status: accepted.

Amended by ADR-0047: a Retry of a Parent Run cancelled At its Join brings back the Child Runs its Cancel took with it.

Amended by ADR-0036 and ADR-0037: the Child Tasks come from a Task step that creates them in cdeck, not from an Issue step that creates Sub-issues, and a Child Task may have any number of blockers, all of which it builds on. You may also carry out existing Child Tasks with Run children.

A Workflow may hand the Tasks that a creating Issue step made (ADR-0023) to another Workflow, with two new kinds of Step:

- A **Delegate step** begins one Run of a named Workflow on each of those Tasks, such as `{ type: delegate, tasks: create-subtasks, workflow: implement, approved_by: plan-gate }`. Each such Run is a **Child Run** of the Run that began it, its **Parent Run**. The step succeeds once every Child Run is Queued.
- A **Join step** waits until every Child Run of a named Delegate step is Completed or Cancelled. A Child Run that Fails keeps the Parent Run waiting: you Retry it, or Cancel it yourself. A Child Run that is Asking keeps it waiting too: the child's own Notification is how you are asked, and the Join has no special case for it. The Join step's output is `outcome`, `completed` if every Child Run Completed or `some_cancelled` if any was Cancelled, by you or by cdeck (for instance because its Task reached Done), which a Condition may read, and the summary of each Child Run where its last Agent step's output has one.

A Parent Run on a Join step is **At a Join**. It is an unfinished state, so the one unfinished Run per Task rule covers it, but it takes no place under the Agent-step cap (ADR-0012): it runs nothing, and must not hold up its children or any other Run.

A Run stays about exactly one Task. The parent waits on its own Task, and each child works on its own Task and Worktree.

## Approval

ADR-0013 lets only your Dispatch or your label begin a Run, and ADR-0018 forbids chaining Workflows. This adds a third Approval: your Answer at the Gate that a Delegate step names in `approved_by`. That Gate must be the one before the creating Issue step (ADR-0023), so the list you approve is the list the children work from. cdeck itself shows, at any Gate that a Delegate step names in `approved_by`, the Workflow the children will run and the list as it will be written, so the file's message needn't name the Workflow and nothing checks its text. A file whose `approved_by` names any other Step is invalid.

Approval covers exactly the Tasks that step created, in that Run, with the text cdeck wrote. A Child Run holds that text, not what the Issue says later. If the Issue was edited between creation and the Child Run beginning, the Child Run still begins and leaves a note on its Card saying so: fixing a typo doesn't kill a queued child, but you see the change. Nothing else the Parent Run does is an Approval, so labels still chain nothing.

A Child Run may not contain a Delegate step. The named Workflow must be valid and name the Project when the Delegate step runs, and a file where it doesn't fails that step. There is no recursion and no depth beyond one.

## Order and branches

Child Runs are Queued in list order behind the cap of one Agent step (ADR-0012) and the Plan threshold (ADR-0017), as any Run is. A Child Run whose item had `blocked_by` waits in the Queue until the Child Runs of its blockers are Completed. It holds up no other. If a blocker is Cancelled the child can never build on it, so it is Cancelled too, and so are those stacked on it; a Failed blocker holds its child until you Retry it.

A Child Task's Worktree branch starts from its blocker's branch tip where it has a blocker, read when the child's Worktree is created and recorded on the Run as its base. If that branch is gone, or no longer contains the tip of the blocker's Completed Run, the child's step fails: there is no fallback to the default branch, so a child never silently loses the code it builds on. A child without a blocker branches from the default branch, as every Task does, because the Parent Task has no branch. So a chain of Children is a stack of branches, each building on the one before. An item with more than one blocker is refused by the creating Issue step until merging branches is decided.

cdeck never commits for you. The child Workflow's implementing Agent commits its work, and a Child Run that Completes with nothing ahead of its base counts as Failed, so stacking never builds on an empty branch, and the Failed child holds the Join until you Retry it.

## Considered Options

- **Letting cdeck's labels trigger the child Workflow**: no new Step kinds, but it is exactly the chaining ADR-0018 forbids, with no point where you see the list.
- **One Run working through every child in the parent's Worktree**: no new Approval, but one Task and one branch for many Issues, with no per-child Retry, Pull request or Card.
- **Approval by Dispatching each child yourself**: safe and needs nothing new, but the list was already approved at the Gate. Clicking eight times repeats it.
- **Ending the Parent Run once the children are Queued, with no Join**: simpler, but nothing could run after all children are done, such as a review over the whole stack.
- **Falling back to the default branch when a blocker's branch is gone**: the child would run, but without the code it builds on, and nothing would say so.
- **Refusing a Child Run whose Issue was edited**: safe, but a typo fix would kill a queued child. It holds cdeck's text anyway, so a note suffices.
- **Branching every child from the default branch**: no stacking, but a child that needs its blocker's code would not find it until you merge.
- **Merging branches for children with several blockers**: needed for real graphs, but merge conflicts in an unattended step need their own decision.

## Consequences

- A Parent Run can stay At a Join for hours, holding its Task's one unfinished Run.
- Cancelling a Parent Run cancels its unfinished Child Runs. Cancelling a child doesn't cancel the parent: its Join then has `some_cancelled`, and so it does when cdeck cancels a child. A Child Run stacked on a Cancelled one is cancelled with it, so the Join is never held by a child that waits for a blocker that will not Complete. Only a Failed child holds the Join.
- Agent steps still run one at a time, so children run one after another however independent they are. Running them side by side would mean lifting ADR-0012's cap, which is a separate decision.
- A stacked child's draft Pull request (ADR-0020) targets the default branch, so it shows its blocker's commits too until the blocker is merged. You retarget it on GitHub.
- Every Child Run's code still deserves a stranger's-pull-request review (ADR-0013). Approving a list is not approving the code written from it.
- One Answer can now begin as many Runs as `max:` allows (ADR-0023). The Plan limits remain the real cap on how much work that is (ADR-0017).
