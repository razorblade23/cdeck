# A Merge step's Conflict may be resolved by an Agent, and Agents are told of Parallel work

Status: accepted, not built yet. Amends ADR-0035 and ADR-0042. Follows the shape of ADR-0038, ADR-0048 and ADR-0049.

Tasks that don't build on each other start from the default branch and are merged one after another. When one merges, the others can conflict with the default branch, and nothing deals with that: the Merge step Fails with `merge_conflict`, the Merge button is refused, and you open a Session. Conflicts among the Child Tasks of one Parent Task already have an Agent (ADR-0038, ADR-0049).

The aim is that a Conflict seldom needs a Session, not that there is none: which files a Task touches isn't known for certain until it is built. Repair is therefore the main part, and avoidance makes it rarer.

## Decision

**A Merge step may resolve its Conflict.** With an opt-in `resolve:` block, a Merge step that meets a Conflict merges the default branch into the Task's branch and an Agent resolves it in the Task's Worktree. As in a Combine step, cdeck merges and commits, and the Agent only edits files. It can't ask. A new Conflict, where the default branch moved meanwhile, begins another round, up to `rounds` (1 to 3, default 2). A default branch that moved without a Conflict begins none.

**Only a tested Resolution is merged without you.** The commit that holds it must have passed the Verify commands in the block, or at least one check on GitHub. With neither, the resolved branch is kept, the step is Skipped with the reason, and the Task waits To review with its Merge button. No Gate follows, for ADR-0049's reason: something checks the result.

**All or nothing.** If the Agent can't resolve it, or the Verify commands still fail after their rounds, the step Fails with `merge_conflict` and the Agent's reason, and the branch is put back, never past a commit of yours. Once a Resolution is pushed it is not put back, as cdeck never forces a push: a check that then fails is `merge_check_failed`, as for any commit.

**Some files are only yours.** A Conflict in `.claude/`, `.codex/`, `.agents/`, `.mcp.json` or `.github/` starts no Agent.

**You can ask for it by hand.** Where Merge is refused for a Conflict, the dialog offers **Let an Agent resolve it**. It begins a Run of cdeck's own that resolves and tests, and leaves the merge to you. Your press is the consent, so it works on a branch made in a Session, but only with no live Session and a clean Worktree. cdeck never takes the default branch into such a branch by itself.

**Agents are told of Parallel work.** A prompt may name `{{ parallel_work }}`: the other unfinished Tasks of the same Project whose branches hold commits, each with its number, title and the files its branch really changes, read as the step starts. Planning steps name an overlap in what you approve, and steps that change files keep their edits to those files small. It holds nothing: ADR-0035's ruling against path holds stands. This part, Parallel work, is built.

## Considered Options

- **Holding a Run back until the other is merged**: turned down again, for ADR-0035's reasons. You may still add a blocker.
- **Taking in the default branch earlier, between steps**: it moves the same Conflict to an earlier point, may repeat it, and changes the code under a running Workflow.
- **A Gate after every Resolution**: simple and safe, but it needs you each time, which is what this is to end.
- **Merging an untested Resolution**: a Project with no CI would have an Agent's merge reach its default branch with nothing having run it.
- **Testing again whenever the default branch moved**: it would catch clean merges that break each other, at the cost of a suite run for each merge. It can be added later.
- **Declared files instead of changed ones**: known sooner, but they are guesses, and a step that declared nothing would look like no overlap.

ADR-0035 also turned down telling read-only steps of other Runs, as the list goes stale and puts other Issues' text into every prompt. Here only a prompt that names it gets it, it holds titles and paths but no Task's text, and nothing acts on it: a stale list costs a hint, not a wrong merge.

## Consequences

- Two Runs begun together don't see each other, as neither branch holds anything yet. Their Conflict is left to the Merge step.
- Clean merges that break each other are still not found.
- The shipped Workflows turn `resolve: {}` on, but can't know a Project's test commands. A Project with no checks on GitHub needs Verify commands in its own files for merges without you.
- A Resolution is never seen by the Workflow's review step, which ran before it. The Run page shows it, with the Agent's reason for each file.
