# Each Project counts its own Task numbers

Status: accepted, built (T-1016).

`T-42` was the id of a Task, counted across all Projects, so a new Project started at whatever number the others had reached. A Task now has a **number** besides its id, unique within its Project, and each Project counts its own: a new one starts at `T-1`, and two Projects may each have a `T-1`.

- **The id stays.** It is cdeck's own key: rows, tmux sessions, addresses of the API and pages, and everything stored about a Task go on using it. Every Task that existed keeps its number, which was its id.
- **A Project that existed continues above the highest id cdeck ever gave out** (SQLite's `sqlite_sequence`), not above its own highest number. The database can't tell which Project a deleted Task was in, so only this is sure to give no number out again.
- **The counter is a column on `project`, `next_task_number`.** Taking a number and raising the counter is one `UPDATE` in the transaction that creates the Task, made as the Task is inserted, so every path that makes a Task takes it. The unique index on `project_id` and `number` is the backstop.
- **A number is never given out again** after its Task is deleted: the counter only rises.

## Considered Options

- **The highest number in the Project plus one**: it gives the newest Task's number out again once that Task is deleted, and an old `T-42` in a text, a branch or a commit would then name another Task.
- **A counter table of its own**: one more thing to make with a Project and delete with it, for a single integer.
- **Numbering existing Projects from their own highest number**: the same reuse, for Tasks deleted before the counter.

## Consequences

- A Project can be [renumbered](../board.md#renumber) by the user (T-1017). Its old numbers are kept in `task_alias`, which the lookup by number reads and the counter passes over, so they are still never given to another Task.
- A number names a Task only together with its Project. What reads a `T-42` reads it in one Project, and where Tasks of several Projects are listed, each shows its Project's name.
- Projects that share a repository can give two branches the same name; the later one gets a number added, as for any taken branch name.
- A database restored from a backup counts from where the backup was, so it can give out again a number used since.
- An existing Project's numbers have a gap where the counting changed.
