# A Run may begin Child Runs that a Gate approved, and wait for them

A Workflow may hand the Tasks that a creating Issue step made (ADR-0023) to another Workflow, with two new kinds of Step:

- A **Delegate step** begins one Run of a named Workflow on each of those Tasks, such as `{ type: delegate, tasks: create-subtasks, workflow: implement, approved_by: plan-gate }`. Each such Run is a **Child Run** of the Run that began it, its **Parent Run**. The step succeeds once every Child Run is Queued.
- A **Join step** waits until every Child Run of a named Delegate step is Completed. A Child Run that Fails, or is Cancelled by cdeck, keeps the Parent Run waiting: you Retry it, or Cancel it yourself. The Join step's output is `outcome`, `completed` or `some_cancelled`, which a Condition may read, and the summary of each Child Run where its last Agent step's output has one.

A Run stays about exactly one Task. The parent waits on its own Task, and each child works on its own Task and Worktree.

## Approval

ADR-0013 lets only your Dispatch or your label begin a Run, and ADR-0018 forbids chaining Workflows. This adds a third Approval: your Answer at the Gate that a Delegate step names in `approved_by`. That Gate must be the one before the creating Issue step (ADR-0023), so the list you approve is the list the children work from. It must also name the Workflow the children will run in its message. A file whose `approved_by` names any other Step is invalid.

Approval covers exactly the Tasks that step created, in that Run, with the text cdeck wrote. A Child Run holds that text, not what the Issue says later. It is refused, like a triggered Run, if the Issue was edited between creation and the Child Run beginning, and it leaves a note on the Card. Nothing else the Parent Run does is an Approval, so labels still chain nothing.

A Child Run may not contain a Delegate step. The named Workflow must be valid and name the Project when the Delegate step runs, and a file where it doesn't fails that step. There is no recursion and no depth beyond one.

## Order and branches

Child Runs are Queued in list order behind the cap of one Agent step (ADR-0012) and the Plan threshold (ADR-0017), as any Run is. A Child Run whose item had `blocked_by` waits in the Queue until the Child Runs of its blockers are Completed. It holds up no other.

A Child Task's Worktree branch starts from its blocker's branch where it has exactly one blocker, and otherwise from the Parent Task's branch. So a chain of Children is a stack of branches, each building on the one before. An item with more than one blocker is refused by the creating Issue step until merging branches is decided.

## Considered Options

- **Letting cdeck's labels trigger the child Workflow**: no new Step kinds, but it is exactly the chaining ADR-0018 forbids, with no point where you see the list.
- **One Run working through every child in the parent's Worktree**: no new Approval, but one Task and one branch for many Issues, with no per-child Retry, Pull request or Card.
- **Approval by Dispatching each child yourself**: safe and needs nothing new, but the list was already approved at the Gate. Clicking eight times repeats it.
- **Ending the Parent Run once the children are Queued, with no Join**: simpler, but nothing could run after all children are done, such as a review over the whole stack.
- **Branching every child from the default branch**: no stacking, but a child that needs its blocker's code would not find it until you merge.
- **Merging branches for children with several blockers**: needed for real graphs, but merge conflicts in an unattended step need their own decision.

## Consequences

- A Parent Run can stay unfinished for hours, holding its Task's one unfinished Run.
- Cancelling a Parent Run cancels its unfinished Child Runs. Cancelling a child doesn't cancel the parent: its Join then has `some_cancelled`.
- Agent steps still run one at a time, so children run one after another however independent they are. Running them side by side would mean lifting ADR-0012's cap, which is a separate decision.
- A stacked child's draft Pull request (ADR-0020) targets the default branch, so it shows its blocker's commits too until the blocker is merged. You retarget it on GitHub.
- Every Child Run's code still deserves a stranger's-pull-request review (ADR-0013). Approving a list is not approving the code written from it.
- One Answer can now begin as many Runs as `max:` allows (ADR-0023). The Plan limits remain the real cap on how much work that is (ADR-0017).
