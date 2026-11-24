# cdeck

A personal kanban board that tracks work across your Projects and, later, runs a Claude Code session behind each Task. Built for one user.

## Language

### Work

**Project**:
A repo you work on, tied to a local working directory and optionally to a GitHub repo.
_Avoid_: Repo, workspace

**Task**:
One unit of work within a Project. A Task belongs to the same Project for its whole life.
_Avoid_: Ticket, item, issue

**Card**:
How a Task appears on the board. "Moving a card" means moving its Task.

### Board

**Column**:
One of the four fixed stages a Task sits in: Now, Next, Later or Done.
_Avoid_: Lane, status, stage

**Now**:
The Column for what you are working on right now, across all Projects.

**Next**:
The Column for Tasks queued up to start soon, in priority order.

**Later**:
The Column for Tasks you intend to do but not soon.

**Done**:
The Column for finished Tasks.

**WIP limit**:
The rule that Now aims for one Task and refuses a third, counted across all Projects.
_Avoid_: Capacity, quota

**Swap**:
Moving a Task into a full Now by moving another Task out in the same step.

### Inbox

**Inbox**:
The single place, shared across Projects, where open Ideas wait to be dealt with. Not a Column.
_Avoid_: Backlog, triage queue

**Idea**:
Something noticed mid-work and dropped into the Inbox, maybe tied to a Project, not yet a Task.
_Avoid_: Capture, note, thought

**Promote**:
To mark an Idea as dealt with by turning it into one or more Tasks. A promoted Idea leaves the Inbox.

**Drop**:
To mark an Idea as not worth doing. A dropped Idea leaves the Inbox but is kept.
