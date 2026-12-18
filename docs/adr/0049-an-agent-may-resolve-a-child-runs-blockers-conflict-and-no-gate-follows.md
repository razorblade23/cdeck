# An Agent may resolve a Child Run's blockers_conflict, and no Gate follows

Status: accepted. Amends ADR-0037 and ADR-0038.

ADR-0037 fails a Child Run whose blockers' branches clash, with `blockers_conflict`, and leaves the clash to you. ADR-0038 let an Agent resolve a Combine step's Conflicts, with a Gate always after, and kept `blockers_conflict` out of it because a Gate would hold up the middle of the graph. Then a breakdown stopped midway on a clash that was purely additive, which nothing but you could end.

**You opt in beforehand.** A Delegate step may have a `resolve:` block, with the same settings as a Combine step's. Each Child Run keeps a copy of it, fixed when the Run begins: editing the file later changes nothing for a Run that began. Without the copy the Child Run fails with `blockers_conflict` as ADR-0037 has it.

**A step of cdeck's own, with no Gate.** Where a merge of a blocker's branch conflicts, cdeck adds the step `cdeck:blockers`, labelled "Merging blockers", to the Run alone, just before its first step that changes files, and an Agent resolves the Conflict as it does for a Combine step: cdeck merges and commits, the Agent only edits files, one Attempt for each conflicting merge. The Agent can't ask. Nothing is shown to you before the Run goes on: no Gate, no Notification, nothing under Needs you. The Run page shows each Attempt with the merge it was for and the Agent's reason for each file.

**All or nothing.** If the Agent says it can't resolve it, gives up, or leaves markers or stray files, the step and the Child Run Fail with `blockers_conflict`, and the merges already resolved are put back too. The Worktree goes back to how it was before the merges, but only under ADR-0038's rule: only if the branch is exactly as cdeck or its running Attempt left it, never past a commit of yours. Otherwise it is left alone and the message names the commit it began at. A Conflict in a file no Agent may write (`.claude/`, `.codex/`, `.agents/`, `.mcp.json`) starts no Agent.

**The Run's `base` is the commit after the last merge,** so merge commits and what the Agent resolved never count as the Child Run's own work.

## Why no Gate

The Child Run's own tests, its review and the checks before its Merge verify the merge as they verify the rest of its work, so a Gate would add delay without safety. A Combine step's Resolution has nothing after it that checks it before others build on it, which is why it keeps its Gate.

## Considered options

- **A Gate after the step**: holds up the middle of the graph, which ADR-0038 turned down, and the blockers' work is checked later anyway.
- **Leaving it to you, as before**: a purely additive clash then stops a whole breakdown.

## Consequences

- A Retry of a Child Run that Failed at `cdeck:blockers` merges the blockers again from the start. The step it ended at stays as it ended; an Agent is started only if a merge still conflicts, and then in a new step with a number after its key (`cdeck:blockers:2`), so each try keeps its history. After a merge of yours, committed in a Session, there is no new step.
- Accept is offered for an Attempt that failed only with `refs_changed`, as for a Combine step, and is available exactly when Retry is. A commit of yours while the step waits is kept, files you leave fail it with `worktree_dirty` and any other move of the branch with `branch_moved`, all by the Combine step's own machinery (ADR-0038), which this step reuses. `branch_moved` is thus a reason a Child Run can fail with.
