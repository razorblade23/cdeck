# An Issue step may create sub-issues, from a list you approved

Status: accepted.

Superseded in part by [ADR-0036](0036-cdeck-owns-the-work-and-github-is-an-intake.md): an Issue step no longer creates sub-issues. A Task step with `create` makes the list into Child Tasks in cdeck instead, under the same rule that a Gate lies on every path before it. What is said here about writing Issues, links and Syncing no longer applies.

An Issue step may create new Issues as sub-issues of its Run's Issue, besides labelling and commenting on that Issue. This widens ADR-0010 by one write. The list comes from an earlier Agent step's output, such as `create: { from: decompose.subtasks, add: [ready-for-agent] }`, where `subtasks` is a required array field of that step's `output` and each item has a `title`, a `body` and optionally `blocked_by`, a single index of an earlier item in the same array. The Agent still changes nothing on GitHub: it returns the list, and cdeck writes it.

A creating Issue step is valid only when a Gate lies on every path between the Agent step that returns the list and the Issue step that creates it. The Gate shows the list as it will be written, and only the answer the file names, such as `go`, reaches the Issue step. A list nobody looked at never reaches GitHub, for the reason ADR-0013 gives for comments the Agent wrote.

cdeck creates the Issues in list order through your `gh` login, makes each a sub-issue of the Run's Issue, and adds a native "blocked by" link for an item's `blocked_by` index. An item has at most one blocker: a list with an item that has more is refused before anything is written, until merging branches is decided. Labels come only from the file's `add`, never from the output, so the Agent can't choose a label that approves a Run. Each body carries cdeck's visible line and a hidden marker naming the Run, the Step and the item's index. Before creating an item, cdeck looks among the parent's sub-issues for one with that marker and reuses it instead of creating a second, so carrying the step out again within the same Run creates nothing twice.

After writing, cdeck Syncs the Project as for any Issue step (ADR-0010). The step succeeds only once that Sync shows every created Issue as an open Linked Task, and its result lists them, in list order, with their Issue numbers and Task ids, for later steps such as a Delegate step (ADR-0024). A file may cap the list with `max:`, 8 unless said; a longer list fails the step before anything is written.

## Considered Options

- **Letting the Agent create Issues itself**: the skill already can, but cdeck would be blind to what it wrote and the Agent would need GitHub access, against ADR-0010 and ADR-0013.
- **Writing the list without a Gate**: one step fewer, but Issue text that strangers may have written would turn, unread, into Issues under your name, and into Runs once ADR-0024 applies.
- **Plain Issues with a `Part of #N` line**: works without sub-issues, but the parent's progress and the blocking links would be text that nothing reads. `docs/agents/issue-tracker.md` keeps that only as a fallback.
- **Blocking links by title**: easier for the Agent, but titles can repeat and change. Indexes into the same list can't point outside it.
- **Undoing created Issues when a later item fails**: tidy, but closing Issues was left out of ADR-0010 for good reason. A failed step can be retried, and the marker makes that safe.

## Consequences

- An Issue step can now write Issues that don't exist yet, so a mistaken Workflow can litter the repository. `max:` and the Gate are what limit it.
- A failed creating step may leave some Issues created and others not. Retrying the Run creates only the missing ones.
- The repository needs sub-issues and issue dependencies. Where either is unavailable, the step fails before writing and says which.
- You can edit a created Issue before its Run begins. What a Child Run holds is then decided by ADR-0024, not here: it holds the text cdeck wrote.
- Sync now meets Issues that cdeck itself created. They become Linked Tasks like any other. Their labels, written by cdeck, never fire a Trigger (ADR-0018).
