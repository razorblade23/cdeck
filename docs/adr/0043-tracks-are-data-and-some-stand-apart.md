# Tracks are data, and some stand apart

Status: superseded by [ADR-0061](0061-triage-assesses-and-a-projects-tracks-route.md).

Amends [ADR-0026](0026-a-track-picks-the-workflow-and-one-approval-carries-over.md).

ADR-0026 fixed four Tracks in the code: `trivial < small < large`, and `human` apart. A new kind of work, such as a question about the design of the interface, then needs a change to cdeck to get a Track and Workflow of its own.

The Tracks are now one list for all Projects, kept in cdeck's settings and changed in Settings by you alone; an Agent's request to change them is refused. The four built-in Tracks stay, with their names and handling, and only their descriptions can change. You may add Tracks, each with a name, a description and a place: in the size order or apart from it. An added Track's name can't change, as Runs and Workflow files refer to it. Each Project picks a Workflow per Track, as before.

Triage learns the Tracks from cdeck rather than its file: `{{ tracks }}` lists them with their descriptions, and a `track.value` field without an `enum` is given them as each Attempt starts. A Project is offered only the added Tracks it has picked a Workflow for, so a Track nobody prepared for is never chosen. A hand-written `enum` still works.

When a Run's move needs your go:

- Up the size order, as before, counting added Tracks in it.
- **To or from an added Track that stands apart**, as such a Track is a different kind of work rather than a size, and neither direction can be judged by size.
- Never from untriaged, and never to `human`, as before.

The other rules of ADR-0026 and ADR-0028 stay: an Approval carries over once, and a Track chosen on a local Backend waits for your Dispatch, though a move that needs the Gate still gets it.

## Consequences

- A Track can be removed only while no Task, in Done and archived Projects too, is on it and no Unfinished Run uses it. Removing it clears every Project's pick for it, and Workflow files that name it by hand become invalid. To retire a Track in use, clear its picks: Triage then stops offering it.
- A Step whose output names a Track removed while it worked fails, and can be retried.
- cdeck ships no Workflow for an added Track. A Triage file that lists its Tracks by hand never chooses one it leaves out, and Edit project warns of it.
