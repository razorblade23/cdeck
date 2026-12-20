# Tracks

How much process a Task gets is set once per Project, not per Run. Each Task has a **Track**, and
each Project picks the Workflow that every Track runs. Decisions and their reasons are in
[ADR-0026](../adr/0026-a-track-picks-the-workflow-and-one-approval-carries-over.md). Terms are
those of `GLOSSARY.md`.

## The Tracks

| Track | Meant for | Workflow |
| --- | --- | --- |
| *untriaged* | a Task nobody has sorted yet | the Project's **Triage** Workflow |
| `trivial` | a typo or one-line fix an Agent can just do | the Project's pick, typically without a Gate |
| `small` | a change that needs a brief, then an Agent | the Project's pick, typically one Gate on the brief |
| `large` | a Task too big for one step: the [Breakdown](breakdown.md) | the Project's pick |
| `human` | work for you, not an Agent | none: a Notification only |

`trivial`, `small` and `large` are ordered: moving towards `large` is moving **up**. `human` stands
apart. Moving to it is never up.

### Tracks you add

The Tracks are one list for all Projects, in **Settings → Tracks** ([ADR-0043](../adr/0043-tracks-are-data-and-some-stand-apart.md)).
You may add one, such as `design`, with a name, a description of what it is for, and a place: in the
size order (before or after any Track there), or apart from it. The four above are built in: only
their descriptions can be changed. An added Track's name can't be changed later, as Runs and
Workflow files refer to it; its description and place can, and a changed place applies to later
moves. A name has lowercase letters, digits and hyphens, starts with a letter, has at most 24
characters, and is not `triage` or `untriaged`. A description has at most 300 characters.

Each Project picks a Workflow for an added Track in Edit project, as for the others. Triage is
offered an added Track only in a Project that has picked one; Settings says so of a Track no Project
has. A Track can be removed only while no Task is on it, in Done and in archived Projects too, and
no Unfinished Run uses it; the refusal names them. Removing it clears every Project's pick for it.
To only stop Triage using a Track, clear its Workflow in each Project.

**How Triage learns them.** `{{ tracks }}` in a prompt gives one `name: description` line for each
Track the Project may get: the four built-in ones and each added one it has a pick for. The field
`track.value` names may be a plain required text field: cdeck gives it the same Tracks as an
`enum` when each Attempt starts. A Triage file that lists its Tracks in an `enum` by hand still
works, but never chooses a Track it leaves out, and Edit project warns of it. To change such a file,
the one edit is: remove the `enum:` line of its Track field, and put `{{ tracks }}` in its prompt.

### Kinds (ADR-0061, being built)

Beside the Tracks there is one list of **Kinds** for all Projects, at `/api/kinds`, which will
replace the Tracks list when Triage sets a Task's Assessment. It starts as `technical` and `human`,
each with a default description; their names stay and they can't be removed, but their
descriptions can change. You may add more, each with a name and a description under the same rules
as a Track's name and description. An Agent's request to add, edit or remove one is refused
(`agent_forbidden`). Removing a Kind that is in use is refused, naming up to three users of it.
Nothing uses a Kind yet.

## The Project's picks

A Project's settings have one picker each for Triage, `trivial`, `small` and `large`, each listing
the Workflows that name the Project. The Gates a Track has are the Gates of the Workflow picked for
it: to trust a Track more, pick or edit a Workflow with fewer Gates.

A Track can't run when its picker is empty, or when its Workflow is invalid or no longer names the
Project when a Run would begin. Its Cards then say why, and nothing falls back to another Workflow.
Renaming or deleting a picked file empties the picker, and the Project shows a warning.

This applies to a file renamed or deleted through the web: every pick of any Project that names it
(Triage or any Track) is emptied, and the Project's settings show a warning saying which picks were
cleared and why. The warning stays until a pick is next changed and saved. Picks naming other
Workflows are untouched. A file removed or renamed outside cdeck is not noticed until a Run would
begin: its pick stays, and the Track shows as refused with the reason on the Card, with nothing
falling back to another Workflow.

## The Project's Areas

Each Project has its own ordered list of Areas, a name and a description each, empty until you add some (ADR-0061). They differ from Project to Project: one repository's `finance` is another's `billing`. A name follows the rules of a Track's name: lowercase letters, digits and hyphens, starting with a letter, at most 24 characters, never `triage` or `untriaged`, and each once in the Project. A description has at most 300 characters.

The Project API reads them as `areas` and saves them whole, in the given order, with `PATCH /api/projects/{id}` (`areas`); an invalid list is refused with its reason (`area_name_invalid`, `area_name_taken`, `area_description_empty`, `area_description_too_long`). Only you may save them: an Agent is refused with `agent_forbidden`. A list that drops an Area something uses is refused (`area_in_use`) naming up to three users. Nothing uses an Area yet; later the Assessments of Tasks (Done ones and those of archived Projects too) and the Project's Track rules will.

## Setting and changing a Track

- **Triage** sets the first Track. Its Agent step declares `track:` (see the
  [spec](spec.md#tracks-adr-0026)), and when its output names a Track, the Run ends there as
  Completed and the Track's Workflow begins as a new Run.
- **An Agent step may Escalate** a Task with the same declaration, typically on an `escalate`
  outcome with a Track and a reason. The Run ends at that step.
- **You may override** it on the Card while the Task has no Unfinished Run: set it, change it, or
  clear it back to untriaged, which skips or repeats triage. An override begins nothing and is
  recorded with the source `override` (shown as set by you), with an optional reason.

### The Carry-over Note

When a Run ends by setting or changing the Track (Triage's first Track, a move up after `go`, a
move down, or a move to `human`), cdeck writes a Note on the Task, by
`cdeck`, which the Follow-on Run holds ([ADR-0059](../adr/0059-a-follow-on-run-holds-the-notes-its-chain-wrote-and-no-others.md)).
It opens with a fixed line telling Agents to treat what follows as settled and not ask it again,
only about what is new or naming the Answer they revisit and why (worded for Triage as "Answered
while this Task was triaged as <track>"). Then come the reason the Track changed, and, oldest
first by time (an Attempt by when it ended, a Gate by when it settled, ties by Step position), each Steering message of the Run, Delivered or not, as `Steering (step <key>): ...`, each
Asking round of the Run that has an Answer as `Asked (step <key>): ...` and
`Answered: ...` ("Go with recommended" as given), and each Gate note as
`Note at Gate <key> (<answer>): ...`, including the Gate cdeck adds on a move up. Rounds carried
on without an Answer are left out. A Steering message comes just before the round its Attempt
ended in.

It is written even where no Follow-on Run begins (a Track chosen on a local Backend, or a move to
`human`): it is your record, and a Dispatch later reads the Task and holds it. None is written when the Run had no Answer, Gate note or Steering message and did not Escalate (a
Triage that asked nothing), or after `no` at the Escalate Gate, where no Follow-on Run begins. Over a chain
each Run adds its own Note.

The Track is kept only in cdeck. Nothing writes it to GitHub, and labels on the Issue don't change
it.

## What approves the next Run

The Run page of a Run that ended with a Track change shows "from → to" and the reason, and links
the ending Run and the follow-on Run to each other. A follow-on Run holds the Issue text of the Run
before it, plus the Notes that Run wrote (its Task steps' Notes, after the Notes it already held), and
no other Note added since: not yours, a Session's or an outside Agent's. Over a chain the Notes add
up (ADR-0059). It records its Track, what set it (`triage` for an untriaged Task, otherwise `escalation`)
and which Run's Approval it carries over. If the Task became Blocked during the Run before it, the follow-on Run waits in the Queue for the blockers, as a Dispatch does (see [Queued Runs](using.md#queued-runs)). If the Project's pick for the new Track is empty or
unusable, the Track still changes, no Run begins, and the Card shows why. A Trigger on the Triage
Workflow carries its Approval over like a Dispatch does. The model chosen at `▷ Run` or Dispatch,
with the Agent it was chosen for, carries over to the follow-on Run too, unchanged, whether the Approval carried over or your `go` at the Gate
begins it. A `track:` that names an `overlaps` field adds `Overlaps open #12, #34.` to the reason when that list is not empty, as an advisory hint.

| Change made by a Run | Gate | The next Run is approved by |
| --- | --- | --- |
| untriaged → any Track | no | the ending Run's own Approval |
| down, such as `large` → `small` | no | the ending Run's own Approval |
| up, such as `trivial` → `small`; added Tracks in the size order count | **yes**, one cdeck adds | your `go` at that Gate |
| to or from an added Track apart from the size order, such as `small` → `design` | **yes**, one cdeck adds | your `go` at that Gate |
| → `human` | no | no Run begins; you are notified (the Notification names the Task only; the Agent's reason is in the Run page) |
| → the Track it already has | no | no Run begins |
| any change by a Step that had an Attempt on a local Backend, unless it moves up | no | no Run begins; you Dispatch it (see below) |

The Gate for moving up is not in any file, so no Workflow can leave it out. It shows the old Track,
the new one, the reason and the Workflow that would run. It appears in the Run page's dock like
any Gate, notifies, is listed on the Desk among Runs At a Gate, and only you answer it, in
cdeck. `go` changes the Track, Completes the Run and begins the follow-on Run, which records your
`go` as its Approval. `no` leaves the Track as it was and Completes the Run, with a note. The reason
is text from an Agent and is shown as such.

**A Track chosen on a local Backend waits for you** (ADR-0028, an exception to ADR-0026). Where a
Step had an Attempt on a local Backend, including one that failed and was followed by a Claude
Attempt, the Task gets the Track and its reason, but the Run's Approval does not pass on and no
follow-on Run begins. The Run's note and the Card say the Track came from a local Backend and is
waiting for your Dispatch (`▷ Run`), which then works as for any Track and ends the waiting, as does
overriding the Track. A move up still needs the Gate cdeck adds, and your `go` there is your own
Approval.

An Approval carries over **once**. Your `go` is an Approval of its own, so a Run it began may carry
it over once more. A Run begun by a carried-over Approval needs the Gate for any
Track change that would begin another Run, so a Task can't bounce between Tracks on one Dispatch.

A Child Run never changes Track. A Workflow that declares `track:` can't be a Delegate step's target.

## Running a Task

`▷ Run` on the Card begins the Workflow picked for the Task's Track, or Triage when the Task is
untriaged. **Run another Workflow…** still Dispatches any Workflow of the Project by hand. A Trigger
works as before: a Trigger on the Triage Workflow, such as `needs-triage`, begins triage, and its
Approval carries over to the Track's Workflow.

`▷ Run` opens the same sheet as a Dispatch by hand, with the **Model** picker, Default first. The
chosen model is used by the Agent steps of its Agent in that Run, and carries over to the follow-on Run after a
Track change. A Run begun by a Trigger has no chosen model.

Every Run records the Track it runs under and what set it (triage, escalation or override), and
the Run page's header shows "Track · why", or *untriaged*. A Run dispatched by hand records the
Task's Track too. The reason is text from an Agent or from you, and is shown as text only.

A Project's settings have one picker for Triage and one each for `trivial`, `small` and `large`,
each listing only the valid Workflows that name the Project; `human` has none. The picks are saved
through the Project's settings and read back together. A pick is checked again whenever a Run would
begin, as the file may have changed since it was saved. `▷ Run` is refused, server-side too, when:

- the Track is `human`;
- the pick is empty;
- the picked file is invalid, or no longer exists or names the Project;
- the Task can't use it (a Local Task for a Workflow with an Issue step, or Parallel Sessions off
  for one that changes files).

## The reference Workflows

The reference files in this folder have one Workflow per Track, described in
[Example Workflows](README.md):

- `triage.yaml`: `/triage` only. It sets the Track on its `routed` outcome, and handles `needs_info`,
  `wontfix` and `blocked`.
- `trivial.yaml`: `/implement` at once, with no Gate.
- `small.yaml`: a brief, a Gate on it, then `/implement`.
- `breakdown.yaml`, picked for `large`: the grilling, the spec, the plan Gate, Child Tasks, Child Runs, the Join,
  the Combine step and the review, without the triage part.
- `implement.yaml`: the Child Runs' Workflow. It declares no `track:`.

The `implement`, `grill` (in breakdown) and `review` steps of the Track Workflows have an `escalate` outcome, wired
to `track:`.
