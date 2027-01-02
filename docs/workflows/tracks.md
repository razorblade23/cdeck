# Assessments and Tracks

How much process a Task gets is set once per Project, not per Run. Triage describes a Task: it
sets the Task's **Assessment**. Each Project has an ordered list of **Tracks**, rules that say
which Workflow each kind of Assessment runs. Decisions and their reasons are in
[ADR-0061](../adr/0061-triage-assesses-and-a-projects-tracks-route.md), which supersedes ADR-0043
and amends [ADR-0026](../adr/0026-a-track-picks-the-workflow-and-one-approval-carries-over.md), and
[ADR-0064](../adr/0064-each-project-has-its-own-kinds.md), which gives each Project its own Kinds.
[ADR-0065](../adr/0065-agents-may-draft-a-projects-kinds-areas-and-tracks.md) lets an Agent draft them.
Terms are those of `GLOSSARY.md`.

## The Assessment

A Task's Assessment is:

- one **Kind** from the Project's own list: `technical` and `human` are built in, and you add more,
  such as `design` or `research`;
- one **Effort**: `trivial`, `small` or `large`, fixed, in that order;
- any number of **Areas** from the Project's own list: the parts of that repository that differ in
  how much care they need, such as `finance`, `auth` or `docs`.

A Task without one is **untriaged**. Only Triage, an Escalate and you set it. It is a field of its
own, not Labels, so an Agent can't drop `finance` to slip past a gated Workflow. Agents read it in
`{{ task }}` (the Run holds what it was as the Run began), in `cdeck task show` and in
`cdeck task export`.

### Kinds

Each Project has its own ordered list of Kinds, a name and a description each
([ADR-0064](../adr/0064-each-project-has-its-own-kinds.md)). `technical` and `human` are built in:
they are first in every Project and can't be removed or renamed, but their descriptions can change,
per Project. One you never changed follows the default cdeck ships. A new Project has just these
two; you may add more. A name has lowercase letters, digits and hyphens, starts with a letter, has
at most 24 characters, is not `triage` or `untriaged`, and is once in the Project. A description
has at most 300 characters. Two Projects may have a Kind of the same name with different
descriptions.

The Project API reads them as `kinds` (each with `built_in`) and saves them whole, in the given
order, with `PATCH /api/projects/{id}`; the built-in ones are put first wherever they were sent. An
invalid list is refused with its reason (`kind_name_invalid`, `kind_name_taken`,
`kind_description_empty`, `kind_description_too_long`), and so is one without a built-in Kind
(`kind_built_in`). Only you may save them; an Agent is refused with `agent_forbidden`.

A list that drops a Kind something uses is refused (`kind_in_use`) naming up to three users: a Task
of the Project whose Assessment has it, in Done too and in an archived Project, or a Track of the
Project that names it. Its use in another Project doesn't matter. A Workflow file that names, by
hand in an `enum`, a Kind that none of its Projects has any more becomes invalid, with the reason.

In **Edit project**, the **Kinds** section works like **Areas** below. The built-in ones are marked
**Built in**: only their description can be changed, and they have no Move or Remove.

### Areas

Each Project has its own ordered list of Areas, a name and a description each, empty until you add
some. They differ from Project to Project: one repository's `finance` is another's `billing`. A
name follows the rules of a Kind's name, and each is once in the Project.

The Project API reads them as `areas` and saves them whole, in the given order, with
`PATCH /api/projects/{id}`; an invalid list is refused with its reason (`area_name_invalid`,
`area_name_taken`, `area_description_empty`, `area_description_too_long`). Only you may save them.
A list that drops an Area something uses is refused (`area_in_use`) naming up to three users: a
Task of the Project whose Assessment has it, in Done too, or a Track of the Project that names it.
When one request saves the Kinds, the Areas and the Tracks, or some of them, the Tracks are checked
against the Kinds and Areas the Project will have, and so is a Workflow picked in that request.

In **Edit project**, the **Areas** section lists them in order, each a name and a description, with
**Add an Area**, Move up, Move down and Remove. It is saved whole with the form. A refusal about
one Area (a bad or taken name, a missing or long description) shows under that Area, scrolled into
view; one about the whole list, such as an Area in use, shows in the save bar.

## The Project's Tracks

A **Track** is a rule of a Project: a condition on Kind, Effort and Areas, and the Workflow it
runs. A Project's Tracks are an ordered list, and **the first rule that matches a Task's
Assessment is the Task's Track**, so the order is the policy.

| Part | Matches |
| --- | --- |
| Kinds | the Task's Kind is any one of them |
| Efforts | the Task's Effort is any one of them |
| Areas | the Task has any one of them |

A part left out matches anything; all three left out is the catch-all. A rule with all its parts
matches only when each part does. The Workflow is the id of a Workflow file, or `human`, which runs
none: a Notification only.

Two Tracks are always there and can't be removed, moved or given another condition:

1. `human`, first: **Kind is `human` → `human`**, so that work only you can do never goes to an
   Agent;
2. `default`, last, the **catch-all**: no condition, and the Workflow you pick. A new Project's is
   `human`, so a combination you didn't foresee never runs on a Workflow nobody meant for it. Its
   name and conditions can't change; its Workflow, [Priority](#priority) and Start when taken on
   can.

Between them you add your own, each with a name (the rules of a Kind's name, once in the Project,
and not `human` or `default`). For example, in this order:

| Track | Kinds | Efforts | Areas | Workflow |
| --- | --- | --- | --- | --- |
| `human` | human | | | `human` |
| `gated` | | | finance, auth | `gated-small` |
| `ui-trivial` | design | trivial | | `trivial-ui` |
| `trivial` | | trivial | | `trivial` |
| `small` | | small | | `small` |
| `large` | | large | | `breakdown` |
| `default` | | | | `human` |

A `ui` and `finance` Task goes to `gated` whatever its Effort, because `gated` is above `ui-trivial`.

A Track is never stored on the Task: cdeck matches the current rules whenever it needs one (the
Card, `▷ Run`, a Run ending). Reordering the rules moves every waiting Task at once, but never an
Unfinished Run, which keeps the Workflow it began with: a Run records, as it begins, the Track it
ran under, the place of the matching rule and the Assessment then.

### Priority

Each Track but `human` has a **Priority**
([ADR-0087](../adr/0087-a-tasks-priority-comes-from-its-track-and-orders-the-queue.md)): `urgent`,
`high`, `normal` or `low`. `normal` is the default, and what a Track saved without one has. It is
no condition: it changes neither what the Track matches nor which rules can never match.

A Task has its Track's Priority, and an untriaged Task is `normal`, unless you set one on
[the Task itself](../board.md#priority), which wins. A
[Child Run](using.md#child-runs) has its Parent Run's Priority instead, which is that of the Parent
Run's Task, whatever the Child Task's own Track says, so a Breakdown moves together; only a
Priority set on the Child Task wins over it. A Run you
begin on a Child Task yourself is no Child Run. Where the Parent Run or its Task can't be read any
more, the Child Task's own Track decides. The
[Queue](using.md#queued-runs) is ordered by it: a free place goes to the highest Priority that can
use it, and to the oldest Run within one. It is worked out when the Queue is read and not kept on
the Run, so a changed Track, Assessment or rule list moves Runs that are already Queued.

The Project API reads it as `priority` on each of `tracks`, null for `human` alone, and saves it
with the list. A level that doesn't exist is refused (`track_priority_unknown`) at that Track's
place, and any level on `human` is refused as a change of the first rule (`tracks_first_rule`).
`normal` is not stored, so a Project that sets no Priority keeps its `lists_version` and its Draft
doesn't go stale.

The Project API reads the list as `tracks` and saves it whole with `PATCH /api/projects/{id}`
(`tracks`), after a check that refuses a list that can't be a Project's Tracks, with the reason:
the fixed first rule (`tracks_first_rule`), the catch-all last and conditionless
(`tracks_catch_all`), names (`track_name_invalid`, `track_name_taken`), no condition (`track_no_condition`), an empty
part (`track_part_empty`), and a Kind, Effort or Area that doesn't exist (`track_value_unknown`). A
rule that can never match, because a rule above it catches all it would, is saved with a warning
(`tracks_never_match`: its place and the place of the rule above), not refused. The Triage
Workflow is a pick of its own (`triage_workflow`), for Tasks that have no Assessment yet. Only you
may save any of it; an Agent is refused with `agent_forbidden`.

A refusal of the Kinds, Areas or Tracks list that is about one item carries the item's place in
the error body, beside `reason` and `message`: `field` (`kinds`, `areas` or `tracks`) and `place` (its index
in the list as sent, the fixed first rule being 0). A bad name, a name taken, an empty part, an
unknown value, no condition and a missing description carry one; a Kind or an Area in use does not, as
it may be gone from the list, and neither does a missing built-in Kind.

In **Edit project**, the **Tracks** section is the Triage Workflow pick, then the rules in order.
The fixed `human` rule and the catch-all `default` are marked **Fixed**: they have no Move or
Remove, the first has no fields, and the catch-all has only its Workflow, [Priority](#priority),
Start when taken on and May merge without you. Each of your own rules has a name, ticks for Kinds, Efforts and Areas
(nothing ticked matches anything), a Workflow pick (none, `human` or a Workflow that names the
Project), a Priority pick, [Start when taken on](#start-when-taken-on), [May merge without you](#may-merge-without-you),
and Move up, Move down and Remove;
**Add a Track** adds one just above the catch-all. The Kinds and Areas offered are those in the form
as it is now. The list is saved whole with the form. A rule that can never match shows a warning, "As saved:
…", that the screen takes from the API's `tracks_never_match` for the saved list and never works
out itself. The page stays open after a save, so the warning shows at once, and the save bar then
also says "Saved, but some Tracks can never match." until the next save. A
refusal about one rule shows under that rule, scrolled into view (the form finds the rule by the
place in the body, so it is still found if the rule was moved since); any other shows in the save
bar, above **Save**.

The save bar stays at the foot of the window. It says **Unsaved changes** while the form holds any,
and **Saved** after a save. A save sends only what you changed since the form was opened or last
saved, so it never puts an old value back over one changed elsewhere meanwhile. An opened
[Draft](#drafts-of-the-lists) whose lists are the saved ones can be saved too, which discards it.

Where each Task goes is on the Task: `GET /api/tasks/{id}` gives the Assessment (`kind`, `effort`,
`areas`, `assessment_source`, `assessment_run_id`, `assessment_reason`), the `track` the rules give
it and the `track_place` of the rule that matched.

### Start when taken on

Each Track has a switch, **Start when taken on**
([ADR-0082](../adr/0082-tasks-you-did-not-make-wait-in-intake-until-you-take-them-on.md)): whether
its Workflow begins by itself for a Task you have just [taken on](using.md#take-on-and-turn-down).
It is off by default, also for the Tracks that were there before the switch. It is saved with the
list, as `start_when_taken_on` of each entry of `tracks`; an entry that leaves it out has it off. A
Track whose Workflow is `human` never has it, whatever is sent. It is no condition, so it changes
neither which Track a Task has nor the place of a rule. A Draft that lists `tracks` carries it too.

The switch matters only for the Approval a Take on gave ([below](#what-approves-the-next-run)).
`▷ Run`, Run Next, Triggers and Escalates don't look at it: there you asked for the work.

In Edit project the switch is on every Track whose Workflow is not `human` (none picked included),
and is saved with the list. Picking `human` takes it away; it is saved off. A
[Draft](#drafts-of-the-lists) may propose it.

### May merge without you

Each Track has a checkbox, **May merge without you**
([ADR-0088](../adr/0088-a-run-merges-without-you-only-where-its-tasks-track-allows-it-too.md)):
whether a Run on a Task of this Track may merge it by itself, where the Project's
[**Let Runs merge without you**](spec.md#merging-adr-0042) is on too. The switch overrides every
Track: while it is off, nothing merges. It is off by default, also for the Tracks that were there
before it, so a Project with the switch on merges nothing until you tick Tracks. It is saved with the
list, as `merge_without_you` of each entry of `tracks`; an entry that leaves it out has it off. The
`human` Track and a Track whose Workflow is `human` never have it, whatever is sent. Only you can
save it; a [Draft](#drafts-of-the-lists) may propose it. It is no condition.

A Task's work may merge without you only when all of this holds, as the rules are at that moment:

- the Project has a GitHub repo and the switch is on;
- the Task is on a ticked Track. An untriaged Task is on none;
- every Task whose work its branch took in, at any depth, is on a ticked Track too: what a Combine
  step of any of its Runs combined, and what a Child Run of it was stacked on.

An untriaged Child Task that a Run of its Parent Task made (a `task` Step) counts as the Parent
Task. Once it has an Assessment, its own Track counts. The Track that counts is the Task's, whichever
Workflow the Run is of. Where the branch holds the work of a Task that was deleted, its Track can't
be told, so the answer is no.

Where a Merge step may not merge for this, it is Skipped with the reason, which names the Task and
its Track, nothing is written to GitHub and you Merge the Task yourself. The step asks again just
before each write to GitHub, so a box you clear while a Run works, waits for checks, fixes them or
resolves a Conflict is obeyed. The Run is still judged [ready to merge](spec.md#ready-to-merge-adr-0073)
or not. [Run children](run-children.md#merging-when-all-children-are-done) can't be told to Merge
while a Task doesn't allow it. The Dispatch sheet and the Take on sheet say that a Run may merge
without you only where it may; for an untriaged Task whose Run is of the Triage Workflow, which
assesses it first, where any Track allows it.

In Edit project the box is on every Track, disabled where the Workflow is `human`. It can be ticked
while the switch is off, with a line saying that it counts only when the switch is on; with the
switch on and nothing ticked, a warning says that no Run will merge.

### Picks and their warning

The Gates a Track has are the Gates of the Workflow it runs: to trust a Track more, pick or edit
a Workflow with fewer Gates. A pick is a Workflow file that names the Project; saving a Track
whose Workflow isn't one is refused (`track_pick_invalid`). It is read again whenever a Run would
begin, as the file may have changed since. A Track can't run when its Workflow is empty, invalid or
no longer names the Project: its Tasks' Cards then say why, and nothing falls back to another
Workflow.

Renaming or deleting a Workflow file through the web empties every pick that names it, in every
Project (Triage's, and the Workflow of each Track), and each Project shows a warning saying which
were cleared and why, until its Tracks or Triage pick are next saved. A Track with its Workflow
emptied blocks its Tasks until you pick another. A file removed or renamed outside cdeck is not
noticed until a Run would begin: its pick stays, and the Card shows the reason.

## Drafts of the lists

An Agent in a Session may propose its Project's Kinds, Areas and Tracks, all together, as a
**Draft** ([ADR-0065](../adr/0065-agents-may-draft-a-projects-kinds-areas-and-tracks.md)). It reads
the lists and submits them with [`cdeck project`](../task-command.md#a-projects-lists-cdeck-project).
A Project has one Draft; a new one replaces it. Until you save it, routing, Triage and the Cards
use the saved lists.

`POST /api/project-drafts` takes `project_id`, a `reason`, whole `kinds`, `areas` and `tracks` (one
left out is kept as it is; at least one is needed, or `project_draft_empty`) and the `version` they
were written against, which the Project API gives as `lists_version`; without it, the current one. It
is refused:

- with `agent_forbidden` for anyone but an Agent in a Session, and for another Project than that of
  the Session's Task;
- with the reason a save gives, for lists that aren't valid by themselves or against each other;
- for a field it doesn't know, such as `area` in a Track, which would otherwise make a wider rule;
- with `draft_reason_empty` for an empty reason, and `project_archived` for an archived Project.

A Draft's `tracks` replace the whole list, so a Track it lists without `start_when_taken_on` has it
off, also where the Project has it on, and the same goes for `merge_without_you`. In the same way a
Track it lists without a [`priority`](#priority) is Normal. A Draft that leaves `tracks` out keeps each
switch, box and Priority.

Two things a save refuses don't refuse a Draft: a picked Workflow that is missing, invalid or
doesn't name the Project, and a dropped Kind or Area that is in use. They show in its summary as
blocking the save.

`GET /api/project-drafts` lists the Drafts, newest first, and `GET /api/project-drafts/{project_id}`
gives one, or `no_project_draft`. `GET /api/project-drafts/{project_id}/summary` compares it with the
Project as it is now:

- `kinds`, `areas` and `tracks`: the names `added`, `removed`, `changed` and `moved` in each. Only
  the fewest entries that explain the new order count as moved.
- `blocks_save`: each reason a save would be refused now, in its words.
- `never_match`: the Draft's Tracks that can never match, as for the saved list.
- `moves`: each waiting Task whose Track or Workflow would change, with both before and after. A
  Task is waiting when it is assessed, not in Done and has no Unfinished Run.
- `starts_on` and `starts_off`: the names of the Draft's Tracks whose [Start when taken
  on](#start-when-taken-on) a save would turn on, a new Track included, or off.
- `priorities_changed`: the names of the Draft's Tracks whose [Priority](#priority) a save would
  change, a new Track that isn't Normal included. The panel of Edit project writes each with the
  level before and after.
- `stale`: one of the three lists has changed since the `version` it was written against. Another
  setting of the Project doesn't count.

Saving is the usual `PATCH /api/projects/{id}`, which refuses an Agent. `DELETE
/api/project-drafts/{project_id}` discards the Draft, for you alone; with `submitted`, the
`created_at` of the Draft you read, a newer one is kept (`draft_replaced`). A Draft also goes when
the Task whose Session wrote it is deleted.

The Board's heading shows **Draft** while the Project shown has one, which leads to Edit project.
There a panel at the top gives its reason, its Task and the summary, with two buttons:

- **Open draft** loads the three lists into the form as unsaved changes, which you can adjust; the
  other settings stay as they are in the form. It asks first where the Draft is stale, or where it
  would replace changes to the lists that you have not saved.
- **Discard** asks first, and leaves the Project as it is. If the Draft was opened, the three lists
  in the form go back to the saved ones.

**Save** then saves the form as always, and only once that has succeeded is the opened Draft
discarded. A newer one that arrived meanwhile is kept, and the page says so. While you still have
the older one open, the panel stays with it, says that a newer one is there, and offers **Open newer
draft** and **Discard newer draft**; the form doesn't change by itself. A refused save keeps
the Draft and the form. A save without having opened the Draft leaves it waiting.

## Setting and changing an Assessment

- **Triage** sets the first Assessment. Its Agent or Model step declares `assess:` (see the
  [spec](spec.md#assessments-adr-0061)). When its output matches, the Assessment is saved, routing
  works out the Track, the Run ends there as Completed, and the Track's Workflow begins as a new
  Run. On a Triage step `kind` and `effort` must be given (`areas` may be empty), or the Step fails
  (`assessment_incomplete`). A Kind or Area removed while the Step ran fails it too
  (`assessment_value_removed`), and it can be retried.
  Where `assess:` names a `note`, that field is written on the Task as a Note of the Category
  `triage` ([spec](spec.md#the-note-of-an-assessment-adr-0089)).
- **An Escalate**, an `assess:` that fires on a Task that is already triaged, revises the
  Assessment from inside a Run ([below](#an-escalate)).
- **You** change it on the Card, or over the API, while the Task has no Unfinished Run
  (`PUT /api/tasks/{id}/assessment` with `kind`, `effort`, `areas` and an optional `reason`; refused
  with 409 `run_unfinished` otherwise), and clear it back to untriaged with
  `DELETE /api/tasks/{id}/assessment`, which skips or repeats triage. It begins nothing and is
  recorded with the source `you`. There is **no way to set a Track directly**: change the
  Assessment, or Dispatch a Workflow by hand for a one-off exception.

Where the rules send a Task to a Track whose Workflow is `human`, it gets the `ready-for-human`
Label, you are notified, and nothing begins.

### An Escalate

An Escalate gives only the parts of the Assessment it revises (a Kind, an Effort, Areas), and the
parts it leaves out are kept. The `areas` it gives replace the list, so an empty list clears it.
cdeck then works out the new Track with the Project's rules as they are now, and compares it with
the Track the Run recorded as it began (not with what today's rules would give the old
Assessment), by its name alone: a Run Dispatched by hand with another Workflow carries on.

- **The same Track.** The new Assessment is saved with the source `escalation`, the change is
  recorded on the Run (`assessment_changes` of `GET /api/runs/{id}`: the Assessment before and
  after, the reason, the source, the Track and the place of its rule), and the Run carries on to
  its next Step.
- **Another Track.** The Run ends there as Completed, with the Steps it has not reached Skipped,
  and the Task keeps its old Assessment until you answer.
  - A move to a Track whose Workflow is `human` needs no Gate: the new Assessment is set, the Task
    gets `ready-for-human`, you are notified, nothing begins, and the Carry-over Note is written
    for your record.
  - Any other move, up or down (Tracks have no order, and an Assessment revised downwards can be
    the one that escapes review), waits At a **Gate** that cdeck adds, in no file. It shows the
    Assessment before and after, the old and the new Track, the rule that matched, the reason and
    the Workflow that would run (`gate.track_change` of the Run: `assessment_before`,
    `assessment_after`, `from_track`, `to_track`, `from_place`, `to_place`, `reason`,
    `workflow_name`). `go` saves the new Assessment (source `escalation`) and begins the next Run,
    of the new Track's Workflow, with that Answer as its Approval. `no` keeps the old Assessment and
    begins nothing, and the Run records no move (`track_to` is clear). A Run cancelled at this
    Gate is not retried.
  - The Answer approves only what the Gate showed. On `go` the Assessment is routed again against
    the Project's rules as they are now. If the Track or the Workflow differs from the Gate's (you
    edited the rules while it waited), no Run begins: the Task awaits your Dispatch and the Run's
    note says so. A Track that is now `human` sets `ready-for-human` and notifies you. A Gate made
    before the Gate recorded its Workflow file id compares the Track name only.
  - A Step that had an Attempt on a local Backend still needs the Gate: a local Backend only
    changes where the first Assessment's Approval waits for your Dispatch.

A Run begun by a carried-over Approval has no Approval of its own, and under these rules every
move but to `human` goes through the Gate anyway, so a move to `human` from such a Run still only
notifies. The Desk lists a Run At this Gate with the old and new Track (`track_from`, `track_to`).

### A Close suggestion (ADR-0089)

A Triage step's `assess:` may name `suggest:` ([spec](spec.md#a-suggestion-adr-0089)). Where the
output suggests that a Task is a duplicate (`duplicate`), already done (`already_done`) or not
worth doing (`not_worth_doing`), a **Close suggestion**, its Run waits At a Gate that cdeck adds,
in no file, and only you close the Task.

It counts only for the Task's first Assessment: an Escalate ignores it. The related Tasks are read
as numbers of the Run's Project; the Task itself, numbers no Task has and repeats are dropped.

| Suggested | With related Tasks | What happens |
|---|---|---|
| `duplicate` | a Task that is open, in Done or `wontfix` | Gate, listing those |
| `duplicate` | only Tasks in Intake, or below one there | no Gate: each gets a Note, once per Run, that it looks like a duplicate of this Task, and this Task goes on |
| `duplicate` | none left | no Gate: the Task goes on |
| `already_done`, `not_worth_doing` | any | Gate |

A Task below this one in the tree is never what a `duplicate` duplicates, in Intake or not: it is
dropped from the related Tasks before the table applies, and one moved below it while the Gate waits
counts as deleted on `accept`. A duplicate of a Task above this one counts.

With both an open Task and one in Intake, only the open one counts, and the one in Intake gets no
Note. "Goes on" is what happens without a suggestion.

While the Gate waits, the Assessment is not saved and the Task stays untriaged; `assess.note` is
written as the Gate opens. A waiting Gate holds up no other Run. The Gate's record holds the
suggestion, the reason, the related Tasks and the Assessment. The Run read and the Desk give it as
`suggestion` (`value`, `reason`, `related` with each Task's number, title and Column, `assessment`,
`track` as the rules give it now, and `answer`, null while it waits). A Task read gives it while it
waits, and, for a Task in Done, once you accepted it. Only you answer, never an Agent, and the
Notification has no buttons.

- **`accept`.** The Run ends as Completed, and then the Task is finished as `wontfix` exactly as by
  your own press, with the same questions about open Child Tasks and Queued Runs (409
  `children_open` or `queued_runs`, with nothing changed; answer again with `children` or
  `runs_answered`). A live Session on the Task refuses it too. Nothing is written to GitHub, and
  the Task stays untriaged. Each open Task it duplicates gets a Note by cdeck with the closed one's
  number, title and text. A related Task that was deleted meanwhile is left out; a `duplicate` with
  none left is refused (`suggestion_related_gone`) and the Gate stays.
- **`refuse`.** The Assessment is saved, and the Run ends as Triage's Run does without a
  suggestion: the Track is worked out by the rules as they are then, and the Approval is the Triage
  Run's own, with the same rule for a Track that
  [starts when taken on](#start-when-taken-on). Your Answer is not an Approval of its own. A Kind
  or Area removed meanwhile leaves the Gate waiting and says which (`assessment_value_removed`).
  A note you write with the Answer is in the [Carry-over Note](#the-carry-over-note).

A Run cancelled at this Gate is not retried.

### A blocker suggestion (ADR-0089)

The same `suggest:` may say that a Task is `blocked`: it can't be begun before another. It is not a
Close suggestion, and the Task goes to its Track either way. It counts only for the first
Assessment, and the related Tasks are read as for a Close suggestion.

| Suggested | With related Tasks | What happens |
|---|---|---|
| `blocked` | open Tasks that may block this one and don't yet | Gate, listing those |
| `blocked` | none such | no Gate: the Task goes on |

A related Task counts as none where it is in Done, is in Intake or below one there, already blocks
this Task, or would be refused as its [blocker](../board.md#blockers): among others, one that waits for
this Task, or is above or below it in the tree.

The Gate, its record, what the reads give as `suggestion`, and who answers are as for a
[Close suggestion](#a-close-suggestion-adr-0089).

- **`accept`.** The listed Tasks are added as blockers, as yours, and the Task goes on as on a
  refusal. The Follow-on Run waits for them as any Run on a Blocked Task does. One that was deleted
  or finished meanwhile is left out; with none left the Task goes on without a blocker. One that can
  no longer be added is refused with the reason a blocker is refused for, which names it; nothing
  changes and the Gate stays.
- **`refuse`.** No blocker is added. The rest is as for a refused Close suggestion: the Assessment,
  the Track, the Approval, a Kind or Area removed meanwhile and your note.

The suggestion is not what finishes the Task later, so a Task read in Done does not give it.

### The Carry-over Note

When Triage's Run ends by setting the Assessment, cdeck writes a Note on the Task, by `cdeck`
and of the [Category](../comments.md#categories-and-superseded-notes) `carry-over`,
which the Follow-on Run holds ([ADR-0059](../adr/0059-a-follow-on-run-holds-the-notes-its-chain-wrote-and-no-others.md)).
It opens with a fixed line telling Agents to treat what follows as settled and not ask it again,
only about what is new or naming the Answer they revisit and why (worded for Triage as "Answered
while this Task was triaged as <track>"). Then come the reason, and, oldest first by time (an
Attempt by when it ended, a Gate by when it settled, ties by Step position), each Steering
message of the Run, Delivered or not, as `Steering (step <key>): ...`, each Asking round of the Run
that has an Answer as `Asked (step <key>): ...` and `Answered: ...` ("Go with recommended" as
given), and each Gate note as `Note at Gate <key> (<answer>): ...`. Rounds carried on without an
Answer are left out.

It is written even where no Follow-on Run begins (an Assessment chosen on a local Backend, or a
Task sent to `human`): it is your record, and a Dispatch later reads the Task and holds it. None is
written when the Run had no Answer, Gate note or Steering message (a Triage that asked nothing). An
Escalate that moves the Track writes one even then, since the change itself is worth carrying: it
opens "Answered before this Task moved from <old> to <new>" and holds the reason and the
**Assessment before and after** (`Assessment before: Kind technical, Effort trivial, Areas none`),
and the Note at the `go` Gate. It is written once, when the move is made: an Escalate that keeps the
Track, and a Gate answered `no`, write none, and each Run of a chain adds its own.

The Assessment is kept only in cdeck. Nothing writes it to GitHub, and labels on the Issue don't
change it.

## What approves the next Run

The Run page of a Run that ended with an Assessment shows its Track, the rule that matched and the reason, and links the
ending Run and the follow-on Run to each other. A follow-on Run holds the Issue text of the Run
before it, plus the Notes that Run wrote, and no other Note added since: not yours, a Session's or
an outside Agent's. Over a chain the Notes add up (ADR-0059), except that a Note which one of the
chain's own Notes has [superseded](../comments.md#categories-and-superseded-notes) is left out, also
where the Run before it held it (ADR-0084). A Note that the Run wrote, and that a Retry or an Accept
then made it hold, is held once, with the text held then, also where you have edited it or added a
file to it since. It records its Track, the Assessment,
what set it (`triage` for a Task that was untriaged) and which Run's Approval it carries over. If
the Task became Blocked during the Run before it, the follow-on Run waits in the Queue for the
blockers, as a Dispatch does (see [Queued Runs](using.md#queued-runs)). If the Track's Workflow is
empty or unusable, the Assessment is still saved, no Run begins, and the Card shows why. A Trigger
on the Triage Workflow carries its Approval over like a Dispatch does. The model chosen at `▷ Run`
or Dispatch, with the Agent it was chosen for, carries over to the follow-on Run. An `assess:` that
names an `overlaps` field adds `Overlaps open #12, #34.` to the reason when that list is not empty,
as an advisory hint.

| Triage's Assessment | The next Run is approved by |
| --- | --- |
| the Task's Track has a Workflow | the ending Run's own Approval, passed on once |
| the Track's Workflow is `human` | no Run begins; you are notified (the Notification names the Task only; the Agent's reason is in the Run page) |
| the Step had an Attempt on a local Backend | no Run begins; you Dispatch it (see below) |
| Triage was begun by a Take on and the Track doesn't [start when taken on](#start-when-taken-on) | no Run begins; you Dispatch it |

**A Take on passes its Approval on only where the Track allows it.** The Run it began records that,
and a Retry of that Run keeps it. When such a Run sets the Task's first Assessment, cdeck reads the
switch of the Track the Assessment gives as the rules are then. With it off, the Task gets the
Assessment and no follow-on Run begins: the Run's note says why, the [Carry-over
Note](#the-carry-over-note) is written and the Task waits for your Dispatch. With it on, everything
is as after a Dispatch: the Approval passes on once, a local Backend still waits and `human` still
only notifies.

**An Assessment given on a local Backend waits for you** (ADR-0028, an exception to ADR-0026).
Where a Step had an Attempt on a local Backend, including one that failed and was followed by a
Claude Attempt, the Task gets the Assessment and its reason, but the Run's Approval does not pass
on and no follow-on Run begins. The Run's note and the Card say it came from a local Backend and is
waiting for your Dispatch (`▷ Run`), which then works as for any Track and ends the waiting, as
does changing the Assessment.

A Child Run never changes an Assessment. A Workflow that declares `assess:` can't be a Delegate
step's target.

## Running a Task

`▷ Run` on the Card begins the Workflow of the Task's Track, or the Project's Triage Workflow when
the Task is untriaged. **Run another Workflow**, under **⋯**, still Dispatches any Workflow of the Project by
hand. The Card shows neither where the Track's Workflow is `human`: change the Assessment or the
Project's Tracks to run one there. A Trigger works as before: a Trigger on the Triage Workflow,
such as `needs-triage`, begins triage, and its Approval carries over to the Track's Workflow.

`▷ Run` opens the same sheet as a Dispatch by hand, with the **Model** picker, Default first. The
chosen model is used by the Agent steps of its Agent in that Run, and carries over to the follow-on
Run. A Run begun by a Trigger has no chosen model.

Every Run records the Track it runs under, the place of the matching rule, the Assessment and what
set it (triage, escalation or you), and the Run page's header shows the Track, its rule, the Assessment and why (Triage's reason, the Escalate's, or "You changed the Assessment"), or *untriaged*. An Escalate that kept the Track is listed on the page from `assessment_changes`.
A Run dispatched by hand records the Task's Track too. The reason is text from an Agent or from
you, and is shown as text only.

`▷ Run` is refused, server-side too, when:

- the Track's Workflow is `human`;
- its Workflow is empty;
- the file is invalid, or no longer exists or names the Project;
- the Task can't use it (a Local Task for a Workflow with an Issue step, or Parallel Sessions off
  for one that changes files).

## The reference Workflows

The reference files in this folder, described in [Example Workflows](README.md), are the ones to
pick for a Project's Tracks:

- `triage.yaml`: one read-only Agent step that reads the code and the other Tasks. It describes the
  Task with `kind`, `effort` and `areas`, writes a `triage` Note, may
  [suggest](#a-close-suggestion-adr-0089) closing the Task or adding a blocker, and asks on
  `needs_info`. Its prompt lists the values with `{{ kinds }}` and `{{ areas }}`.
- `trivial.yaml`: `/implement` at once, with no Gate before the work, then the [review Repeat](README.md#the-review-repeat), the suite and the Merge step. It asks you only where something still blocks, a page couldn't be seen or an Agent has a question (version 2).
- `small.yaml`: a brief, a Gate on it, then `/implement`, the [review Repeat](README.md#the-review-repeat), the suite and the Merge step (version 2).
- `breakdown.yaml`, for large work: the grilling, the spec, the plan Gate, Child Tasks, Child Runs,
  the Join, the Combine step, then a review and its fix as a Repeat, the suite and the Merge step,
  with Guards where the old file only notified (version 2), without the triage part.
- `implement.yaml`: the Child Runs' Workflow. It declares no `assess:`.

The `implement`, and in breakdown `grill` and `review`, steps of those Workflows have an `escalate`
outcome, wired to `assess:` to revise the Effort or Kind. Such a Step is an Escalate (see above):
it gives only the Effort or Kind it needs, and the rest of the Assessment is kept.
