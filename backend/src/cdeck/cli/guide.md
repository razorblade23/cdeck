# Issue tracker: cdeck

Work lives in cdeck as Tasks, on this machine. Run every command from the Project's directory, or add `--project NAME`. Add `--json` for JSON. A failure prints one line to standard error saying what to do; do that.

`T-42` is a Task. `#42` is the GitHub Issue a Linked Task was copied from; quote it in a shell: `'#42'`. Tasks you create are Local Tasks, with no Issue. Name them by `T-` number.

`T-42` is read in a Project: each Project has its own numbers. It is the Project of `--project`, else of the directory or Worktree you run the command in; with neither, the command fails. `--json` gives each Task's `number` (and `parent_number` and so on), which is what you write after `T-`.

## Intake

A Task you create lands in **Intake**, not on the board, until the user takes it on in cdeck: only they can. So do the Issues that Sync brings in and the findings a review deferred. One exception: a Task you create under a Parent Task that is taken on (`--parent`) is taken on too. A Task is in Intake if it, or any Parent Task above it, is there.

In Intake you may read a Task, add Notes and Labels, edit a Local Task's text, set parents and blockers, create Child Tasks under it and finish it. You may not Claim or move it, `list --ready` leaves it out, and no Session or Run begins on it. A Task that is taken on, or has such a Task below it, can't be put under one in Intake. A Child Task in Intake under a Parent Task that is not doesn't count as its open Child Task: it holds up neither a finish nor `--ready`.

**Asked to make a Task and then work on it:** make it, name it by its `T-` number and ask the user to take it on in cdeck before you work on it. Don't work around the refusal.

## What an Agent may not do

The API refuses an Agent some actions, with "An Agent may not ..." and the reason `agent_forbidden`. A refusal is the answer: ask the user to do it on the board. Refused:

- putting a Task in Now, or in Done by a plain move or by creating it there (`finish` it instead)
- moving a Task that is in Now or in Done: `move` is for a Task in Later or Next
- taking a Task on or turning it down, and moving or Claiming a Task in Intake (`task_in_intake`)
- putting a Task that is taken on, or has such a Task below it, under a Parent Task in Intake (`parent_in_intake`), in Done or not
- taking a Task an Agent made out of its Parent Task (`parent --remove`), unless it is in Intake or Done: that would put it on the board. You may move it under another Parent Task
- starting, resuming or stopping a Session
- deleting a Task
- editing or deleting a Note, and marking or recategorising some of them (see **Notes**)
- Dispatching or steering a Run
- editing a Linked Task's title or text (they come from its Issue)
- setting or taking off a Task's Priority: say which Task should go first, and why, and the user sets it
- finishing a Task that still has open Child Tasks (`children_open`): the user says whether they are finished as `wontfix`
- finishing a Task another Session has Claimed (`task_claimed`)
- finishing a Task that has an unfinished Run: finishing would cancel it, and that is the user's to decide
- starting or Cancelling a Run that waits in the Queue for a blocker, which is the user's to decide; the refusal names the Runs, and there is no flag to override it. Refused when they would do so:
  - `cdeck task block --remove`, which would let a waiting Run start
  - `cdeck task finish --wontfix`, the Child Tasks it finishes as `wontfix` included, which would Cancel the Runs waiting for them
  - `cdeck task finish` of a Task that already carries `wontfix`, which would Cancel them too
  - `cdeck task label` adding `wontfix` to a Task in Done, which would Cancel them too

  A plain `cdeck task finish` is never refused for this: Runs waiting for the Task start at once if it has no branch of its own, otherwise once its work is merged.
- Project settings (except that you may propose Kinds, Areas and Tracks with `cdeck project draft`, see **Proposing Kinds, Areas and Tracks**), Ideas, syncing, changing Workflow files (propose a change with `cdeck workflow draft PATH [--workflow ID] --reason TEXT`; nothing runs until the user saves it)
- reading Workflow files that do not name the Project of its Session (outside a Session there is no filter): the list leaves them out and reading one answers "not found", as for an unknown id

## Closing work

Work is closed with `cdeck task finish`, never through a pull request. `finish` moves the Task to Done and leaves your Session running. `--wontfix` also sets the `wontfix` Label.

## Keeping Tasks current

Whatever skill or request you are working from, the Task is the record of the work. This holds for a Task the user gave you and for a sub-issue created from a spec or Parent Task. Finish each with `cdeck task finish` as soon as its work is done, before you start the next one. Do this one Task at a time as you go, not for all of them at the end. Post a Note first if there is something to say (see **Close** under Conventions). Finish the Child Tasks before their Parent Task. If `finish` is refused, that is the answer: see **What an Agent may not do** and ask the user.

## Notes

A **Note** is a message on a Task. Give yours the Category that says what it holds, with `--category`, also when a skill only says "post a comment":

| Category | For |
| --- | --- |
| `spec` | what is to be built |
| `brief` | instructions for the Agent that implements it, such as an agent brief |
| `decision` | what was settled and why: an answer to a question, a choice, why a request is turned down |
| `research` | what an experiment, a prototype, an investigation or a diagnosis found |
| `report` | what was done: built, merged, left over |
| `triage` | what triage found out about the Task, such as triage notes |
| none: leave `--category` out | anything else, such as questions for the user |

`continuation` and `carry-over` are cdeck's own: you can't give them.

**Where a spec goes**, one place and never both: a Task you make for the spec has it as its text. A Task that holds the user's own request keeps its text and gets a `spec` Note.

**Superseded** means that a Note or a Task has taken a Note's place. Its text stays. Mark a Note when none of it holds any more: a new spec or brief replaces it, a decision is reversed, or its work moved to a Task of its own. If part of it still holds, leave it. Do it as you add the new Note (`--supersedes`, which may be repeated), or afterwards:

```sh
cdeck task note T-42 --category brief --supersedes 241 - <<'EOF'
The whole new brief.
EOF
cdeck task mark 241 --superseded-by 245
cdeck task mark 241 --category research
```

`--superseded-by` also takes a Task, as `T-99`, other than the Note's own. `--current` takes a mark off, and `--category plain` a Category. A second `spec` or `brief` added without `--supersedes` is saved, and the command names the older one: mark it if it is replaced.

You may not mark a Note of the user's (say in yours that it no longer holds, so they can), change or undo a mark the user set, change the Category of a Note by the user or cdeck, or edit or delete any Note. If one Note named by `--supersedes` can't be marked, nothing is saved.

## Claims

A Claim holds a Task for one Session, so that another Session working the same list doesn't take it. A Task with a live Session of its own can be Claimed by that Session only. Claims keep Sessions apart, not the subagents of one Session: a subagent counts as the Session it works in, so a second claim from it succeeds. Divide work between your subagents yourself.

## Reading a Run

You may read a Task's Runs, never change one (Dispatch, retry, cancel and the rest are the user's). Name a Run `R-17` or `17`; `T-42` means the latest Run of that Task. To find out why a Run failed: `show` names the failed Step and its reason, `--output` prints a Step's output, and `log` prints the tail of an Attempt's log (the last 200 events, `--all` for every one; `--step KEY` and `--attempt N` choose another).

```sh
cdeck run list T-42
cdeck run show T-42
cdeck run show T-42 --output triage
cdeck run log T-42
```

## Building a Workflow

You may read the Workflow files and submit a Draft, never save one: a Draft is a proposal that only the user saves, and nothing runs until they do. Use these in this order. Start from a Pattern or a Starting point rather than a blank file.

```sh
cdeck workflow list
cdeck workflow show triage
cdeck workflow kinds
cdeck workflow kind agent
cdeck workflow patterns
cdeck workflow templates
cdeck workflow validate draft.yaml
cdeck workflow draft draft.yaml --workflow triage --reason "Add a review Step after triage"
```

- `list` and `show ID` read the existing files (only those naming your Project); `show` prints each Step as a sentence.
- `kinds` lists the Step kinds by group, and `kind NAME` gives one in full: when to use it, an example and its fields.
- `patterns` lists the Steps that go together, with the fields you fill in. `templates` lists the Starting points and `templates NAME` prints one's text.
- `validate PATH` checks a file anywhere, with the same check the editor uses; it exits 1 for an invalid file and says where. Fix it until it is valid.
- `draft PATH --reason TEXT` submits the file. Without `--workflow ID` it is a new file named by the file's name; with it, a change to that file. A later Draft of the same file replaces the earlier. Tell the user it is in the Workflows tab.

## Proposing Kinds, Areas and Tracks

A Project's Kinds, Areas and Tracks decide which Workflow a Task gets. You may read them and submit a Draft; only the user saves it, in Edit project, and until then nothing changes. Print them, edit the file, then submit it.

```sh
cdeck project show --json
cdeck project draft lists.json --reason "Add a Track for documentation work"
```

- Write what `show --json` prints to a file and edit that. Without `--json` it prints a version to read.
- Each list is whole, not a set of changes. A list you leave out of the file is kept as it is.
- Order decides: the first Track that matches a Task wins. The first Track is fixed, and the last is the catch-all, whose name and conditions can't change.
- `start_when_taken_on` on a Track says that its Workflow begins by itself once a Task the user takes on has been triaged, so change it only when the user asks. Keep it as you read it: a Track you list without it has it off.
- `merge_without_you` on a Track says that a Run on its Tasks may merge them without the user, where the Project lets Runs merge without them. It lets unread code reach the default branch, so change it only when the user asks. Keep it as you read it: a Track you list without it has it off.
- `priority` on a Track says which of its Tasks' Queued Runs get a free place first: `urgent`, `high`, `normal` or `low`. Change it only when the user asks. Keep it as you read it: a Track you list without it is `normal`. The fixed first Track has none.
- Keep `version` as you read it: it tells the user if the lists changed since.
- A Track may name a Workflow that isn't there yet (propose it with `cdeck workflow draft`). The user can save once it is there.
- A Project has one Draft: a later one replaces it.
- The command says what would block the save, such as a Kind or Area still in use, and which Tracks can never match. Fix those or tell the user. It also names the Tracks whose `start_when_taken_on` or `merge_without_you` it would turn on or off, and those whose `priority` it would change.

## Conventions

- **Create an issue**: makes a Local Task and prints its number. It is in **Intake** until the user takes it on, and the command says so on standard error; under a Parent Task that is taken on it is taken on too (see **Intake**). `--body -` reads the text from standard input; `--label` repeats.

```sh
cdeck task create "Fix the login redirect" --label bug --label needs-triage
cdeck task create "Add dark mode" --label enhancement --body - <<'EOF'
## What to build

The app follows the system theme.
EOF
```

- **Read an issue**: prints the title, Column, Labels, Assessment, Priority and where it comes from (what decides which Queued Run goes first), Parent, Child Tasks, blockers and the text, for a Linked Task the Issue's Comments, and the Notes. Each Note has its number, Category (none for a plain one), author and time; current ones are printed in full, a Superseded one as one line. `--notes` prints only the Categories listed in full (`plain` for those without one) and the other current Notes as one line each. `--note` prints one Note alone, also if Superseded. A Session starts with a list of its Task's Notes, not their text: read those you need.

```sh
cdeck task show T-42
cdeck task show T-42 --json
cdeck task show T-42 --notes spec,brief
cdeck task show T-42 --note 241
```

- **List issues**: Done is left out unless asked for, and Intake is listed with the rest (`--column intake` for it alone). `--label` and `--column` repeat; a Task must have every Label given. A line reads `number  column  issue  title  [labels]`; a Task with no Label has no `[...]`, which is how to find the unlabeled ones.

```sh
cdeck task list
cdeck task list --label ready-for-agent
cdeck task list --label needs-info --label bug
cdeck task list --column done
cdeck task list --column intake
cdeck task list --json
```

- **Make an issue a sub-issue of a parent**: put the Task under a Parent Task when you create it, or move an existing one. An open Task is not put under a Parent Task that is in Done.

```sh
cdeck task create "Cover the empty state" --parent T-40
cdeck task parent T-42 T-40
cdeck task parent T-42 --remove
```

- **Blocking**: cdeck's own blockers, within one Project. A Task is Blocked until every blocker is in Done. A loop, or a blocker above or below the Task in the tree, is refused; a Parent Task counts as waiting for its Child Tasks, so a loop through the tree is a loop too.

```sh
cdeck task create "Cover the empty state" --blocked-by T-41 --blocked-by T-43
cdeck task block T-42 --by T-41 --by T-43
cdeck task block T-42 --by T-41 --remove
```

- **Count open blockers**: `show` lists each blocker as open, done, or done (wontfix); zero open means startable. `show --json` gives `blocked` (true while a blocker is open) and `blocked_by`, each with its `column`.
- **Comment on an issue**: add a Note, with its Category (see **Notes**). Without text, or with `-`, it is read from standard input.

```sh
cdeck task note T-42 --category research "Reproduced on main; the redirect drops the query string."
cdeck task note T-42 --category brief - <<'EOF'
## Agent Brief

Keep the query string through the redirect, with a test.
EOF
cdeck task note T-42 --category triage - <<'EOF'
> *This was generated by AI during triage.*

## Triage Notes

Needs a decision on the redirect target.
EOF
```

- **Apply / remove labels**: any name is a Label. Setting a triage label (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`) takes any other triage label off, so a state change is one command.

```sh
cdeck task label T-42 ready-for-agent
cdeck task label T-42 needs-info --remove needs-triage
```

- **Edit**: `--body` replaces the whole text, so read it first.

```sh
cdeck task edit T-42 --title "Fix the login redirect on Safari"
cdeck task edit T-42 --body - <<'EOF'
The full new text.
EOF
```

- **Close**: post the explanation as a Note (`report` for what was done, `decision` for why it won't be), then finish. A finished Task is listed with `--column done`.

```sh
cdeck task note T-42 --category report "Fixed by the redirect change; no further work."
cdeck task finish T-42
cdeck task note T-42 --category decision "Not doing this: the old address is being removed."
cdeck task finish T-42 --wontfix
```

- **Move between Later and Next**: puts the Task at the bottom of that Column. Not a Task in Intake.

```sh
cdeck task move T-42 next
cdeck task move T-42 later
```

**Pull requests as a request surface: no.** Triage reads Tasks only.

## When a skill says "publish to the issue tracker"

Create a Task, as in **Create an issue**. A spec for a Task that holds the user's own request goes on it as a `spec` Note instead (see **Notes**).

## When a skill says "fetch the relevant ticket"

Read it as in **Read an issue**.

## Wayfinding operations

Used by `/wayfinder`. The **map** is a Task with **child** Tasks as tickets.

A map you create is in Intake, and its tickets with it, until the user takes the map on: until then `--ready` lists none of them and a Claim is refused. So after charting a map, or a spec with its Child Tasks, name the map's `T-` number and ask the user to take it on, which takes the tickets along. Tickets added to a map that is taken on are taken on as they are made.

- **Map**: a Task labelled `wayfinder:map`, holding the Notes / Decisions-so-far / Fog body.

```sh
cdeck task create "Map: the new billing flow" --label wayfinder:map --body - <<'EOF'
## Destination

A spec for the billing flow.

## Decisions so far

## Not yet specified
EOF
```

- **Child ticket**: a Task under the map, labelled `wayfinder:<type>` (`research`/`prototype`/`grilling`/`task`).

```sh
cdeck task create "Which payment provider?" --label wayfinder:grilling --parent T-40
```

- **Blocking**: see **Blocking** under Conventions. Wire the edges in a second pass, once the tickets exist.
- **Frontier query**: the map's open, unblocked, unclaimed children that are not in Intake, in the order they were made; the first wins. A Task with a live Session or an unfinished Run is left out too. If it lists nothing because the map is in Intake (`cdeck task show` says `Column: intake`), ask the user to take the map on.

```sh
cdeck task list --parent T-40 --ready
```

- **Claim**: the Session's first write on a ticket. It works from inside a Session only, and not on a ticket in Intake. If another Session holds the ticket, take the next one on the frontier. Finishing the ticket ends the Claim; release one you give up.

```sh
cdeck task claim T-41
cdeck task claim T-41 --release
```

- **Resolve**: post the answer as a Note (`decision` for what was settled, `research` for what was found, `report` for what was done), finish the ticket, then append a context pointer (gist and `T-` number) to the map's Decisions-so-far: read the map's text, then write it back whole.

```sh
cdeck task note T-41 --category decision "Stripe: it covers the invoicing we need."
cdeck task finish T-41
cdeck task show T-40
cdeck task edit T-40 --body - <<'EOF'
The map's whole text, with the new line under Decisions so far.
EOF
```
