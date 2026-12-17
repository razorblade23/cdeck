# Only Issue steps write to GitHub

Amended by [ADR-0042](0042-cdeck-merges-a-pull-request-by-your-press-or-a-merge-step.md), not built yet: Merge, by your press or by a Merge step, is another write.

Since [ADR-0036](0036-cdeck-owns-the-work-and-github-is-an-intake.md), an Issue step only posts a comment: labels and creating moved to the Task step, which writes in cdeck, and Publish and the draft Pull request are the other writes. Where this says an Issue step adds or removes labels, that no longer holds.

cdeck's only writes to GitHub come from a Workflow's Issue step, which may add labels, remove labels and post a comment on the Issue of its Run's Task, and nothing else. An Agent step is to change nothing on GitHub: it returns what it would have written, even where its skill (such as `/triage`) would write by itself, because otherwise cdeck can't know what changed, guard against repeats or mark its comments. After writing, cdeck Syncs the Project, so the board still learns about Issues only through Sync, and ADR-0003's Column rule is unchanged.

## Considered Options

- **Let the Agent's skills write**: less to build, but cdeck is blind to what they did.
- **Closing Issues too**: closing as not planned removes the Task, possibly under its own Run, and the first pipeline does not need it.
- **Updating the Task's stored labels after a write**: quicker to show, but a second path from GitHub to the board.
- **A separate bot account**: would tell cdeck's comments apart by author, but needs its own credentials. cdeck writes through your `gh` login instead, and marks each comment with a visible line and a hidden marker.

## Consequences

- ADR-0013 enforces the rule for Agent steps by giving them no GitHub access.
- An Issue step writes nothing unless the Task is still Linked to the same open Issue and every label it names exists. It still overrides nothing you did to the labels, so an Issue can end up with two that contradict each other.
- A failed Issue step is neither retried by itself nor undone; you can retry its Run. Carrying it out again within the same Run is safe, as a comment already carrying that Run and Step's marker is not posted twice.
