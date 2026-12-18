# The Breakdown fixes review findings in one parent step, rechecks once, and never fixes when a child was Cancelled

Status: accepted. Amends ADR-0029. It was numbered 0044 until it was renumbered because 0044 was taken twice.

Amended by [ADR-0045](0045-workflow-reviews-are-an-orchestrator-that-runs-the-two-axis-review-and-briefs-one-fixer.md) (built): the review is an orchestrator that runs `code-review` and judges each finding, and the `fix` step gets its `brief` and the `clean` or `fix` verdict instead of `gaps` and `findings`.

After the Combine step, the Breakdown's review reads the combined branch against the spec and reports `findings`, which you then had to fix by hand. `/implement-spec`, which the Breakdown mirrors, fixes every finding of its review in one implementer.

**A separate `fix` step, not a review that may write.** The `review` step stays read-only. Where it returns `gaps`, a `fix` Agent step that changes files fixes every finding in one go, on the combined branch in the Parent Task's Worktree, which Combine made. Its prompt tells it to commit: uncommitted work fails the Merge step with `merge_worktree_dirty`, and `nothing_committed` stays a check on Child Runs only. No Gate comes before it: your `go` at the plan Gate already approved Agents changing files. A `needs_info` asks in cdeck, as other steps do, and `partial` is reported, not failed.

**One recheck, then the full test suite.** A read-only `recheck` step reviews the fixed branch once, and the full test suite runs after it, on the fixed branch. The Merge step on that path runs only where the recheck found no gaps and the suite passed; otherwise a Notify says what was fixed and what is left, and you finish in a Session on the Parent Task. There is no further loop: Workflows are trees, and a second fix would hide a problem the first could not solve.

**Nothing is fixed when a child was Cancelled.** Its work is not on the combined branch, and a fix would rebuild it outside the plan you approved. That path is as before: the suite runs and a Notify names the Child Tasks left out.

A commit by `fix` is not taken for a moved branch: the Merge step compares the branch with where the newest Step that changes files left it, so no engine change was needed.

## Considered Options

- **Letting `review` change files**: one step fewer, but a review that fixes what it finds can't be told apart from one that found nothing, and the read-only review is what the recheck repeats.
- **One fix step per finding**: smaller steps, but findings overlap and each step would start cold on the same branch.
- **A Gate before `fix`**: one more stop for a change you already approved at the plan Gate.
- **Fixing and rechecking until the review matches**: Workflows have no loops, and a fix that fails twice needs a person.
