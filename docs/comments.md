# Comments

Every Task shows a **timeline** below its body, in the Task panel and under **Show details** in the [Focus view](focus-view.md#focus-view): its [Notes](#notes) and, for a Linked Task, its Issue's **Comments**, merged oldest first, each with its author and time and its [markdown rendered](markdown.md). A Note is marked **Note, only in cdeck**, and a Comment **GitHub**. The [Handoff note](handoff-notes.md) is not part of it and stays apart.

## Notes

A **Note** is a message on a Task, by you, an Agent or cdeck, kept in cdeck and never sent to GitHub. A Task may have many. **Add a note** writes one; **Edit** and **Delete** on a Note you can see change or remove it, in both the desktop and the phone layout. Editing keeps the Note's author and its place in the timeline, and shows **edited** beside its time. A Note takes at most 200,000 characters, enough for a spec; a longer one is refused. A Note belongs to its Task: it survives an Unlink, and goes when the Task is deleted.

An Agent, through `X-Cdeck-Author: agent` as `cdeck task` sends, may add Notes. The API refuses it editing or deleting one, with status 403, the reason `agent_forbidden` and a message that it may not edit or delete a Note. This is a record and no security boundary. The API is `GET` and `POST /api/tasks/{id}/notes`, and `PATCH` and `DELETE /api/notes/{id}`.

## Comments

Comments hidden on GitHub are left out, with a line saying how many there are. They are read-only.

cdeck reads them from GitHub (`GET /api/tasks/{id}/comments`) each time they come into view, and again on **Refresh comments**, never by itself and never during a Sync. A Start reads them too, for [the starting prompt](sessions.md#comments-in-the-starting-prompt). None are stored. A list is always complete, never partial: if GitHub can't be read in full, the timeline says why, above the Comments from an earlier read if there is one, which may be out of date. The Notes show regardless. The rest of the Task works as usual. A Local Task has no Comments to read.
