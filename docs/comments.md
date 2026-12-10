# Comments

A Linked Task shows its Issue's **Comments** below its body, in the Task panel and under **Show details** in the [Focus view](focus-view.md#focus-view): oldest first, each with its author and date, with their [markdown rendered](markdown.md). Comments hidden on GitHub are left out, with a line saying how many there are. They are read-only.

cdeck reads them from GitHub (`GET /api/tasks/{id}/comments`) each time they come into view, and again on **Refresh comments**, never by itself and never during a Sync. A Start reads them too, for [the starting prompt](sessions.md#comments-in-the-starting-prompt). None are stored. A list is always complete, never partial: if GitHub can't be read in full, that place says why, above the list from an earlier read if there is one, which may be out of date. The rest of the Task works as usual.
