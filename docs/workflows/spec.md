# Workflow spec

How cdeck's Workflow engine behaves, in one place. Decisions and their reasons are in the ADRs, cited where one applies. Terms are those of `GLOSSARY.md`. Where this and an ADR differ, the ADR wins, and this should be corrected. Where the code does not yet do what is said here, the issue is linked. For using Workflows in the app, see [Using Workflows](using.md).

The reference pipeline every decision was tested against is the real one: `/triage` then `/implement` on cdeck's own Issues and labels.

## Concepts

- **Workflow, Step, Run, Dispatch, Approval, Trigger, Gate, Asking, Answer, Attempt** and the Run and Step states are in `GLOSSARY.md`. A Run is about exactly one Task, Linked or Local, and never one in Done. A Task has at most one unfinished Run.
- A Run never moves a Card, counts toward the WIP limit or stops a Session (ADR-0012).
- Agent steps are not Sessions (ADR-0011) and run through a supervisor and an adapter (ADR-0019, ADR-0015).

## Workflow files (ADR-0014)

- YAML in `$XDG_CONFIG_HOME/cdeck/workflows/` (by default `~/.config/cdeck/workflows/`), `*.yaml` or `*.yml`, never read from a repository; names starting with a dot are ignored. The file name without its extension identifies the Workflow (where both `x.yaml` and `x.yml` exist, only `x.yaml` is read). It may use only ASCII letters, digits, `.`, `_` and `-`, and must start with a letter or digit; a file named otherwise is invalid, and its error says to rename it. `name` is shown, or else the file name; `version: 1` is required.
- `projects:` lists Projects by name. It is required, there is no "all", and an unknown name is an error.
- Plain data, described by one JSON Schema that cdeck publishes at `/api/workflow-schema`. Unknown keys are errors. `description:` holds anything worth keeping.
- An invalid file is listed with its error and can't be Dispatched, with no fallback to an older version. The Workflows tab lists every file; a Task's **Run another Workflow…** lists those that name its Project or whose `projects` can't be read. Files are read afresh whenever they are needed, and a Run keeps the copy it began with.
- A file whose YAML can't be made into data, such as one with an impossible date, a value that contains itself through an anchor, or nesting too deep, is invalid like any other, with an error saying so.
- The web may write these files ([ADR-0022](../adr/0022-the-web-may-write-workflow-files.md)), only in this directory and only under names allowed above:
  - `GET /api/workflow-files/{id}` gives the file's text (with `\n` newlines), a version of its bytes, its error and, if it can't be saved, why: a name that isn't allowed, or text that isn't UTF-8 (then no text is given). Only a listed file is found.
  - `POST /api/workflow-files/{id}/validate` gives the error the listing would for unsaved text, and its `location` where that can be told, found by the check that makes the error and never read from its message. It writes nothing. `location.step` is the index in `steps`, followed for each Condition on the way by the branch (the place of the case among `cases` in file order, or `"otherwise"`) and the index in it, or null for no Step. `location.field` is the field from that Step, or else from the top of the file (such as `["ask", "when", "outcome"]` or `["grants", "g", "read", 0]`), where a case under `cases` is given as its place; it is empty for the whole. The name, the YAML itself and a file that is no mapping have no `location`.
  - `POST /api/workflow-files` with `id` (the file name without extension) and `projects` makes `{id}.yaml`, holding one Notify step, or with `template: triage` the [reference file](triage.yaml) with only its `projects` replaced. It is refused with `invalid_workflow` where the Projects won't do, and with `unconfirmed_widening`, listing the `changes`, where the new file has a Grant or a Trigger, unless it says `confirm_widening`.
  - `POST /api/workflow-files/{id}/rename` with `new_id` and the `version` read renames the file, keeping its extension.
  - `POST /api/workflow-files/{id}/duplicate` with `new_id` copies the file as it is on disk, keeping its extension, with its Trigger `enabled: false` and all else as written. Only the Trigger's text is changed; where that can't be done (a Trigger made by an alias or merge key, or shared through an anchor) it is refused with `trigger_not_switched_off`. A file that can't be read as YAML, which can't run, is copied as it is. One that isn't UTF-8 is refused with `not_text`.
  - `DELETE /api/workflow-files/{id}` with the `version` read removes the file.
  - Creating, renaming and duplicating are refused with `unusable_name` for a name not allowed above, and with `name_taken` where either extension holds it, so nothing is overwritten or shadowed. Renaming and deleting are refused with `file_changed` where the file no longer has the version given. A listed file can be renamed, duplicated and deleted even if it is invalid or badly named. Of a symlink, the link in the Workflows directory is renamed or removed and the target left alone; its copy is an ordinary file. Where both `x.yaml` and `x.yml` exist, renaming or deleting `x.yaml` brings `x.yml` into the list.
  - Runs already begun keep their copy, and are not touched by any of these.
  - `PUT /api/workflow-files/{id}` saves a file that is there; it makes none. It is refused with `file_changed` where the file no longer has the version given, unless it says `overwrite`, and with `invalid_workflow` and the `error` where the text is not valid, unless it says `save_anyway`. It is then refused with `unconfirmed_widening`, listing the `changes`, where the text widens a Grant or a Trigger of the file on disk, unless it says `confirm_widening` ([which saves widen](using.md#confirming-a-save-that-widens); everything counts as added where the file on disk is not valid). The confirmation is no defence against a request to the API, which can confirm itself. The write is atomic, goes through a symlink to its target, keeps the extension and permissions, and writes CRLF where the file uses it.
- How the editor behaves is in [Editing a Workflow file](using.md#editing-a-workflow-file).
- Certain Grants let an Agent step reach cdeck's own API, which can write these files. The accepted risk is set out in [Editing a Workflow file](using.md#editing-a-workflow-file) and ADR-0022.
- A file with an Issue step or `{{ issue }}` is refused at Dispatch on a Local Task. A file with a file-changing Agent step is refused where Parallel Sessions are off (ADR-0012).

### Steps

A tree. Every Step has a unique `id` and a `type`: `agent`, `model`, `condition`, `issue`, `notify`, `gate`, `delegate` or `join`.

- **agent:** optional `agent:` (`claude-code` or `codex`; absent means the file's `agent:`, else Claude Code, never your default Agent), `skill:` and inline `prompt:`; `changes_files` (true unless said); `output:`, a JSON Schema with a top-level object, where a field a Condition reads is a required `enum`; `grants:` names; `model`; and `limits`. Claude Code takes `minutes`, `usd` and `turns` (by default 30 minutes, 5 USD and no turn limit) and refuses `tokens`. Codex takes `minutes` and `tokens` (by default 30 minutes and 2,000,000 tokens) and refuses `usd`, `turns` and a Grant with `unix_sockets` or `command_minutes`. A file may also name `agent:` at its top, for each Agent step that names none. A step fails on `fails_on`, such as `{outcome: [blocked]}`, besides the failures cdeck finds itself. It may declare [`ask`](#asking-adr-0021). A Claude Code step can use the skills of your enabled plugins and the personal skill in `~/.claude/skills` that `skill:` names. Only that one is loaded, so it can't call your other personal skills, and it wins over a plugin's skill of the same bare name. The repository's own `.claude/skills` are not loaded.
- **model:** one prompt to a model and one structured answer, with no tools (ADR-0028). It has `prompt:`, a required `output:` (as an Agent step's), `backend`, `model`, `limits` of `minutes` only (30 by default), `fails_on`, `ask` and `track`, which act as on an Agent step. It has no `skill`, `changes_files`, `grants`, or `usd` and `turns` limits, Later Steps read `{{ <step>.<field> }}` of its output as of an Agent step's.
  - `backend: <name>` names a [Backend](../setup.md#backends) set in cdeck's Settings, never an address, so a file the web writes can't send text anywhere. Left out, the step runs on Claude. A file that names a Backend that isn't set is invalid, with its error on the Workflows page, and never runs on Claude instead. Removing or renaming a Backend makes the files that name it invalid until it is set again.
  - On a local Backend the Attempt is [one call to Ollama](#model-steps-on-a-local-backend). A failed local Attempt is [followed once by one on Claude](#fall-back-to-claude).
- **condition:** `value:` names one earlier value, matched exactly against `cases:`, with a required `otherwise` (it may be empty). No expressions. After a branch the Run carries on with what follows the Condition. There are no jumps and no `end`.
- **issue:** adds or removes labels and posts a comment on the Task's Issue, at least one of the three, literal labels only, and nothing else (ADR-0010).
  Instead of those, an issue step may **create** a list as Sub-issues (see [Creating Sub-issues](#creating-sub-issues-adr-0023)).
- **notify:** sends its message, naming the Task.
- **gate:** `message` and `answers` (at least one, no default), both required. Later Steps read `{{ <gate>.answer }}` and `{{ <gate>.note }}` (ADR-0016). Each item of `answers` is a name, or an object `{answer, does}` where `answer` is the name and `does` is optional plain text saying what that Answer will do. A bare string stays valid, and the two may be mixed. Names are non-empty and unique within the Gate, whichever way they are written; an empty name, a duplicate, an unknown key in an object, or a `does` that is not text makes the file invalid. Everything that reads the answers uses the names: `{{ <gate>.answer }}` is the name, a Condition on it takes the names as its cases, and an Answer is checked against them. `does` is shown at the Gate (see below) and does not change what an Answer does.
  ```yaml
  answers:
    - go
    - { answer: no, does: Nothing is written to the Issue. }
  ```
- **delegate:** `tasks`, `workflow` and `approved_by`, all required. Begins a Child Run on each Task a creating Issue step made (see [Delegating](#delegating-adr-0024)).
- **join:** `delegate`, required: the id of a Delegate step that comes before it on every path. The Run waits for that step's Child Runs (see [Joining](#joining-adr-0024)). Later Steps and Conditions read `{{ <join>.outcome }}` and `{{ <join>.summaries }}`.
- **combine:** `join`, required: the id of a Join step that comes before it on every path. cdeck, with no Agent, merges the Completed Child Runs' branches onto the Parent Task's branch (see [Combining](#combining-adr-0029)). Later Steps read `{{ <combine>.combined }}`, `{{ <combine>.branch }}` and `{{ <combine>.tip }}`.

### Creating Sub-issues (ADR-0023)

An Issue step may create the items of an approved list as Sub-issues of the Run's Issue. It does nothing else: it may not also add or remove labels or comment.

```yaml
- id: make
  type: issue
  create: { from: decompose.subtasks, add: [spec-child], max: 8 }
```

- `from:` is `<step>.<field>`, which must be a required `array` field of the `output` of an earlier Agent step. Each item is an object with a text `title`, a text `body` (it may be empty) and optionally `blocked_by`, the index (from 0) of one earlier item in the list. Other keys of an item are ignored.
- `add:` are labels written on every Issue created, literal like all labels. They come only from the file, never from the list. `max:` is how many items the list may hold, 8 unless said.
- **A Gate must lie on every path** from that Agent step to the creating step, so that a list nobody saw never reaches GitHub. A file where some path has none, such as a Gate before the Agent step, or a Gate in only one branch of a Condition, is refused.
- Before anything is written, the step fails if the list is longer than `max`, if an item has no title or body of text, if an item has more than one blocker or a `blocked_by` that is not the index of an earlier item (`list_invalid`), if the repo lacks a label in `add`, or if the repo supports no Sub-issues or no issue dependencies (`github_unsupported`, which says which).
- It then creates the items in the order of the list, through `gh`, and makes each a Sub-issue of the Run's Issue. Each title and body has no `@` that notifies anybody, and the body has no HTML comment of its own. Each body ends with a visible line saying that cdeck created it from the Run, then a hidden marker naming the Run, the Step, the time the Run was created and the item's place in the list.
- The labels are recorded as cdeck's own before they are written, so they never fire a Trigger (ADR-0018).
- After creating, cdeck runs a Sync. The step succeeds only when every Issue it created is an open Linked Task. Otherwise it fails (`sub_issues_not_linked`).
- Each item with a `blocked_by` gets a native "blocked by" link to the Issue created for that earlier item.
- A failure part-way leaves what was created: nothing is undone. **Retry** carries the step out again within the same Run and creates only what is missing: before creating an item, cdeck looks among the Run's Issue's Sub-issues for one whose body holds that item's marker and reuses it, writing only the blocking link it lacks. The result of the retried step lists every item, reused or new. An Issue created but not yet made a Sub-issue when the failure struck is not found by the marker and is created again.
- The step's result lists the items in order, each with its place in the list (`index`), its `issue_number` and its Task (`task_id`). You Dispatch a Run on each Sub-issue's Task by hand, or a [Delegate step](#delegating-adr-0024) begins them from the same Answer.

### Delegating (ADR-0024)

A Delegate step begins a **Child Run** of another Workflow on each Task that a creating Issue step made. The Run that has the Delegate step is their **Parent Run**.

```yaml
- id: hand
  type: delegate
  tasks: make            # the id of the creating Issue step
  workflow: implement    # a Workflow file's name without its extension
  approved_by: ok        # the id of the Gate whose Answer approves it
```

- `tasks` must name an Issue step with `create` that comes before the Delegate step on every path.
- `approved_by` must name a Gate that lies on every path from the Agent step that makes the list to the creating step, so that the Answer is to the list that was written. Any other Step, or a Gate before the list was made or after it was written, makes the file invalid.
- The child Workflow may not contain a Delegate step: there is no nesting. A file whose `workflow` names a file that has one, or names itself, is invalid where the file can be read. It is checked again when the step runs, when the file may have changed.
- **Approval.** Your Answer at the `approved_by` Gate is the Approval of every Child Run, as your Dispatch is for any Run (ADR-0013). Each Child Run records the Gate, the Answer and when it was given, and its Parent Run. Nothing else the Parent Run does begins a Run, and labels chain nothing.
- **At that Gate cdeck itself shows** the child Workflow and the list as it will be written (titles and bodies without HTML comments, with no `@` that notifies). The Gate's message is not checked and needn't say it.
- When the step runs it fails, with nothing begun, if the named Workflow can't be read, is invalid, doesn't name the Project or has a Delegate step (`child_workflow_unusable`), or if a Task it names is no longer an open Linked Task, is in Done or already has an unfinished Run (`child_task_unavailable`). Retry runs it again.
- **Text.** A Child Run holds the title and body that cdeck wrote, in the same form the Issue was created with, and no Comments. If the Issue was edited since, the Child Run still begins, and says so: its `issue_edit_note` (on the Run and on its Card summary) shows as a line on the Card and on the Run page. It is checked when the Child Run's first step begins, so a stacked child that waited for its blocker notices an edit made meanwhile.
- **Order.** Child Runs begin in the order of the list, each as any Run does: behind the cap of one Agent step and the Plan threshold, so they run one after another and are Queued meanwhile.
- The step succeeds once every Child Run has begun. Its result lists them as `runs`, each with its `index`, `task_id` and `run_id`. Without a [Join step](#joining-adr-0024) the Parent Run goes straight on, and with nothing after the step it Completes while its children are still Queued.
- **Stacking.** A Child Run whose item had a `blocked_by` waits in the Queue, with `queued_for` `blocker`, until the Child Run of that earlier item is Completed (a Failed blocker keeps it waiting until you Retry it). If that Child Run is Cancelled, by you, by cdeck or by its Task being deleted, the waiting child is Cancelled too, with `cancelled_by` `blocker_cancelled`, and so is any child stacked on that one, down the chain; the Join then counts them as Cancelled. It takes no place under the cap and holds up no other Run. When its Task's Worktree is made, which is at its first step that changes files, the branch starts at the tip of the blocker's branch as it is then, and that commit is recorded on the Run as `base`. If that branch is gone, or no longer holds the commit the blocker's Run Completed with, the step fails with `base_unavailable`: there is no fallback to the default branch. A Child Run without a blocker starts from the default branch.
- **Commits.** cdeck never commits: the child Workflow's Agent step does. A Child Run that would Complete with no commit ahead of its base (the default branch, or `base`) is Failed instead, with `nothing_committed` on its last Agent step, and a Retry runs that step again.
- **Cancel.** Cancelling a Parent Run cancels its unfinished Child Runs, with the same reason. Cancelling a Child Run leaves its Parent Run going. Deleting the Parent Run's Task cancels the children and leaves them with no Parent Run.

### Joining (ADR-0024)

A Join step makes a Parent Run wait for the Child Runs of a Delegate step, so that a Step after it, such as a review, can run over the whole stack.

```yaml
- id: wait
  type: join
  delegate: hand         # the id of the Delegate step
```

- `delegate` must name a Delegate step that comes before the Join on every path.
- While it waits the Run is **At a Join**. That is an unfinished state, so the Task still has no other Run. It runs nothing, so it takes no place under the cap of one Agent step and holds up no Run, its children included.
- The Join completes when every Child Run is Completed or Cancelled. A **Failed** Child Run holds it until that Run is Retried (it can't be skipped), and an **Asking** one keeps it waiting like any Run that has not ended.
- The step's result has `outcome` and `summaries`. `outcome` is `completed` when every Child Run Completed, and `some_cancelled` when any was Cancelled, by you or by cdeck (for instance because its Task reached Done, or was deleted). `summaries` lists the `summary` that the last Agent step of each Child Run gave, in the order of the list, leaving out a Child Run that has none. A template writes the list one item to a line.
- A Condition may read `<join>.outcome`; its cases are `completed` and `some_cancelled`.
- **Cancel.** Cancelling a Run At a Join cancels its unfinished Child Runs, as for any Parent Run.

### Combining (ADR-0029)

A Combine step gathers the work of a Breakdown onto the Parent Task's own branch, so that the Parent Task holds all of it in one place.

```yaml
- id: combine
  type: combine
  join: wait             # the id of the Join step
```

- `join` must name a Join step that comes before the Combine step on every path. A file where it doesn't is invalid, with the reason stated, so that combining never runs while a Child Run may still be committing.
- cdeck does the work itself, in the Parent Task's Worktree. The step is not an Agent step: it runs no Agent and takes no place under the cap of one Agent step. It pushes nothing and writes nothing to GitHub; you open the Pull request yourself.
- If the Parent Task has no Worktree the step makes one by the usual rule, from the freshly fetched default branch. It waits, as an Agent step that changes files does, for a cancelled step of the Task to stop, for the Task's Session to end and for a Worktree to be made (`queued_for` `stopping`, `session` or `worktree`). With Parallel Sessions off it fails with `parallel_sessions_off`.
- It merges, in list order, the commit each Completed Child Run ended with (not the tip its branch has since moved on to), leaving out any that the commit another Completed child ended with already holds (compared commit to commit, so a branch that has since moved on changes nothing), so only the ends of the stack are merged. A merge is an ordinary one: it fast-forwards where it can, so a chain of stacked children fast-forwards to the last, and otherwise makes a merge commit. Nothing is rebased, cherry-picked or squashed, no child's branch is touched, and commits already on the Parent Task's branch stay. If a child's branch no longer holds the commit its Run Completed with, the step fails with `base_unavailable` and merges nothing.
- The merge is all or nothing. If a branch does not merge cleanly the step fails with `combine_conflict`, naming the child's branch, the Parent Task's branch and the files that clash, and the Parent Task's branch, index and Worktree are left as they were. If putting them back fails too, the step fails with `branch_not_restored`, naming the commit the branch began at, and the branch should be checked by hand. If the Parent Task's Worktree has uncommitted or untracked files the step fails with `worktree_dirty` before merging anything: cdeck never commits, stashes or discards for you. Resolve either by hand in a Session on the Parent Task and Retry: once its branch holds every tip the step succeeds having merged nothing. A Cancel during the merge waits for it to finish or roll back, so the branch is never left half merged.
- If the branch already holds every commit, the step succeeds having merged nothing.
- The step's result has `combined`, `left_out`, `branch` and `tip`. `combined` lists each Completed Child Run, in list order, as `{index, task_id, run_id, issue_number, title}`; `left_out` lists each Cancelled Child Run in the same shape, and a Child Run whose Run is gone with only its `index`. Only Completed children are combined: a Cancelled child is left out, and a Failed one can't be, because it holds the Join. A Workflow that would rather not go on when a child was Cancelled puts a Condition on the Join's `outcome` before the step. `branch` is the Parent Task's branch and `tip` its commit after combining. Later Steps can use `{{ <id>.combined }}`, `{{ <id>.left_out }}`, `{{ <id>.branch }}` and `{{ <id>.tip }}`; a list renders one item to a line, as the Join's `summaries` do.
- The Run page shows the step with its branch, the Sub-issues it combined and those it left out. The Card names the step only while it runs.

### Asking (ADR-0021)

An Agent step, file-changing or not, may say when its output means it has questions that only you can answer, and which field holds them:

```yaml
ask: { when: { outcome: [needs_info] }, questions: comment }
```

- Both keys are required. `when` has the shape of `fails_on` and is matched the same way: it matches if any field it names has one of the values given for it. Each such field must be a required `enum` of the step's `output`, and each value one of that `enum`. `questions` names a required text field (`type: string`) of the `output`. Anything else makes the file invalid.
- After an Attempt succeeds, the output schema, `fails_on` and the checks after a file-changing step are applied first, and a failure wins. Only then, if the output matches `when`, the Run is **Asking**: the Step waits, and no later Step is reached.
- You answer in cdeck with 1 to 10,000 characters, spaces at either end not counted. **Go with recommended** answers with that phrase, followed after a blank line by anything you typed, 10,000 characters in all; it is always offered. Nothing is written to GitHub because a step asked, and answering does not read the Issue again: the Run keeps the copy you approved.
- You may instead **carry on without answering**: the Step succeeds with its output unchanged, no Attempt is added and the next Step begins. The round keeps its questions and has no Answer.
- Each of the three is final, is refused unless the Run is Asking, and is refused if meant for an earlier round.
- The Answer runs the same Step again as a new Attempt, in a new conversation, under the file's limits. It waits its turn like any Agent step. Its prompt is the skill invocation and the rendered `prompt`, followed by every round so far, each with its questions and your Answer. A Retry of a later failure keeps the rounds. Where the step failed after an Answer before its new Attempt began, Retry also runs it under the file's limits, with any you raise.
- The new output replaces the old, so later Steps see only the latest. There is no limit on rounds. A step that changes files finds in the Worktree what the earlier Attempts left there.
- Accepting the branch or tag changes of a step whose output also matches `ask` leaves the Run Asking instead of carrying on. Once you answer, the step no longer counts as accepted, as it runs again and is checked afresh.
- While Asking, a warning that doesn't stop you says if the Issue's title, body or Comments differ from the Run's copy, as at a Gate.

### Tracks (ADR-0026)

See [Tracks](tracks.md) for using them, and [Example Workflows](README.md) for the reference file of each Track.

- A Task's Track is `trivial`, `small`, `large` or `human`, or none (untriaged). The first three are ordered, up towards `large`. A Project picks one Workflow for Triage and one each for `trivial`, `small` and `large`, stored in cdeck. `human` has none.
- An Agent step may declare `track: { when: { outcome: [routed, escalate] }, value: track, reason: reason }`. The first three keys are required. An optional fourth, `overlaps: <field>`, names a required field of the `output` with `type: array` and `items: {type: integer}`. `when` has the shape of `fails_on`. `value` names a required `enum` field of the `output` whose values are all Track names, and `reason` a required text field. Anything else makes the file invalid.
- After an Attempt succeeds and `ask` does not hold it, an output matching `when` changes the Track and ends the Run at that Step as Completed, with later Steps Skipped. When the Track changes and that list is not empty, the stored reason (Task, Run, Gate and Notifications alike) becomes `<reason> Overlaps open #12, #34.`, with the numbers in the model's order and without repeats. It is advisory: it never changes the Track or the outcome. (Built: a failing output schema, `fails_on`, a ref check or `ask` wins over `track:`. A change to the Track the Task already has ends the Run and changes nothing. The Gate shows the reason as the Agent's text, never filled as references.) Moving up first holds the Run At a Gate that cdeck adds (a Step keyed `cdeck:track`, recorded in the Run only, so the Run's copy of the file is not edited), with the answers `go` and `no`, showing the old and new Track, the reason and the Workflow picked for the new one. `go` changes the Track, Completes the Run with later Steps Skipped and begins the follow-on Run approved by that Answer. `no` leaves the Track and Completes the Run.
- A Track change by a Run on an untriaged Task, or down, begins one Run of the new Track's Workflow, approved by the ending Run's Approval. A change up begins one approved by your `go`. A change to `human` notifies you (the Notification names the Task, not the Agent's reason), and one to the same Track does nothing. A Task's Track records its source as `triage` (a Run set the first Track), `escalation` (a Run moved it) or `override` (you set it), the same words a Run records. `▷ Run` copies it onto the Run. A kept output (after Carry on or Accept) changes the Track like a passing one. A Run whose Approval was carried over needs the Gate for any change that would begin a Run. The exception is a Track chosen by a Step that had an Attempt on a local Backend, including one a Claude fallback then answered: it begins no Run, and waits for your Dispatch ([Tracks](tracks.md#what-approves-the-next-run), ADR-0028).
- A Workflow that declares `track:` on any Step is refused as a Delegate step's `workflow` (ADR-0024).
- An empty pick, or a picked Workflow that is invalid or doesn't name the Project, refuses the Run with the reason, with no fallback.

### Grants and values

- Everything that widens what an Agent step may reach sits in a named `grants:` block in the same file: domains, read paths, web tools, Unix sockets and the command timeout, machine-specific paths included. Its limits are set on the Step. A Step's grants add up. Nothing can turn the sandbox off, add MCP servers, hand over credentials or remove the time or spend limit (ADR-0013). Which read paths are refused is below.
- A path under `read:` is absolute, `~` or starts with `~/`, and has none of `* ? [ ] { }`. It is refused where it is a protected location, is inside one or contains one, so `~`, `/`, `~/.config` and `~/.local` are all refused. It is judged both as written and with symlinks resolved, against each location as written and resolved, whether or not the location exists. Granted directories are not scanned. Protected are:
  - keys and keyrings: `~/.ssh`, `~/.gnupg`, `~/.password-store`, GNOME's `~/.local/share/keyrings` and `~/.gnome2/keyrings`, KDE's `~/.local/share/kwalletd` and `~/.kde*/share/apps/kwallet`;
  - cloud and containers: `~/.aws`, `~/.azure`, `~/.config/gcloud`, `~/.kube`, `~/.docker`;
  - tool logins: `~/.config/gh`, `~/.netrc`, `~/.git-credentials`, `~/.config/git/credentials`, `~/.npmrc`, `~/.pypirc`, `~/.cargo/credentials`, `~/.cargo/credentials.toml`;
  - the Agent: `~/.claude.json` and `~/.claude`, except `~/.claude/skills`, `~/.claude/plugins/cache`, `~/.claude/plugins/marketplaces` and what is inside them; and Codex's `~/.codex` (and `$CODEX_HOME` where it is set elsewhere, which holds `auth.json` and your conversations), except `skills` and `plugins/cache` in it and what is inside them;
  - browser profiles: Firefox, Chrome and Chromium, with their Snap and Flatpak locations;
  - cdeck: its configuration directory, data directory (which holds the Worktrees it makes by default) and database file with SQLite's side files, wherever configured;
  - runtime: `/run` and `/tmp`.

  Where `XDG_CONFIG_HOME` or `XDG_DATA_HOME` moves any of these, the moved location is protected as well as the default one.
- Every Grant in a file is checked, used or not, and a refused path makes the file invalid, with an error naming the Grant and the path. The paths of a Step's Grants are checked again as each Attempt starts: one refused by then, as when a link has changed, fails the Step before the Agent starts. A path is never silently dropped and there is no override. Only these known locations are refused: you remain responsible for other secrets under a path you grant, such as a `.env` file or a token in a marketplace's git URL (ADR-0013).
- `{{ ... }}` is a plain reference: `issue`, `task.title`, `open_issues`, `files`, `commits`, `glossary` or `<step>.<field>`. No filters or logic. It may name only a Step certain to have run. Lists render one item per line. The Issue text appears only where `{{ issue }}` is written. The four context names are described under [Context for Model steps](#context-for-model-steps).

### Triggers (ADR-0018)

A Trigger names one label. It is live while its file is valid, it does not say `enabled: false` and no other enabled Trigger of the same Project names the label. Sync compares an open Issue's labels with those stored on its Task, ignoring case: a gain fires, a stored label never does, and cdeck's own label writes never do. Rules on repeats, drops, clashes, many at once, downtime and the Project's first Sync are in the ADR. A dropped gain leaves a note on the Task's Card until you dismiss it. Sync compares a closed Issue's labels the same way once it records the close, and the gain it finds there is always dropped with a note (a Task kept back from removal, its close unrecorded, is not compared); seeing a label on a closed Issue keeps the record of cdeck's own write of it (below).

cdeck records each label before its Issue step writes it, and notes when the write succeeded. While the record stands, seeing the label is no gain. A Sync drops it when it sees the label on the open Issue of a Linked Task, or sees the Issue, open or closed, without it and began reading GitHub after the write succeeded. Your next adding of the label then fires. Otherwise the record stays: a closed Issue still has the label, the Sync began reading before the write succeeded, the Sync did not read the Issue, or it failed. A record whose write was never noted as succeeded (made by an earlier cdeck, or cdeck stopped just after writing) is dropped only by being seen on the open Issue. One limit is accepted: a label cdeck wrote that is removed and added back before any Sync does not fire.

In the file it is the top-level `trigger: {label: needs-triage}`, with `enabled: false` to switch it off; one per file, no other keys.

## Starting and ending a Run

- **Approval** is your Dispatch or, for a Trigger, a label you added yourself (ADR-0013). A Dispatched Run gets the Issue's title, body and visible Comments as you were shown them, is refused if they changed before cdeck read them, and keeps that copy. A triggered Run gets the title and body as Sync read them and the Comments as they are when it begins. cdeck does not yet check who added a label ([#270](https://github.com/razorblade23/cdeck/issues/270)).
- In a Run, only Issue steps write to GitHub, and a Sync follows each (ADR-0010, ADR-0003). The one other write to GitHub is the draft Pull request that only you open, by hand (ADR-0020; see [Opening a Pull request](../worktrees.md#opening-a-pull-request)).
- An Issue step's comment ends with a hidden marker naming its Run's id, the Step and the time the Run was created. A Step run again after a restart posts no comment if that marker is already on the Issue. The time keeps a deleted Run's comment from counting for a later Run given the same id.
- A Run is Queued, Running, At a Gate, At a Join, Asking, Completed, Failed or Cancelled. The first five are unfinished. An Asking Run waits as long as you leave it, survives a restart, and can be Cancelled. A failed Step fails the Run, with no "continue on error". Retry carries on a Failed or Cancelled Run, though only a Failed one can be retried so far ([#272](https://github.com/razorblade23/cdeck/issues/272)). Accept is offered only where a Step failed solely because branches or tags changed. Both are by hand and count as Approval. Nothing is retried automatically (ADR-0013, ADR-0015, `GLOSSARY.md`).
- cdeck notifies you when a Run reaches a Gate, each time it starts Asking, when it fails or is Cancelled by something other than you, and when a Notify step runs. A Task reaching Done counts as that, even when you moved it; deleting or Dismissing one does not. Following one opens that Run's page. The Notification for Asking names the Task and does not carry the questions.
- A Task reaching Done, or being deleted or Dismissed, Cancels its Run, whether you or Sync did it. A deleted or Dismissed Task's Runs and their logs are removed with it, except a log the supervisor is still writing. A Project with an unfinished Run, or a cancelled Agent step that is still stopping, can't be archived or have its working directory changed.

## Agent steps

- The interface, record and supervisor are ADR-0019. Containment, the profile and what a step may reach are ADR-0013. Waiting for a Session or the cap, which Worktree a step uses and the cap itself are ADR-0012; waiting for the Plan limits is ADR-0017. Survival of restarts and storage are ADR-0015.
- Cost, tokens and Plan limit readings per attempt, the optional hold and Stopped by Plan limit are ADR-0017.
- Queued steps start oldest Run first, across all Projects. A Run that was just Dispatched, begun by a Trigger, Answered, Retried or Accepted does not take a free place an older Queued Run could use, even where the cap is above 1 and there is a free place for each: both then start on a later look. With no such older Run and nothing else to wait for, its step starts at once, except that a step still needing a Worktree after a Gate's Answer, carrying on without an Answer, a Retry or an Accept stays Queued until the next look. Only a Run going straight on by itself to its next Agent step may go ahead. A Queued Run that cannot start for a reason of its own holds up no other ([Queued Runs](using.md#queued-runs)).
- Cancel marks the Run, its Step and its Attempt Cancelled at once, while the supervisor may still be ending the Agent. Until the supervisor has gone, also across a restart of cdeck, the step counts as running (ADR-0011, ADR-0012):
  - opening a Session on the Task, Resume included, and removing its Worktree are refused, saying that the cancelled step is still stopping;
  - opening a Pull request for the Task is refused too (ADR-0020), while one already open is still linked;
  - the step keeps its place under the cap;
  - a new Run on the Task, by Dispatch, Retry or Trigger, is accepted but stays Queued, waiting for the step to stop even where the cap has room, and starts by itself;
  - the Worktree of a Task in Done is removed once the step has stopped, if the Task is still in Done and the usual rules allow it;
  - a Task without a Worktree can be deleted or Dismissed at once, its Agent still counting under the cap; with a Worktree that is refused;
  - the Project can't be archived or have its working directory changed.

  The cancelled Run's Card and Run page have no state or marker of their own for this, and nothing frees the Task sooner.
- A cancelled Attempt's cost appears once its step has stopped, if the Agent reported one, as do its turns, duration, tokens and Plan limit readings, which count for the Plan limit hold like any other. Nothing else about the Attempt or the Run changes then (ADR-0017, ADR-0019).
- The model an Agent step runs with is the first of these that is set:
  1. the model chosen for the Run at Dispatch, if it was chosen for this step's Agent. The Run records that Agent with the model (Runs from before it was recorded are Claude Code's), keeps both for a Retry, and passes both on unchanged to the Child Runs a Delegate step begins and to the follow-on Run after a Track change;
  2. the step's own `model:`;
  3. the Default model of the step's Agent, unless the Agent no longer offers it;
  4. none, so the step is given no `--model` and the Agent picks its own.

  A model chosen at Dispatch therefore beats the `model:` of the steps of its Agent, and only theirs: the steps of another Agent take their own `model:`, then their Agent's Default model (a Codex model never reaches a Claude Code step, nor a Claude model a Codex step). The Dispatch request names the model's Agent (`model_agent`, Claude Code where left out), and Dispatch refuses a model that Agent doesn't offer (`unknown_model`) and begins no Run. A model carried over to a follow-on or Child Run is not checked again: one its Agent no longer offers is passed on as it is, and fails that Attempt with the Agent's own error. Each Agent has its own models and Default model ([ADR-0033](../adr/0033-each-agent-offers-its-own-models.md)). A Codex step takes, in order, the model chosen at Dispatch for Codex, its own `model:`, then Codex's Default model if Codex still lists it, else none, which leaves it to Codex. A Codex step's `model:` is passed on as written and is not checked against Codex's list when the file loads: an id Codex rejects fails that Attempt with Codex's own error. A triggered Run has no chosen model. The Handoff note's model and the skill listing are not affected.
- A Model step that names no Backend is carried out as an Agent step is: Claude Code headless under the supervisor, with an Attempt record (ADR-0019) that the Run page and inspector show alike. It is given no tool (`--tools ""`) and starts in an empty directory, so it needs no Worktree and never changes files. It takes a place under the cap and is held by the Plan limits like an Agent step, takes the model by the order above, and is not offered Steering.
- **Checks after a step that changes files (ADR-0013).** cdeck compares every branch and tag, and the Agent configuration below the top of the step's directory (`.mcp.json` and everything in a `.claude`, `.codex` or `.agents` folder), with what they were as the step began. Nested configuration that is new, changed or gone fails the Step as `nested_configuration_changed`. Folders git ignores under the ignore rules in force when the step began are left out and not walked, so a `.venv` or `node_modules` made by an install is not a change. Never left out: a folder named `.claude`, `.codex` or `.agents` or a `.mcp.json`, however it is ignored, and a folder that held configuration git tracked at the start. If the step created, changed or removed any ignore-rules file, nothing is left out, so a step can't hide a planted folder by ignoring it. Those files are the repository's `info/exclude` and every `.gitignore` except those in a folder that the rules of the folders above it ignore (a `.gitignore` that ignores itself counts, a file that can't be read counts as its own state). An Attempt made before cdeck kept the rules is checked in full. If git can't be read the Step fails as `checks_unavailable`.

#### Codex Agent steps (ADR-0030)

- A step with `agent: codex` runs `codex exec --json` under the same supervisor and record as any Agent step. The prompt goes in on standard input, and a skill is invoked as `$name`. The step's `output:` schema is passed with `--output-schema`, and the step succeeded when Codex finished its turn with its last message as that object. Every Codex failure exits with 1, so the exit code decides nothing.
- Codex has no tool list. cdeck passes it a permission profile of its own, as `-c` overrides (never `-s`, which would replace it), with approvals `never`, no user configuration, rules or hooks, and web search off:
  - `:minimal` is readable, which leaves out your home directory. Codex's own program directory is readable, as its sandbox runs it. `~/.codex`, `$CODEX_HOME` and `$XDG_RUNTIME_DIR` are named out of reach where they exist.
  - The step's directory is writable if the step `changes_files`, otherwise only readable; so is the repository's `.git`, and for a Worktree its shared `.git` and its own entry under `.git/worktrees`, which Git needs to commit. `.codex/` and `.agents/` at the top of the directory stay read-only even where they don't exist yet.
  - A private temporary directory (`TMPDIR`, Codex's `:tmpdir`) is writable, and removed when the step ends. There is no network and no socket, but as Grants give.
  - The environment holds only `HOME`, `USER`, `LANG`, `PATH`, `TMPDIR` and `CODEX_HOME` where you set it: no `TMUX`, API key or token.
- The profile covers the patch tool as well as shell commands. A patch the sandbox refuses is not in the stream, so it is read from Codex's conversation file (`~/.codex/sessions/**/rollout-*-<id>.jsonl`, which a step keeps) and shown as a permission denial; it fails nothing.
- Codex makes its own conversation id and reports it first thing in the stream. The Attempt has it from the moment the step ends; a step that dies before it has no conversation, so [Resume](using.md) is not offered, and a Retry begins a new one.
- Codex reports tokens and no cost: the cost of a Codex step shows as not reported, never $0, and its turns too.
- **Token limit.** A Codex step has `limits.tokens` (2,000,000 where the file gives none) in place of a spend limit. The supervisor reads the running total from Codex's conversation file twice a second (the last `token_count` record, its `total_token_usage.total_tokens`, which counts cached input) and, once it passes the limit, ends the step in stages (SIGINT, then SIGTERM, then SIGKILL) as it does at the time limit. The Attempt is Failed with the reason `token_limit`. Codex records a total only after each model call, so a step overshoots by up to one call. The Run page shows the tokens used beside the limit ("12,345 of 2,000,000 tokens"), live while the Attempt runs, and its cost as "cost not reported". Cancel and the time limit end a Codex step the same way: SIGINT first (Codex interrupts its turn and exits 1, printing no usage), then SIGTERM, then SIGKILL. The tokens of such a step, and of a cancelled one once it has stopped, come from the conversation file (`tokens_used`), as does its conversation id, which the cancelled Attempt keeps. **Retry** takes `limits.tokens` for a Codex step and refuses `usd` and `turns` (and `tokens` for a Claude Code step) with a 422 `limit_not_taken`. The reader of those totals, `token_totals` in `agents/codex/stepping.py`, reads only the end of the file.
- Grants widen only what they name:
  - `domains` turn the network on through Codex's proxy (`--enable network_proxy`, with `network.domains` allowing each domain), so that egress is only to those domains. A request to any other domain is answered 403, which ends the whole command that made it, not only that request. A step whose proxy can't start fails as `sandbox_unavailable`; it never runs with the network open. Without domains there is no network and no proxy.
  - `web_tools` turns on Codex's web search (`web_search="live"`), which is otherwise off; it opens no network of the step's own.
  - each `read` path is added to the profile as readable, and nothing else changes: it never lowers what the step may write, and the paths [refused](#grants-and-values) stay refused. `~/.codex`, `auth.json` and your conversations can't be granted; `~/.codex/skills` and `~/.codex/plugins/cache` can. With such a path granted, `~/.codex` is not named `deny` (a denied directory would hide the path in it): the home is unreadable all the same, and only that path shows.
  - `command_minutes` has no Codex counterpart, so a Codex step's Grants may not give it (the Workflow file is unusable, naming the Grant); the step's `minutes` limit still ends it. `unix_sockets` is refused in a Codex step's Grants too, as its sandbox blocks every socket.
- **Skill check.** Codex takes an unknown `$name` for text and would spend on it, so before launching a step with a `skill:` cdeck lists Codex's skills for the step's directory (a one-shot `codex app-server`, which sends no prompt) and fails the step as `unknown_skill` ("There is no skill 'name'.") without launching `codex exec`. A skill given by its bare name matches a plugin's `plugin:skill` as it does for Claude Code; one given with its plugin must match in full. If the list can't be had the step is launched without the check. A step's adapter declares this with `checks_skill_before_launch`; Claude Code's does not, as its `init` event shows an unknown skill at once.
- **Stopped by Plan limit.** A Codex step whose turn did not complete is Stopped by Plan limit, as a Claude Code one is (no reason; the Attempt records when the limit resets), when the last `token_count` of its conversation file has `rate_limit_reached_type` set, or an `error` or `turn.failed` message it printed names a Plan limit (in Codex's words, a "usage limit"). Output that only mentions a limit is not one, and a completed turn is a success whatever the reading says. The reset time is that of the window the type names, else the fullest window, from the same reading (`resets_at`, epoch seconds); with no reading there is none. The readings the Attempt records, which hold the next Codex step, are those of ADR-0017 per Agent. These shapes come from the prototype; as ADR-0017 says of Claude Code, the first real hit confirms them, and none is provoked.
- Not yet built, so a Codex step ignores it: Steering.
- Containment was checked against Codex CLI 0.174.0 on Linux by running the prototype's probe under the profile cdeck builds (`codex sandbox`, which sends no prompt). Reading `~/.codex` and `$XDG_RUNTIME_DIR` was denied; writing the home directory failed (read-only file system); writing the step directory, `TMPDIR` and `git commit` worked; `/tmp` showed only the paths leading to the step; no host resolved, and a Unix socket gave EPERM.

#### Context for Model steps

A Model step has no tools (ADR-0028), so cdeck can fill what it should know of the Project into its text with four plain references (ADR-0032). They are valid wherever `{{ issue }}` and `{{ task.title }}` are, have no dot and so never clash with a `<step>.<field>`, and are not affected by the rule that `{{ issue }}` is refused on a Local Task. They are rendered when the Step's text is rendered, not when the Run is created, and a value is worked out only if the text names it. All come from local data: cdeck's database and `git` on the Project's working directory. None calls GitHub or the network, and none can fail a Step.

- `{{ open_issues }}`: the Project's other open Issues as Sync last saw them, one per line as `#356 Title [label1, label2]` (no brackets without labels), by number. The Run's own Issue and Task are left out. After 200 lines, a last line `and N more`. With none: `(no other open Issues)`.
- `{{ files }}`: the paths `git ls-files` lists, one per line, 300 at most, then `and N more`. Where git fails (not a repository, or a timeout): `(no files: <reason>)`.
- `{{ commits }}`: the last 20 commits at the working directory's HEAD, each as short hash and subject. Failures read `(no commits: <reason>)`.
- `{{ glossary }}`: `GLOSSARY.md` at the working directory's root, cut after 8000 characters with a final `[… cut, N more characters]`. Without the file: `(no GLOSSARY.md)`.

The values make the prompt longer; one too long for the Backend's context fails as `prompt_too_long` and falls back to Claude as below. These values are sent only to the Backend or to Claude.

#### Model steps on a local Backend

- The Attempt is one `POST` to the Backend's Ollama `/api/chat`: no tools, the step's `output:` schema as `format`, `temperature` 0, `num_ctx` the Backend's context size, and the Backend's model. The model chosen at Dispatch, and the step's own `model:`, never apply: the Backend's model always does.
- It runs under the supervisor as any Attempt does (ADR-0019): detached, so it survives a cdeck restart, ended by Cancel, held to the time limit (30 minutes by default) and recorded in the Attempt's directory.
- Before the call, the prompt and schema are estimated at about 3 characters per token. If that plus room for the answer (1024 tokens) is more than the context size, the Attempt fails as `prompt_too_long` and the Backend is not called, since Ollama would trim an overlong prompt without saying so.
- Failure reasons: `backend_not_answering` (not reached, an error status, or a reply that isn't a chat reply), `time_limit`, `output_not_matching_schema` and `prompt_too_long`. `backend_not_set` is the Backend having been removed from Settings since Dispatch: no Attempt begins, so the Step fails and there is no fallback. Of the others, see [Fall back to Claude](#fall-back-to-claude).
- Local Attempts have their own cap (Settings, Backends; 1 by default), separate from the Agent step limit and ceiling, so a local Attempt never waits for a Claude one or the other way round. They are not held by the Plan limits.
- The Attempt records its Backend and model, shows its cost as "none (local)" and not unknown, records no Plan readings, and is offered no Resume or Steering: it has no conversation.

##### Fall back to Claude

- An Attempt on a local Backend that fails as `backend_not_answering`, `time_limit`, `output_not_matching_schema` or `prompt_too_long` is followed by exactly one more Attempt of the same Step, on Claude, as a Model step on Claude is carried out (ADR-0028). It has the same prompt and output schema. Its Attempt has a note saying why the local one failed, which the Run page shows with the Attempt's Backend (none, for Claude) and model. The note is not in the prompt.
- Its model is the one chosen at Dispatch if that is a Claude Code model, else the Step's `model:`, else `haiku`: not the Default model, and never the Backend's.
- It is an Attempt on Claude in every other way: it counts against the Agent step limit and ceiling, is held by the Plan limits, and waits in the ordinary Queue, so the Run is Queued meanwhile and the failed local Attempt is not retried.
- A fallback that fails fails the Step, as its own reason says. There is no second fallback and no return to the Backend. Cancel during either Attempt ends the Run as usual.
- Retry of the Step starts a new Attempt on its own Backend again, and a failure of that is followed by a fallback again.
- A step has no Session state and leaves the Handoff note alone. You can Resume its conversation in a Session only after its Run has ended, after a confirmation (ADR-0011, ADR-0013).

## Screens

- **Dispatch:** `▷ Run` on the Card begins the Workflow the Project picked for the Task's Track (Triage while untriaged), through `POST /tasks/{id}/track-run`, and is refused with a reason, with no fallback, for `human` or an empty or unusable pick. **Run another Workflow…** lists the Workflows for the Task's Project, and an unusable one stays, disabled, with its reason. Either opens a sheet of the Step outline and, for a Linked Task, the text you approve, then **Dispatch**. `POST /tasks/{id}/runs` Dispatches any Workflow by hand, unchanged.
- **Run page** (`/runs/<id>`): a page of its own, full screen on a phone. Header with the Task, Workflow and Run state, Cancel Run (after a confirmation) and a picker of earlier Runs. A timeline in order, a Condition as "took *branch*", Steps not reached hidden unless asked for. An Agent step has a fold per attempt with time and spend against its limits, the read-only log and the reason it failed, and for an attempt that asked, its questions and your Answer. A notice to review the code of a Run that reached a file-changing Step like a stranger's pull request, with **Open Pull request** (ADR-0020). Each Attempt can be Resumed in a Session once the Run has ended.
- **Pinned at the bottom** is what needs you: a Gate (a sheet, evidence first: what the Run wants, then what each Answer will do, then the evidence, folded by default, then the Answers and the optional note, which stay at the bottom; a warning that is not blocking if the Issue changed). What each Answer will do is `gate.effects` of `GET /runs/{id}`, one entry for each answer, in order, each with the answer's name and its effect, which is cdeck's own words where it knows, else the file's `does`, else none. cdeck derives it at a Delegate step's `approved_by` Gate (how many Sub-issues it creates, the child Workflow, that the Child Runs go one at a time, and how many build on an earlier one as a stack; for the answers of a Condition on the Gate that lead to the Delegate step, or every answer where none does) and at the Gate cdeck adds for a Track change (`go`: the old and new Track and the Workflow picked for the new one; `no`: the Track stays). The Gate also carries the Task's Track, the Workflow's name and its number of Gates, shown in the evidence. Or it is an Asking Run (the questions as plain text, a box for your Answer, **Answer**, **Go with recommended** and **Carry on without answering**, and the same Issue warning), or Failed or Cancelled (the reason, **Retry from** with limits to raise, and, for a Failed Run, **Accept** with each ref's old and new value). A Cancelled Run has no such dock yet ([#272](https://github.com/razorblade23/cdeck/issues/272)).
- **Card:** an amber banner At a Gate or, reading "Has questions", Asking, a red one when Failed, the Step's name while Queued or Running (and **At a Join** while it waits for its Child Runs), a quiet "Last Run" line otherwise. **Header:** **Desk**, with the number of items that need you. Its **More** menu (**Menu** on a phone) has **Workflows**.
- **Workflows page:** tabs for **Runs** (one Project's, grouped At a Gate, Has questions (Asking), At a Join, Running, Queued and the 20 finished ones begun most recently), **Queue** (one Project's Queued Runs, oldest first, which is the [order they start in](using.md#queued-runs)) and **Workflows** (every file, with its error and its Trigger as Live, Disabled or Clashing; each opens, whatever Project it names, as a [Step tree](using.md#the-step-tree), where Steps can be [added, moved and deleted](using.md#adding-moving-and-deleting-steps) and [edited](using.md#editing-a-step), as can the [settings and Grants](using.md#editing-settings-and-grants), or as [editable YAML](using.md#editing-a-workflow-file), with one switch between them, and files can be [created, renamed, duplicated and deleted](using.md#creating-renaming-duplicating-and-deleting)).

## The reference pipeline

1. A `/triage` Agent step returns the outcome as structured output, with propose-only writes. It declares [`ask`](#asking-adr-0021) for `needs_info`, so you are asked in cdeck and your Answer runs it again.
2. A Condition on that outcome. `ready_for_human`, `wontfix`, `blocked` and any other only notify. A Condition on the category sits inside both writing branches.
3. `needs_info`, reached only by carrying on without answering: Issue steps label the category, comment the questions and relabel `needs-info`, a Notify step sends a Notification, and the Run is Completed. Once a reply arrives, Dispatch again.
4. Ready for an agent: a Gate asks you to post the brief and implement it. On "go", Issue steps write the labels and brief, an `/implement` Agent step takes the brief through `{{ triage.comment }}`, and a Notify step reports how it ended. On "no", nothing is written. The `/implement` step has a `needs_info` outcome with `ask` too; carrying on without answering there only notifies.
5. Both Agent steps' prompts require a recommended answer with every question, which Go with recommended relies on.

The file is [`triage.yaml`](triage.yaml), described in [Example Workflows](README.md).

## Not in this spec

A node-and-wire canvas, a block plugin registry, library features such as import and export, versioning of files, arbitrary DAGs, webhook triggers, and sharing or untrusted files.
