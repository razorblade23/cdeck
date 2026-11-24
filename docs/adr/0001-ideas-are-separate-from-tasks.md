# Ideas are separate from Tasks

The Inbox holds Ideas, not Tasks. An Idea is raw text with an optional Project and a state (open, promoted or dropped). Promoting an Idea creates one or more Tasks that record which Idea they came from. We rejected the simpler model, where an Inbox entry is a Task with no Project and no Column yet. An Idea is often not a unit of work: it may belong to no Project, or split into several Tasks. Keeping Ideas separate means every Task always has a Project and a Column.

## Considered Options

- **Inbox entry is an unsorted Task** (as first written in `project_plan.md`): one entity, and sorting is just an edit. Rejected because every Task rule would need an "unless it's in the Inbox" exception, and one Idea could not become several Tasks.
