# Your press of Merge waits for the checks too

Status: accepted, built (T-1266). Amends [ADR-0042](0042-cdeck-merges-a-pull-request-by-your-press-or-a-merge-step.md).

ADR-0042 had a press show the checks but not wait for them: you had the last word. In practice a press is made as soon as the work looks done, before CI has finished, and for a Task with no Pull request yet before any check has run. Red work then reached the default branch unless GitHub required the checks.

**A press waits for the checks of the commit it pushed, and merges only once they allow it.** It judges them as a Merge step does, with the same code: a failed check ends the wait at once and is named, "none" and "passed" count only after 60 seconds, skipped and neutral checks allow the merge, GitHub that can't be asked is never taken as passed, and the wait is given up after 60 minutes. Just before merging the branch is assessed afresh, so that what moved, closed, conflicts or got in the way meanwhile is not merged.

**The Project's Wait for checks setting covers both.** Off, neither a Merge step nor your press looks at checks. A menu on the dialog's **Merge** button offers **Merge without waiting for checks**, which keeps the last word with you, and only you.

**A wait can be given up.** **Stop waiting**, moving the Task to Done, deleting it and stopping cdeck each end it with nothing merged, and the Pull request stays open. Once the merge itself has begun it can't be stopped.

**The wait is kept in memory, like the rest of a press's progress** (ADR-0042). A restart forgets it and nothing resumes: you press Merge again. Storing it would mean merging, after a restart, on a press made who knows how long before.

## Consequences

- A repository with no CI waits about a minute at every press, unless the setting is off.
- CI that takes more than a minute to appear can still be merged past, as with a Merge step. So can checks a repository skips on drafts, if the real ones appear later than that after the draft is marked ready.
- While a press waits, no Run begins on the Task, for up to an hour.
- A waiting merge has a thread of its own and holds no transaction, so it holds up nothing else.
