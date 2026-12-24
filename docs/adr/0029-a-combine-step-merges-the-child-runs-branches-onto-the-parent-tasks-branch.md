# A Combine step merges the Child Runs' branches onto the Parent Task's branch

Status: accepted. Amended by [ADR-0067](0067-a-step-may-write-the-pull-requests-description.md): the Pull request's body ends with the summaries of the steps that changed files, or is what a step wrote.

Amended by [ADR-0042](0042-cdeck-merges-a-pull-request-by-your-press-or-a-merge-step.md) (built): a Merge step may follow the Combine step and open and merge its Pull request. Amended by [ADR-0038](0038-an-agent-may-resolve-a-combine-steps-conflicts-and-a-gate-always-follows.md) (built): where you opted in beforehand, an Agent may resolve the step's Conflicts, and a Gate then holds the Run until you answer. Without the opt-in the step fails on a Conflict as described here. Amended by ADR-0037: Run children ends in a Combine step, and merging its Pull request moves the combined Child Tasks to Done. Amended by [ADR-0046](0046-the-breakdown-fixes-review-findings-in-one-parent-step.md) (built): after the Combine step, the Breakdown fixes the review's findings on the combined branch in one step and reviews it once more, never where a child was Cancelled.

A Breakdown ends with one branch per Sub-issue (ADR-0024), so you open and review one draft Pull request per Child Run. Stacked ones overlap, because each one targets the default branch. ADR-0024 left merging branches for later, because conflicts in an unattended step needed their own decision. This is that decision, for the end of a Parent Run only. One Run's Agent steps already share one branch, so nothing else needs it.

A **Combine step**, `{ type: combine, join: wait }`, names a Join step that comes before it on every path, and through it the Join's Delegate step. A Workflow without a Delegate step can't have one, and Child Runs can't either. cdeck carries it out itself with git, with no Agent:

- **Onto the Parent Task's branch.** If the Parent Task has no Worktree, the step makes one by the usual rule, from the freshly fetched default branch (ADR-0008), so the Parent Task now gets a branch. If it already has one, the step builds on the commits already there and keeps them. It fails with `worktree_dirty` when the Worktree has uncommitted or untracked files, because cdeck never commits, stashes or discards for you.
- **Only Completed children.** Cancelled children are left out. Stacking already cancels any child stacked on a Cancelled one, so the Completed children are always a consistent set. The output lists `combined` and `left_out`. A Workflow that would rather not go on with `some_cancelled` puts a Condition on the Join's `outcome` before the step. A Failed child can't be left out, because it holds the Join.
- **By merge.** For each Completed child whose branch tip no other Completed child's branch contains, in list order, the step runs `git merge` into the Parent Task's branch, and fast-forwards where it can. A single chain therefore gives a linear history. Nothing is rebased, cherry-picked or squashed, and no child's branch is touched.
- **All or nothing.** On a conflict the step aborts and leaves the Parent Task's branch and Worktree as they were before it began. It fails with `combine_conflict`, which names the two branches and the conflicting files. A Retry succeeds without doing anything if the branch already holds every tip. So you can resolve the conflict by hand, in a Session on the Parent Task, and then Retry.

Nothing is pushed and nothing is written to GitHub, so the step needs no Gate. You still open the one draft Pull request yourself, from the button on the Parent Task (ADR-0020). This amends only what ADR-0020's dialog pre-fills, for a Task whose latest Run has a Completed Combine step. The pre-filled body holds:

- `Closes #N` for the Parent Task's Issue and for each combined Sub-issue
- a list of those Sub-issues by title
- the left-out ones under "Not included", with no `Closes`
- the summary from the latest Agent step, as before

Merging that Pull request closes them all at once. Sync then moves their Cards to Done (ADR-0003).

The Child Tasks stay as they were. Their branches, Worktrees and Pull request buttons are untouched, so you can still ship one piece on its own.

## Considered Options

- **An option on the Join (`combine: true`)**: one Step fewer, but nothing could sit between waiting and combining, such as a Condition on `outcome`.
- **An Agent step told to merge**: it could resolve conflicts itself, but it would write resolutions nobody asked for. ADR-0013 also fails a step after which a branch other than its Task's has changed. Letting an Agent resolve a conflict after this step fails is a follow-up decision.
- **Built into the end of every Parent Run**: no file change, but a Workflow could no longer choose to stop at a stack of branches.
- **Combining onto a new Task**: a clean branch, but it needs an Issue (another GitHub write) or a Local Task with nothing to close and no Card of its own in the Breakdown.
- **Rebase, cherry-pick or squash**: a tidier history, but they copy commits. A child's own Pull request would then never show as merged, and squashing loses the per-Sub-issue history the review reads.
- **Failing when any child was Cancelled**: simpler, but it throws good work away. A Condition can still choose to stop.
- **Leaving a conflicted merge in the Worktree for you to finish**: no Retry needed, but the Worktree would hold unfinished work in an unattended Run, and the Parent Task's branch would no longer match a known state.
- **A Pull request Step, or pushing the branch**: what ADR-0020 already turned down. Nobody would have read the code.

## Consequences

- A Parent Task can now have a Worktree and a branch, so a Breakdown needs Parallel Sessions on even where only its parent's steps would run. `breakdown.yaml` needs that already.
- A read-only Agent step after the Combine step, such as the Breakdown review, runs in the Parent Task's Worktree, so it reads exactly what the Pull request will hold.
- Merging the branches is now possible, but children with several blockers stay refused by the creating Issue step. Lifting that is its own decision.
- Each Child Run's code still deserves a stranger's-pull-request review (ADR-0013). Reviewing one Pull request instead of N doesn't make it a lighter review.
- A new Parent Worktree starts from the default branch as it is when the step runs, so changes merged there since the children branched surface as a `combine_conflict`. Changes merged after the step surface on GitHub, as for any Pull request.
