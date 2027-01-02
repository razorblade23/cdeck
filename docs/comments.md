# Comments

Every Task shows a **timeline** below its body, in the Task panel and under **Show details** in the [Focus view](focus-view.md#focus-view): its [Notes](#notes) and, for a Linked Task, its Issue's **Comments**, merged oldest first, each with its author and time and its [markdown rendered](markdown.md). A Note is marked with its number and **only in cdeck**, as **Note 241, only in cdeck**, then its [Category](#categories-and-superseded-notes) if it has one, and a Comment is marked **GitHub**. The [Handoff note](handoff-notes.md) is not part of it and stays apart.

A long Note or Comment shows its first 5 lines, fading out, with **Show all** under it, and **Show less** shortens it again. One only a line or two longer shows whole. Otherwise it works as [the Task's long body](board.md#the-task-panel) does: following a link into the hidden part, reaching that part with the keyboard, or opening a `<details>` in it, shows all of it. A Note's **Show all** comes before its **Edit**, **Mark superseded** and **Delete**. While a Note is edited, the editor holds all of its text, and once it is saved or cancelled it starts shortened again.

With 3 Comments or more, only the newest shows, in its place among the Notes, which all show unless you [filter them](#in-the-timeline). Above the timeline, **Show 11 earlier Comments** brings the others back in their places, and **Hide earlier Comments** takes them away again. With 1 or 2, all show. What you show stays so while the Task is open, through **Refresh comments** and live updates too, and is not remembered.

## Notes

A **Note** is a message on a Task, by you, an Agent or cdeck, kept in cdeck and never sent to GitHub. A Task may have many. **Add a note** writes one; **Edit** and **Delete** on a Note you can see change or remove it, in both the desktop and the phone layout. Editing keeps the Note's author and its place in the timeline, and shows **edited** beside its time. A Note takes at most 200,000 characters, enough for a spec; a longer one is refused. A Note belongs to its Task: it survives an Unlink, and goes when the Task is deleted.

An Agent, through `X-Cdeck-Author: agent` as `cdeck task` sends, may add Notes. The API refuses it editing or deleting one, with status 403, the reason `agent_forbidden` and a message that it may not edit or delete a Note. This is a record and no security boundary. The API is `GET` and `POST /api/tasks/{id}/notes`, `GET`, `PATCH` and `DELETE /api/notes/{id}` and `PATCH /api/notes/{id}/mark`.

## Categories and Superseded Notes

A Note has at most one **Category**, and can be **Superseded** ([ADR-0084](adr/0084-a-note-has-a-category-and-can-be-superseded.md)). Both are set and read [in the timeline](#in-the-timeline), through the API and with [`cdeck task`](task-command.md#note-categories-and-superseded-notes).
A Run holds them with the text it was approved with, and gives its Steps only current Notes (see [`{{ task }}`](workflows/spec.md)).

| Category | Holds | Set by |
| --- | --- | --- |
| `spec` | What is to be built | anyone |
| `brief` | Instructions for the Agent that implements it | anyone |
| `decision` | What was settled and why | anyone |
| `research` | What an experiment, a prototype, an investigation or a diagnosis found | anyone |
| `report` | What was done: built, merged, left over | anyone |
| `triage` | What Triage found out about the Task ([ADR-0089](adr/0089-triage-reads-the-code-and-may-suggest-closing-a-task.md)) | anyone |
| `continuation` | The handoff of [Continue fresh](sessions.md#writing-the-continuation-note) | cdeck only |
| `carry-over` | [Your Answers, passed to the next Run](workflows/tracks.md#the-carry-over-note) | cdeck only |

A Note without one is a **plain** Note (`plain` where a command or a request names it). The list is the same in every Project.

- You may change the Category of any Note, except to or from `continuation` or `carry-over`. An Agent may do so only on Notes by Agents.
- A Note is Superseded by one Note or one Task of the same Project. One that is not is **current**. Refused: a Note by itself, by its own Task, by a Note or Task of another Project, and marks of Notes by Notes that would form a circle. Only circles of Notes are refused: two Notes on two Tasks may each be superseded by the other's Task, as they can be about different things.
- You may mark any Note and undo any mark. An Agent may mark only Notes by Agents or cdeck, and may neither undo nor change a mark of yours.
- Who set the mark (you, an Agent or cdeck) and since when the Note has been Superseded are kept; pointing a mark at something else keeps that time, and taking the mark off forgets it. Marking, and changing a Category, change neither the Note's text, author, time nor "edited".
- When what superseded a Note is deleted (a Note, or a Task with its Notes), the Note is current again. The question that deletes it names the Notes that come back.
- cdeck writes a Continuation Note as `continuation` and marks the earlier current ones of the Task as Superseded by it, a Carry-over Note as `carry-over` (these don't supersede each other) and the Note of [**Merge anyway**](worktrees.md#merging-a-task) as `report`.
- A Workflow's Task step may give its Note a Category and have it supersede the earlier ones ([`category` and `supersedes`](workflows/spec.md#a-task-steps-category-and-supersedes)), and an Agent or Model step may narrow the Notes it is given ([`notes`](workflows/spec.md#the-notes-a-step-is-given-adr-0084)).

A read of a Note gives `category` (null for a plain one), `superseded` (null for a current one, else `note_id`, which is null where a Task superseded it, `task_id` and `task_number` of the superseding Task or of the superseding Note's Task, `marked_by`, and `marked_at`, since when it has been Superseded) and `supersedes`, the Notes it superseded.
`POST /api/tasks/{id}/notes` takes `category` and `supersedes`, a list of Note numbers; if one can't be marked, the request is refused and no Note is added.
`PATCH /api/notes/{id}`, yours alone, takes `category` beside the text.
`PATCH /api/notes/{id}/mark` changes nothing but the Category and the mark: `category`, and one of `superseded_by_note_id`, `superseded_by_task_id` or `current: true`.
`GET /api/tasks/{id}/notes-coming-back` gives the Notes that deleting the Task would make current, with its Child Tasks kept (`keep`) or deleted (`delete`).

### In the timeline

A current Note shows its number and its Category, a plain one no Category. A Superseded Note stays in its place as one grey line, such as **Note 241 · Spec · superseded by** and then a link: **Note 245**, **Note 245 of T-99** where that Note is on another Task, or **T-99** where a Task superseded it. A press on the line opens the Note, and another folds it. The link to a Note of this Task goes to it, dropping a filter that hides it; the other two open that Task.

With Notes of two or more Categories on the Task, filters stand above the timeline: one for each Category there, and **Plain** where a Note has none. Press one or more to show only those Notes, and again to let go. Comments have no Category, so they are left out meanwhile, and a line says what is shown. A Note you are writing in stays shown, and no filter loses what you typed. Filters are not remembered.

The form of a new or edited Note has a **Category**, **Plain** by default. `continuation` and `carry-over` are not offered, and a Note that has one keeps it. Changing only the Category does not mark the Note as edited.

**Mark superseded** on a current Note asks what supersedes it: a Note's number, such as `245`, or a Task of the Project, such as `T-99`. A refusal is shown under the field, which keeps what you typed. Open a Superseded Note for **Mark current**, which takes the mark off.

Where a Task is read before you take it on, [in Intake](board.md#a-task-in-intake-opened), Superseded Notes show in full under their line and there are no filters, as nothing is left out there.

## Comments

Comments hidden on GitHub are left out, with a line saying how many there are. They are read-only.

cdeck reads them from GitHub (`GET /api/tasks/{id}/comments`) each time they come into view, and again on **Refresh comments**, never during a Sync, and by itself only when it [reads ahead](board.md#intake-on-the-board) for Intake. A Start reads them too, for [the starting prompt](sessions.md#comments-in-the-starting-prompt). None are stored in the database; those of Tasks in Intake are kept in memory, as below. A list is always complete, never partial: if GitHub can't be read in full, the timeline says why, above the Comments from an earlier read if there is one, which may be out of date. The Notes show regardless. The rest of the Task works as usual. A Local Task has no Comments to read.

A Linked Task [in Intake](board.md#a-task-in-intake-opened) that you can take on gets them from the reading its text comes from (`GET /api/tasks/{id}/take-on`), so that what you approve is what is on screen: its Issue and its Comments are read once each, and **Refresh comments** reads both again, changing the text and the timeline together. cdeck keeps that Issue and its Comments in memory, never in the database, by repo and Issue number, until the Task leaves Intake, is put under another Parent Task or is linked to another Issue, or cdeck is restarted. It also [reads them ahead](board.md#intake-on-the-board) as you open Intake. Opened again, or for the first time after that, the Task shows them at once and they are [checked against GitHub](workflows/using.md#take-on-and-turn-down) behind it. If that reading is refused because the Issue is no longer open, the Comments are read by themselves as above. A Child Task that is in Intake with its Parent Task has no such reading, and its Comments are read as above. Once a Task leaves Intake while it is open, its Comments are read again, with those already shown meanwhile.
