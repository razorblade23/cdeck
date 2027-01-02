# Workflow spec

How cdeck's Workflow engine behaves, in one place.
Decisions and their reasons are in the ADRs, cited where one applies.
Terms are those of `GLOSSARY.md`.
Where this and an ADR differ, the ADR wins, and this should be corrected.
Where the code does not yet do what is said here, the issue is linked.
For using Workflows in the app, see [Using Workflows](using.md).

The reference pipeline every decision was tested against is the real one: `/triage` then `/implement` on cdeck's own Issues and labels.

## Concepts

- **Workflow, Step, Run, Dispatch, Approval, Trigger, Gate, Asking, Answer, Attempt** and the Run and Step states are in `GLOSSARY.md`.
  A Run is about exactly one Task, Linked or Local, and never one in Done.
  A Task has at most one unfinished Run.
- A Run never moves a Card, counts toward the WIP limit or stops a Session (ADR-0012).
- Agent steps are not Sessions (ADR-0011) and run through a supervisor and an adapter (ADR-0019, ADR-0015).

## Workflow files (ADR-0014)

- YAML in `$XDG_CONFIG_HOME/cdeck/workflows/` (by default `~/.config/cdeck/workflows/`), `*.yaml` or `*.yml`, never read from a repository; names starting with a dot are ignored.
  The file name without its extension identifies the Workflow (where both `x.yaml` and `x.yml` exist, only `x.yaml` is read).
  It may use only ASCII letters, digits, `.`, `_` and `-`, and must start with a letter or digit; a file named otherwise is invalid, and its error says to rename it.
  `name` is shown, or else the file name; `version` is required.
  `version` is 1 or 2, and picks the rules the file is checked by ([ADR-0063](../adr/0063-workflow-version-2-adds-guards-and-a-bounded-repeat.md)).
  Version 2 admits every key of version 1, so a version 1 file with its `version` changed to 2 runs exactly as before.
  A version 1 file that uses what only version 2 has (a `guard` on a Step, a Step of `type: repeat`) is invalid, and its error says to use version 2 and where in the file it is. The published schema lists `guard` and `repeat` for either version; the check refuses them in version 1.
- `projects:` lists Projects by name.
  It is required, there is no "all", and an unknown name is an error.
- Plain data, described by one JSON Schema that cdeck publishes at `/api/workflow-schema`.
  Each Step kind in it has a `description`, an `x-use-when` line and an `examples` entry ([Step kinds](../step-kinds.md#what-each-kind-says-about-itself)).
  Unknown keys are errors.
  `description:` holds anything worth keeping.
- A Step's `output` may hold only keywords of JSON Schema (Draft 2020-12 and the older ones of draft 7), at any depth and on every Step kind that takes it: a validator ignores a key it doesn't know, but the Agent refuses the schema when the Step runs.
  Names under `properties` and the like, and the values of `enum`, `const`, `default` and `examples`, are not keywords.
  The error names the Step, the field and the key, located there; where the key has no value, it says that an unquoted comma in a one-line mapping (`{ type: string, description: Short, clear }`) can cause this.
- An invalid file is listed with its error and can't be Dispatched, with no fallback to an older version.
  The Workflows tab lists every file (`GET /api/workflows`, each with its `name` and its `file_name`, extension and all), [grouped by Project](using.md#the-workflows-tab); a Task's **Run another Workflow…** lists those that name its Project or whose `projects` can't be read.
  Files are read afresh whenever they are needed, and a Run keeps the copy it began with.
  What follows from a file's text alone (parsing it and checking it against the schema) is done once for each text, in memory; what also looks at settings, other Workflow files or paths is checked at every read.
- A file whose YAML can't be made into data, such as one with an impossible date, a value that contains itself through an anchor, or nesting too deep, is invalid like any other, with an error saying so.
- The web may write these files ([ADR-0022](../adr/0022-the-web-may-write-workflow-files.md)), only in this directory and only under names allowed above:
  - `GET /api/workflow-files/{id}` gives the file's text (with `\n` newlines), a version of its bytes, its error and, if it can't be saved, why: a name that isn't allowed, or text that isn't UTF-8 (then no text is given).
    Its `name` is the file's `name:` where that reads as text, or else null.
    Only a listed file is found.
  - `POST /api/workflow-files/{id}/validate` gives the error the listing would for unsaved text, and its `location` where that can be told, found by the check that makes the error and never read from its message.
    It also gives `sentences`: a plain sentence for each Step, nested ones too, by Step id, made from the text even when it has an error; a half-written Step gets the general sentence of its kind.
    It also gives `reads` and `used_by`, each by Step id, nested Steps too: the ids of the Steps whose output a Step takes, and of those that take its own.
    Reads covers a `{{ step.field }}` in `prompt`, `message`, `comment` or `note`, a Condition's `value`, a Delegate's `tasks` and `approved_by`, a Task step's `create.from`, a Join's `delegate` and a Combine's `join`; `fails_on` and `track` name the Step's own `output`, so they add no other Step.
    A name that is no Step of the file is left out and the error stays; the lists follow the order of the file, with each id once.
  - `POST /api/workflow-check` takes `{text, id}` and answers exactly as the check above does, for text that has no file yet, such as a Draft; the id is checked as a name too, so one that isn't allowed comes back as the `error`. Nothing is written, and an id already taken is not an error here.
    It writes nothing.
    `location.step` is the index in `steps`, followed for each Condition on the way by the branch (the place of the case among `cases` in file order, or `"otherwise"`) and the index in it, or null for no Step.
    `location.field` is the field from that Step, or else from the top of the file (such as `["ask", "when", "outcome"]` or `["grants", "g", "read", 0]`), where a case under `cases` is given as its place; it is empty for the whole.
    The name, the YAML itself and a file that is no mapping have no `location`.
  - `POST /api/workflow-drafts` with `id`, `text`, `reason` and, for a change to a file, the `version` read, keeps the text as that file's [Draft](../adr/0060-agents-may-submit-workflow-drafts-that-only-you-save.md): a row in cdeck's database, never a file here, so it is not listed, never runs, never Triggers and is not offered for Dispatch. There is one Draft per id, and a new one replaces it. It holds the text, whether the file is new, the version it was written against, the Task whose Session wrote it (none for you), the reason and the time. Text that fails the check is refused with `invalid_workflow` and the `error`; a new file whose id has a file is refused with `name_taken`. An Agent, which must be in a Session, may draft a new file, or a change to a file whose `projects:` names its Project, and is refused with `agent_forbidden` and the reason otherwise. A new file's empty or missing `projects:` becomes the Agent's Project. Deleting a Task deletes its Drafts.
  - `GET /api/workflow-drafts` lists the Drafts, newest first, each as the submit answers it (file id, whether it is new, the whole text, the version, the Task, the reason and the time); `GET /api/workflow-drafts/{id}` gives one, or `no_workflow_draft` (404). `DELETE /api/workflow-drafts/{id}` discards it (204, or `no_workflow_draft`); with `submitted`, the `created_at` of the Draft as it was read, a Draft with any other is kept and the answer is `draft_replaced` (409). An Agent is refused with `agent_forbidden` ("An Agent may not discard a Draft; only you can."). A Draft is in no Task's Card or Task endpoint.
  - `GET /api/workflow-drafts/{id}/summary` compares the Draft with the file as it is now (or with no file, where there is none): `steps_added`, `steps_removed` and `steps_changed` are Step ids, those inside a Condition's branches too, and a new file has every Step added; `projects_added` and `projects_removed` are the change in `projects:`. A Condition counts as changed for its own fields and branch labels, not for a change to a Step inside. `widens` lists, in the words of the save confirmation and worked out by the same code, the Grants, MCP servers and Triggers the Draft adds to the file as it is now (everything it has, for a new file or one that is not valid). `stale` is true when the file's version is not the one the Draft was written against, when the file it changes is gone, or when a new file's id has since been taken. `no_workflow_draft` (404) if there is no Draft.
  - `POST /api/workflow-files` with `id` (the file name without extension) and `projects` makes `{id}.yaml`, holding one Notify step, or with `template: triage` the [reference file](triage.yaml) with only its `projects` replaced.
    It is refused with `invalid_workflow` where the Projects won't do, and with `unconfirmed_widening`, listing the `changes`, where the new file has a Grant or a Trigger, unless it says `confirm_widening`.
  - `POST /api/workflow-files/{id}/rename` with `new_id` and the `version` read renames the file, keeping its extension and permissions.
    A `name:` that is exactly the old id becomes the new id, written so that it is read back as text, with all else as written; any other `name:` is kept, as is one that can't be changed in place (made by an alias, say) or a file that isn't UTF-8 or YAML.
    Such a renamed file is made in full under the new name before the old one is removed.
    Through a symlink the target's `name:` is never changed.
  - `POST /api/workflow-files/{id}/duplicate` with `new_id` copies the file as it is on disk, keeping its extension, with its Trigger `enabled: false`, its `name:`, if it has one, the new id (written so that it is read back as text) and all else as written.
    Only the text of the Trigger and the name is changed.
    A `name:` that can't be changed in place, as one made by an alias, is copied as it is, which doesn't stop the copy.
    Where the Trigger can't be switched off in place (a Trigger made by an alias or merge key, or shared through an anchor) it is refused with `trigger_not_switched_off`.
    A file that can't be read as YAML, which can't run, is copied as it is.
    One that isn't UTF-8 is refused with `not_text`.
    With `project`, a Project's name, the copy's `projects:` holds only that Project, written so that it is read back as the same text. Only that value changes besides; a comment inside a block list may go with the list, and every other comment stays. A file that names one Project this way can have Verify commands for its repository ([ADR-0014](../adr/0014-workflow-files-live-only-at-user-level.md#addendum-a-workflow-that-depends-on-a-repository-names-one-project)).
    A name that is no Project is refused with `unknown_project`.
    Where the list can't be changed in place (made by or holding an alias, having an anchor or a tag, a list in `[…]` with a comment inside, not a list, no `projects:`, or a file that can't be read as YAML) it is refused with `projects_not_changed`.
    Where the file on disk is not a valid Workflow, or doesn't name the Project, everything the copy has counts as added: it is refused with `unconfirmed_widening`, listing the `changes`, where the copy has a Grant, an MCP server or a Trigger, unless it says `confirm_widening`. Where the file names the Project, nothing is asked.
    A copy that is not valid for its one Project, as where `assess.areas` lists by hand the Areas of several, is written all the same, with its error.
    With `version`, that of the file that was read, it is refused with `file_changed` where the file no longer has it.
    A refused copy writes nothing.
  - `DELETE /api/workflow-files/{id}` with the `version` read removes the file.
  - Creating, renaming and duplicating are refused with `unusable_name` for a name not allowed above, and with `name_taken` where either extension holds it, so nothing is overwritten or shadowed.
    Renaming and deleting are refused with `file_changed` where the file no longer has the version given.
    A listed file can be renamed, duplicated and deleted even if it is invalid or badly named.
    Of a symlink, the link in the Workflows directory is renamed or removed and the target left alone; its copy is an ordinary file.
    Where both `x.yaml` and `x.yml` exist, renaming or deleting `x.yaml` brings `x.yml` into the list.
  - Runs already begun keep their copy, and are not touched by any of these.
  - `PUT /api/workflow-files/{id}` saves a file that is there; it makes none.
    It is refused with `file_changed` where the file no longer has the version given, unless it says `overwrite`, and with `invalid_workflow` and the `error` where the text is not valid, unless it says `save_anyway`.
    It is then refused with `unconfirmed_widening`, listing the `changes`, where the text widens a Grant, an MCP server or a Trigger of the file on disk, unless it says `confirm_widening` ([which saves widen](using.md#confirming-a-save-that-widens); everything counts as added where the file on disk is not valid).
    The confirmation is no defence against a request to the API, which can confirm itself.
    The write is atomic, goes through a symlink to its target, keeps the extension and permissions, and writes CRLF where the file uses it.
- How the editor behaves is in [Editing a Workflow file](using.md#editing-a-workflow-file).
- Certain Grants let an Agent step reach cdeck's own API, which can write these files.
  The accepted risk is set out in [Editing a Workflow file](using.md#editing-a-workflow-file) and ADR-0022.
- A file with an Issue step is refused at Dispatch on a Local Task, and not offered for one.
  `{{ task }}` and `{{ issue }}` work on every Task.
  A file with a file-changing Agent step is refused where Parallel Sessions are off (ADR-0012).

### Steps

A tree.
Every Step has a unique `id` and a `type`: `agent`, `model`, `condition`, `issue`, `task`, `notify`, `gate`, `delegate`, `join`, `combine`, `merge` or, in a version 2 file, `repeat`.
In a version 2 file an Agent, Model, Gate, Task or Notify step may also say [`when`](#steps-that-run-only-when-needed-adr-0080) it runs.

- **agent:** optional `agent:` (`claude-code` or `codex`; absent means the file's `agent:`, else Claude Code, never your default Agent), `skill:` and inline `prompt:`; `changes_files` (true unless said); `output:`, a JSON Schema with a top-level object, where a field a Condition reads is a required `enum`; [`findings:`](#findings-adr-0070-adr-0075); `grants:` names; `mcp_servers:` names ([below](#mcp-servers-adr-0058)); `model`; [`keep_model`](#keeping-a-steps-model-adr-0078); `thinking` (the Thinking level: `low`, `medium`, `high`, `xhigh` or `max`); `limits`; [`fallback`](#fall-back-at-a-plan-limit-adr-0081); [`notes`](#the-notes-a-step-is-given-adr-0084); and, on a step that changes files, [`verify:`](#verify-commands).
  Claude Code takes `minutes`, `usd` and `turns` (by default 30 minutes, 5 USD and no turn limit) and refuses `tokens`.
  Codex takes `minutes` and `tokens` (by default 30 minutes and 2,000,000 tokens) and refuses `usd`, `turns` and a Grant with `unix_sockets` or `command_minutes`.
  A file may also name `agent:` at its top, for each Agent step that names none.
  `thinking` is passed to Claude Code as `--effort` and to Codex as `model_reasoning_effort`; left out, the Agent's own default applies ([ADR-0033](../adr/0033-each-agent-offers-its-own-models.md#addendum-the-thinking-level-of-a-step-t-1156)).
  The file is checked against those five words only, not against what a model takes: where a model lacks the level, Claude Code runs the next lower one, and Codex refuses, which fails the Attempt with Codex's own words.
  A model chosen at Dispatch keeps it. Model steps and the `resolve`, `fix_checks` and `verify` blocks don't take it.
  A step fails on `fails_on`, such as `{outcome: [blocked]}`, besides the failures cdeck finds itself.
  It may declare [`ask`](#asking-adr-0021).
  A read-only one may [write the Pull request's description](#writing-the-pull-requests-description-adr-0067) with `pull_request:`.
  A Claude Code step can use the skills of your enabled plugins and the personal skill in `~/.claude/skills` that `skill:` names.
  Only that one is loaded, so it can't call your other personal skills, and it wins over a plugin's skill of the same bare name.
  The repository's own `.claude/skills` are not loaded.
- **model:** one prompt to a model and one structured answer, with no tools (ADR-0028).
  It has `prompt:`, a required `output:` (as an Agent step's), `backend`, `model`, [`keep_model`](#keeping-a-steps-model-adr-0078), `limits` of `minutes` only (30 by default), `fails_on`, `ask`, `assess`, [`findings`](#findings-adr-0070-adr-0075) and [`notes`](#the-notes-a-step-is-given-adr-0084), which act as on an Agent step.
  It has no `skill`, `changes_files`, `grants`, or `usd` and `turns` limits, Later Steps read `{{ <step>.<field> }}` of its output as of an Agent step's.
  - `backend: <name>` names a [Backend](../setup.md#backends) set in cdeck's Settings, never an address, so a file the web writes can't send text anywhere.
    Left out, the step runs on Claude.
    A file that names a Backend that isn't set is invalid, with its error on the Workflows page, and never runs on Claude instead.
    Removing or renaming a Backend makes the files that name it invalid until it is set again.
  - On a local Backend the Attempt is [one call to Ollama](#model-steps-on-a-local-backend).
    A failed local Attempt is [followed once by one on Claude](#fall-back-to-claude).
- **condition:** `value:` names one earlier value, matched exactly against `cases:`, with a required `otherwise` (it may be empty).
  No expressions.
  After a branch the Run carries on with what follows the Condition.
  There are no jumps and no `end`.
- **issue:** `comment`, required: posts a comment on the Task's Issue so that a reporter can be asked for something, and does nothing else (ADR-0010, ADR-0036).
  It needs an Issue, so a file with one is refused on a Local Task.
  A file whose Issue step still has `add`, `remove` or `create`, which it had before ADR-0036, is invalid, and its error shows the Task step to write instead; see [Moving your own Workflow files](using.md#moving-your-own-workflow-files).
- **task:** records the Run's results in cdeck, on the Run's own Task: `add` and `remove` (Labels, literal) and `note` (text that may name values of earlier steps), at least one of the three, and with a `note`, [`category` and `supersedes`](#a-task-steps-category-and-supersedes); or `create`, which does nothing else (see [Creating Child Tasks](#creating-child-tasks-adr-0036)).
  It works on Local and Linked Tasks alike and reads and writes nothing on GitHub.
  What it writes is cdeck's: a Label has the origin `cdeck` and a Note the author `cdeck`, each with the Run that wrote it (a Note also the step), shown in the Labels list and the timeline with a link to the Run, and named `cdeck` in `{{ task }}`, `cdeck task show` and `cdeck task export`.
  Being cdeck's, they begin no Run through a Trigger.
  A Triage label it adds takes the other one off; a Label the Task has already keeps its author.
  A step carried out again, after a restart or a Retry, adds no second Note: its Note is found by its Run and step.
  The Task step writes the Labels and the Note together with its own success, so a step is carried out whole or not at all: a Note that comes out empty or longer than 200,000 characters fails the step, with nothing written.
- **notify:** sends its message, naming the Task. The Notification shows the message as one line of at most 200 characters, so keep it short, say what you need to do or that nothing needs you, and leave the details to the Run page.
- **gate:** `message` and `answers` (at least one, no default), both required.
  Later Steps read `{{ <gate>.answer }}` and `{{ <gate>.note }}` (ADR-0016).
  Each item of `answers` is a name, or an object `{answer, does}` where `answer` is the name and `does` is optional plain text saying what that Answer will do.
  A bare string stays valid, and the two may be mixed.
  Names are non-empty and unique within the Gate, whichever way they are written; an empty name, a duplicate, an unknown key in an object, or a `does` that is not text makes the file invalid.
  Everything that reads the answers uses the names: `{{ <gate>.answer }}` is the name, a Condition on it takes the names as its cases, and an Answer is checked against them.
  `does` is shown at the Gate (see below) and does not change what an Answer does.
  ```yaml
  answers:
    - go
    - { answer: no, does: Nothing is written to the Issue. }
  ```
  An object may also have [`findings: rejected` or `findings: deferred`](#overruling-findings-at-a-gate-adr-0075), which does change what the Answer does.
- **delegate:** `tasks`, `workflow` and `approved_by`, all required.
  Begins a Child Run on each Child Task a creating Task step made (see [Delegating](#delegating-adr-0024)).
- **join:** `delegate`, required: the id of a Delegate step that comes before it on every path.
  The Run waits for that step's Child Runs (see [Joining](#joining-adr-0024)).
  Later Steps and Conditions read `{{ <join>.outcome }}` and `{{ <join>.summaries }}`.
- **combine:** `join`, required: the id of a Join step that comes before it on every path.
  cdeck, with no Agent, merges the Completed Child Runs' branches onto the Parent Task's branch (see [Combining](#combining-adr-0029)).
  It may say with `resolve` that an Agent may [resolve the Conflicts](#letting-an-agent-resolve-conflicts-adr-0038) it meets.
  Later Steps read `{{ <combine>.combined }}`, `{{ <combine>.branch }}`, `{{ <combine>.tip }}` and `{{ <combine>.resolved }}`.
- **merge:** no field beyond `id`.
  cdeck, with no Agent, merges the Task's branch through its Pull request if the Project and the Task's Track allow it (see [Merging](#merging-adr-0042)).
  The Project says how (its Merge method), and when it is read: as the step begins.
- **repeat** (version 2 only): `max`, `until` and `steps`, all required.
  Runs its `steps` as [Passes](#repeat-steps-and-passes-adr-0063).
  Later Steps read `{{ <repeat>.pass }}` and `{{ <repeat>.met }}`.

### Repeat steps and Passes (ADR-0063)

A Repeat step holds Steps of its own and runs them again and again, each time through a **Pass**, until the values they wrote match `until`, at most `max` times.
It is for a review and its fix, which then are written once:

```yaml
version: 2
projects: [mine]
steps:
  - id: implement
    type: agent
    prompt: Implement the Task.
  - id: polish
    type: repeat
    max: 2
    until: { value: review.verdict, in: [clean] }
    steps:
      - id: review
        type: agent
        changes_files: false
        prompt: "Review the work (Pass {{ polish.pass }}). The last fix said: {{ fix.note }}"
        output:
          type: object
          required: [verdict, brief]
          properties:
            verdict: { type: string, enum: [clean, fix] }
            brief: { type: string }
      - id: fix
        type: agent
        prompt: "Fix what the review found: {{ review.brief }}"
        output:
          type: object
          required: [note]
          properties: { note: { type: string } }
```

- **`max`** is required, a whole number from 1 to 3.
- **`until`** is `{value: <step>.<field>, in: [<values>]}`, written like a Condition's `value`, or a list of one or more of them, all of which must match ([ADR-0080](../adr/0080-a-step-can-say-when-it-runs-and-a-repeats-last-pass-can-end-at-its-check.md)).
  `<step>` is a Step directly in `steps`, not one inside a Condition of its body; it is an Agent step, a Model step or a Gate.
  `<field>` is a field of its output with an `enum` (a Gate's `answer` has the names of its answers), and each value of `in` is one of that `enum`.
  A value that the output has by its text matches, as a Condition's does.
- **The body** holds Agent, Model, Condition, Gate and Notify steps and nothing else: a Merge, Issue, Task, Delegate, Join or Combine step, or another Repeat step, is invalid, so that a Pass writes nothing outside the Task's branch and the Repeat is at most `max` times its body.
  A Condition in the body may nest as elsewhere, and its Steps count as the body's.
  Step ids are unique across the file, bodies included.
- **When it ends.** `until` is checked once the last Step it names, in the order of `steps`, has succeeded or was Skipped: a match ends the Repeat at once, and the Steps of that Pass not yet reached are recorded as Skipped, with the reason.
  Each value is that of its Step's latest output in any Pass, read as [`when`](#steps-that-run-only-when-needed-adr-0080) reads it. A Step with no output yet counts as matching, so only what a Step did say keeps the Repeat open. An output that lacks the field does not match.
  Otherwise the Pass goes on to its last Step, and the next Pass begins, unless `max` Passes have run: then the Repeat Fails with the reason `repeat_spent` and so does the Run.
- **`last_pass: check_only`** ends the last Pass at that check. Where `until` doesn't match in Pass `max`, the Repeat succeeds there with `met: false`, the rest of the Pass is recorded Skipped and the Run goes on; it does not Fail. A Guard on `met` still decides. It is the only value, and without the key all is as above. The Workflow editor shows it and has no field for it, and it shows a list in `until` without editing it: change both in the YAML view.
  A Repeat with a [Guard](#guards-adr-0063) on `met` doesn't Fail then: it ends, with `met: false`, and the Guard decides (see below).
- **Gates and Asking in a body** ask again in each Pass: a Step of a Pass is a new record, so a Gate waits for an Answer of its own in every Pass and never reuses an earlier Pass's, and a Step that asks does so again, with the Answers of the Passes before kept on their records. The Run page names the Pass the Run waits in.
- **Retry** of a Run that Failed in a Step of the body carries on in the Pass it Failed in: the Step begins a new Attempt as anywhere else, the Steps already succeeded in that Pass and every earlier Pass stay as they are, and the Pass goes on from there. A Run Cancelled in a Pass is Retried the same way, the Repeat step running again with it. Steering, Accept and raised limits on a Retry work for a Step in any Pass. A Run whose Repeat Failed with `repeat_spent` is not Retried: no Pass is left to carry on in.
- **Records.** Each Step of a Pass is a new record that says its Pass (`pass_number`, from 1; none outside a Repeat), so a later Pass never replaces what an earlier one did: its Attempts, output, Answers and costs stay.
  The Repeat step itself is one record, running while its Passes go on, with the output `{pass, met}`.
- **References.** `{{ <id>.<field> }}` of a Step in the body reads its latest Pass that has an output.
  In the body a Step before the reader is read as of this Pass and one after it as of the Pass before: `fix` above is empty in Pass 1, which is not a problem of the file, and the fix of Pass 1 in Pass 2.
  After the Repeat the reader gets the last Pass.
  A Step after the Repeat may name the Steps of the body up to the last one `until` names, which every Pass reaches, the Steps of the body that have [`when`](#steps-that-run-only-when-needed-adr-0080), and the Repeat's own `{{ <repeat>.pass }}` and `{{ <repeat>.met }}`.
  `pass` is the number of the Pass inside the body, and the number of Passes run after it; `met` is `true` or `false`, whether `until` matched.
- **Cancel** during a Pass Cancels the Run as anywhere else, the Repeat step and the Step at work with it.
- A version 1 file with a Repeat step is invalid: it says to use version 2.

### Keeping a step's model (ADR-0078)

`keep_model: true` on an Agent or Model step keeps it on its own `model:`: a model chosen at Dispatch doesn't reach it, nor the Claude fallback of a step with a `backend`.
It needs a `model:`; without one the file is invalid.
A step without it, or with `false`, takes the Dispatch choice as any step does.
Once a model is chosen, the Dispatch sheet names the Workflow's marked steps ("These steps keep their own model: review, suite.").
Dispatch has no second choice that overrides them.
The `resolve`, `fix_checks` and `verify` blocks don't take the key; a `verify.model` wins over the Dispatch choice anyway.

### A Task step's `category` and `supersedes`

A Task step with a `note` may say what the Note is for ([ADR-0084](../adr/0084-a-note-has-a-category-and-can-be-superseded.md)):

- `category`: one of `spec`, `brief`, `decision`, `research`, `report` or `triage` ([Categories](../comments.md#categories-and-superseded-notes)). `continuation` and `carry-over` are cdeck's own and are refused, as is any other word. Without it the Note is plain.
- `supersedes: true`: marks the Task's earlier current Notes of the same Category by Agents or cdeck as Superseded by the new one, as a mark by cdeck. Your Notes are never marked. It needs a `category`.

The marks are made with the Note, in one go with the step's success.
A step carried out again after a restart or a Retry, or in a later Pass of a Repeat, writes no second Note and so marks nothing.

The shipped files note the spec as `spec` (`breakdown`) and the brief as `brief` (`small`), each with `supersedes: true`, and what still blocks after the last review Pass as `report`.
Triage's questions get no Category.

### Verify commands

`verify:` is an optional block of an Agent step that changes files, naming its Verify commands, which cdeck runs after the step's Agent has finished (ADR-0052).
A Merge step's [`resolve:`](#merging-adr-0042) may hold one too, for the commit of a Resolution (ADR-0068).

```yaml
verify:
  commands:
    - run: ruff check .
      dir: backend
    - run: npm run lint
      dir: frontend
```

| Field | What it is |
| --- | --- |
| `commands` | required, 1 to 10 items, each `run` and an optional `dir` |
| `commands[].run` | required, not empty, a command for `sh -c`. It is literal text: a `{{ }}` in it is not filled in |
| `commands[].dir` | a path relative to the Worktree's root, the root by default |
| `rounds` | a whole number from 1 to 3, default 2: how many times at most the Agent is sent back to fix what failed |
| `minutes` | a whole number from 1 to 30, default 10: the most all the commands of one go may take together |
| `model` | a model the step's Agent offers (ADR-0033), the step's model by default |

The Agent, Grants and limits are always the step's own, so saving a `verify:` block needs no confirmation of its own.

**Missing directories.** For each Project the file names, each command's `dir` is looked for in that Project's working directory, those of Steps in Conditions and Repeats too. Where it is no directory there (a file counts as none), `warnings` gives a plain sentence, one for each Step, `dir` and Project: `Step 'implement' runs a Verify command in 'backend', which VortexTeamMonorepo doesn't have.` `GET /api/workflows` gives each file its `warnings`, the check (`POST /api/workflow-files/{id}/validate` and `/api/workflow-check`) gives them for unsaved text, and `cdeck workflow validate` prints them. It is never an error: the file stays valid and can be saved and Dispatched, as a Task may make the directory. The default `dir` never warns. There is no warning for an invalid file, for a `dir` that leads outside the working directory through a symlink, where the Project's working directory can't be read, or where the path can't be looked at.

The file is invalid when:

- `verify:` is on an Agent step with `changes_files: false` (a read-only step) or on any other kind of Step;
- the block is bare or empty, or `commands` is missing or has no item or more than 10;
- it or a command has any other key, such as `agent`, `grants`, `limits`, `prompt` or a path filter;
- `rounds` or `minutes` is out of range;
- a `run` is empty, or a `dir` is absolute or leaves the Worktree through `..`;
- `model` is one the step's Agent doesn't offer. For Claude Code that is anything but its own aliases. Codex's list changes, so for a Codex step only a Claude Code alias is refused (ADR-0033).

**When they run.** When an Attempt ends and its result would otherwise let the Run go on.
The output schema, `fails_on` and the checks after a step that changes files come first: a failure there wins, and nothing is verified.
Output that matches `ask` asks as ever, unverified, and the Attempt your Answer starts is verified like any other.
Verifying comes before `assess:` and before the Run goes on.
**Carry on without answering** and **Accept** are your own decisions and verify nothing.

**What they do.** cdeck runs every command in order with `sh -c` in its `dir`, even after one fails.
A `dir` that isn't there then fails that command as "directory not found".
It then looks at the Worktree: a tracked file with uncommitted changes, or a file git neither tracks nor ignores, is a failure too, and they are listed to commit or remove.
`minutes` bounds all the commands together: one still running then is stopped, and it and those not started count as failed, "timed out".
Meanwhile the step keeps its place under the Agent step limit and its Task's Worktree. It takes no new Plan limit check, and it can't be Steered or given more time.
The commands run apart from cdeck, as an Agent does: Cancel stops them, and after a restart cdeck reads the result if they had finished, else runs all of them again.

**The sandbox** is cdeck's own Sandbox (ADR-0057), whatever the step's Agent, with the step's own Grants: the Worktree writable, the shared `.git` as for the Agent, network and paths only as the Grants give. They never run without one.
They run in cdeck's Sandbox, which is built on [`srt`](../setup.md#requirements), Anthropic's sandbox runtime, which must be installed (the `cdeck.sandbox` package; the Agent's adapter no longer has a part in it). It reads nothing under your home but the Worktree, the shared `.git`, what a `read` Grant names and the Task's files, so grant the toolchains your commands need.

**How it ends.** If every command passes and nothing is uncommitted, the step succeeds with the Attempt's output.
Otherwise cdeck starts a [Verify round](#verify-rounds), and once no more are to be had the step fails as `verify_failed`, naming each command that failed (and "uncommitted files").
A sandbox that can't start fails it as `verify_unavailable`.
Either is a failed step like any other: under Needs you, with a Notification, and Retry. **Accept** is offered for neither, and the API refuses it (`accept_not_offered`); see [Retry and Accept](#retry-and-accept).
Branches, tags and Agent configuration are compared once more after the commands, so a change they made fails the step as after an Agent.
The Attempt keeps each command's `run`, `dir`, exit code, whether it timed out and the end of its output (the last 200 lines of each, about 20 KB in all, in the commands' order), the uncommitted files, and whether it passed.

#### Verify rounds

A Verify round is a new Attempt of the same Agent step, in a new conversation, that cdeck starts to fix what failed (ADR-0053).
It has the step's Agent, Thinking level, Grants and limits (with what a Retry raised them to), and the block's `model` where it names one, which then also wins over the model chosen at Dispatch.
It runs no skill and not the step's `prompt`, `ask`, `fails_on` or `assess:`.
It is an Attempt like any other: it waits for a place under the Agent step limit and the Plan limits, can be Steered where the Agent allows it, has an Activity line and can be Resumed, and the checks after a step that changes files apply to it.

cdeck writes its prompt, which holds:

- the Task's text, its Notes narrowed by the step's [`notes`](#the-notes-a-step-is-given-adr-0084);
- the last summary: the previous round's, or for the first round the work Attempt's (the `summary` of its output, else what its Agent said last);
- each failed command's `run`, `dir`, exit code and the end of its output (the last 200 lines of each, about 20 KB in all, in the commands' order; a command past that is listed without output);
- the uncommitted files;
- the rules: fix only what failed, commit the fixes, never change the Verify commands' configuration (lint or format config, scripts, the commands themselves) to make them pass, don't ask questions.

Its output is cdeck's own: `outcome`, `fixed` or `cannot_fix`, a `summary` and `questions`, which is to be left empty.
The step's output stays that of the Attempt that did the work, so later Steps and Conditions read it unchanged.

After a round:

- `cannot_fix`, or a round that writes questions, fails the step as `verify_failed` at once;
- else the commands run again, and if they pass the step succeeds;
- if they fail and the round left the branch where it was, the step fails as `verify_failed` at once;
- else the next round follows, until `rounds` of them are spent.

A round that itself fails (an error, a limit, a check after the step) fails the step as any Attempt does.
The Attempt your Answer starts does the step's work again and has all `rounds` afresh.
Each Attempt records whether it is the step's work or a Verify round, with the round's number and `rounds`, and a go of verifying is kept on the Attempt before it.

#### Retry and Accept

**Retry of a `verify_failed` step** runs no Agent: cdeck runs the Verify commands again on the branch as it now stands, say after you fixed it in a Session.
If they pass, the step succeeds with the output of the Attempt that did the work.
If they fail, every round is available again and a Verify round begins, even where the branch has not moved since the last one; limits you raised at the Retry hold for the rounds.
The go is kept on the step's last Attempt, in place of its earlier result, and the checks after a step that changes files compare with the branches, tags and Agent configuration as they are when it begins.
Like an Attempt it waits for its Task's Session to end and for a place under the Agent step limit, but not for the Plan limits, as no Agent runs.
A Run cancelled meanwhile does the step's work again at its next Retry.

**Retry after any other failure reason**, `verify_unavailable` among them, is as for any Agent step: a new Attempt does the work, and it is verified with all `rounds`.

A Merge step's Verify commands, those of its `resolve:`, differ: it fails with `merge_conflict`, and its [Retry](#resolving-a-conflict-adr-0068) begins the step afresh.

**Accept** of a Verify round that failed only with `refs_changed` takes its commit as it is, as at a Merge step's `fix_checks:` round (ADR-0048): the round counts, and the commands run again.
If they pass the step succeeds; if not, the rounds that are left follow as [after any round](#verify-rounds).
Where it is the step's work Attempt that failed with `refs_changed`, Accept is your own decision and verifies nothing.

**The Run read** carries the decision: `retry`, from `workflows/retry_plan.py`: `{offered: false, refusal: {code, message}}`, or `{offered: true, step_key, from_key, note, base_limits, limit_names, brings_children}`, decided in full for each Run, also in `GET /api/tasks/{id}/runs`. `from_key` and `note` are those of a [Retry after the branch moved](#retry-after-the-branch-moved). `brings_children` is whether the Retry brings Child Runs back, so the page needs no copy of the rule.
A Retry is not offered for a Task in Done (other than a Failed Merge step whose merge is recorded) or with another unfinished Run, and a Combine step with `resolve` offers its limits to raise whether or not its Agent has begun.

### Creating Child Tasks (ADR-0036)

A Task step may create the items of an approved list as Child Tasks of the Run's Task, in cdeck.
It does nothing else: it may not also add or remove Labels or add a Note.
(An Issue step created Sub-issues on GitHub before ADR-0036 and no longer does.)

```yaml
- id: make
  type: task
  create: { from: decompose.subtasks, add: [ready-for-agent] }
```

- `from:` is `<step>.<field>`, which must be a required `array` field of the `output` of an earlier Agent step.
  `add:` are Labels put on every Child Task, literal like all Labels, from the file and never from the list; `max:` is optional and sets how many items the list may hold; without it there is no limit.
  **A Gate must lie on every path** from that Agent step to the creating step, so that a list nobody saw is never made into Tasks; a file where some path has none, such as a Gate before the Agent step, or a Gate in only one branch of a Condition, is refused.
  A list made in a [Repeat](#repeat-steps-and-passes-adr-0063) needs a Gate after the Repeat, or one in its body at or before the last Step `until` names that no path avoids: a match ends the Repeat there, so a Gate that follows in the body may never ask.
  Each item is an object with a text `title`, a text `body` (it may be empty) and optionally `blocked_by`: the index (from 0) of one earlier item, or a list of such indexes.
  Several blockers are created fine.
- Before anything is created the step fails (`list_invalid`, `list_too_long`) if the list is longer than a `max` that is set, if an item has no title or no text body, or if a `blocked_by` is not the index of an earlier item.
  A blocker named twice counts once.
- Each item becomes a Local Task in Later under the Run's Task, in the order of the list, with the title and body as listed and the Labels of `add`, which have the origin `cdeck` and the Run.
  Each is Blocked by the Tasks its `blocked_by` names.
  The rules of Child Tasks and blockers apply as to any Task, and a refusal fails the step with that rule's reason.
  Nothing is written to GitHub, and no Sync is needed.
- All of it is saved in one transaction with the step's success, so a failure leaves nothing part-way.
  A step carried out again after a restart recognises what an earlier try made by its Run, step and place in the list, and writes only what is missing; a Child Task you deleted meanwhile is made again.
  No item is made twice.
- The step's result lists the items in order, each with its place in the list (`index`) and its Task (`task_id`, `task_number`).
  In the results of Task, Delegate and Combine steps, and of the step that merges a Child Run's blockers, every `task_id` cdeck writes is stored with the Task's number beside it, `task_number`. The engine reads the id; what a `{{ }}` reference gives a prompt or a later step holds the number and no id. A result stored before it held numbers has them looked up as it is read, and a Task that is gone by then has none.

### Delegating (ADR-0024)

A Delegate step begins a **Child Run** of another Workflow on each Child Task that a creating Task step made.
The Run that has the Delegate step is their **Parent Run**.

```yaml
- id: hand
  type: delegate
  tasks: make            # the id of the creating Task step
  workflow: implement    # a Workflow file's name without its extension
  approved_by: ok        # the id of the Gate whose Answer approves it
```

- `tasks` must name a Task step with `create` that comes before the Delegate step on every path.
- `approved_by` must name a Gate that lies on every path from the Agent step that makes the list to the creating step, so that the Answer is to the list that was written.
  Any other Step, or a Gate before the list was made or after it was written, makes the file invalid.
- The child Workflow may not contain a Delegate step: there is no nesting.
  A file whose `workflow` names a file that has one, or names itself, is invalid where the file can be read.
  It is checked again when the step runs, when the file may have changed.
- **Approval.**
  Your Answer at the `approved_by` Gate is the Approval of every Child Run, as your Dispatch is for any Run (ADR-0013).
  Each Child Run records the Gate, the Answer and when it was given, and its Parent Run.
  Nothing else the Parent Run does begins a Run, and labels chain nothing.
- **At that Gate cdeck itself shows** the child Workflow and the list as it will be written (titles and bodies without HTML comments, with no `@` that notifies).
  The Gate's message is not checked and needn't say it.
- When the step runs it fails, with nothing begun, if the named Workflow can't be read, is invalid, doesn't name the Project or has a Delegate step (`child_workflow_unusable`), or if a Task it names is no longer a Child Task of this Run's Task, is in Done or already has an unfinished Run (`child_task_unavailable`).
  Retry runs it again.
- **Text.**
  A Child Run on a Child Task holds the title and body as approved at the Gate, and no Notes: any a Task has by then, or gets later, were not what you approved.
  (A Run begun by Run children holds the Notes it showed.)
  It has no Comments.
  A Child Run of a Run that began before ADR-0036, on a Sub-issue, kept a note saying so when the Issue was edited after cdeck wrote it (`issue_edit_note`); that is still shown on such a Run, and no new Run gets one.
- **Blockers.**
  An item may have any number of blockers, one index or a list.
  A Child Run on it builds on all of them: see Stacking.
- **Order.**
  Child Runs begin in the order of the list, each as any Run does: with no special case: independent ones run side by side as far as the Agent step limit (1 by default, so one after another), the ceiling and the Plan threshold allow, and are Queued meanwhile; ones with a `blocked_by` wait.
- **Priority.**
  A Child Run has its Parent Run's [Priority](tracks.md#priority), not its Child Task's Track's; a Priority [set on the Child Task](../board.md#priority) wins.
- The step succeeds once every Child Run has begun.
  Its result lists them as `runs`, each with its `index`, `task_id`, `task_number` and `run_id`.
  Without a [Join step](#joining-adr-0024) the Parent Run goes straight on, and with nothing after the step it Completes while its children are still Queued.
- **Stacking.**
  A Child Run whose item had a `blocked_by` waits in the Queue, with `queued_for` `blocker`, until the Child Runs of **all** its blockers are Completed (a Failed blocker keeps it waiting until you Retry it, whichever of them it is).
  If any of them is Cancelled, by you, by cdeck or by its Task being deleted, the waiting child is Cancelled too, with `cancelled_by` `blocker_cancelled`, and so is any child stacked on that one, down the graph; the Join then counts them as Cancelled.
  Cancelling a Parent Run cancels its unfinished Child Runs with `cancelled_by` `parent_cancelled` (the Parent keeps its own reason, such as `user`); like `blocker_cancelled` it queues no Notification and is not in Needs you.
  A child both a direct child and stacked on a sibling Cancelled in the same cascade may read either.
  A Cancelled Child Run is never retried on its own (`run_not_retryable`), and nor is a Failed one while its Parent Run is not unfinished: it is allowed again once the Parent is back At its Join.
  A Failed Child Run whose Task reaches Done, by any path, while its Parent Run is unfinished is given up: it becomes Cancelled (`cancelled_by` `given_up`, and the Run page says why), what builds on it with it, and the Join goes on with the rest.
  One whose Task is deleted is gone, and what builds on it is Cancelled.
  It takes no place under the cap and holds up no other Run.
  Before its first step that changes files, the branch of a Child Run holds the work of all its blockers, the first included: a Worktree cdeck makes for the Run starts at the first one's commit, and one that was there before gets what it lacks merged in, all or nothing, with the same refusals (`worktree_dirty`, `blockers_conflict`), unless the Delegate step's [`resolve:`](#letting-an-agent-resolve-conflicts-adr-0038) lets an Agent resolve the Conflict, in the `cdeck:blockers` step ("Merging blockers").
  The Run's `base` is the commit after that (after the last merge), so what the branch held before is not counted as the Run's work.
  Children that don't depend on each other run side by side as far as the limits allow.
- **Starting from several blockers (ADR-0037).**
  When the Child Run's Worktree is made, at its first step that changes files, the branch starts at the first blocker's commit, as it is on that blocker's branch then, as for a single blocker.
  If that branch is gone, or no longer holds the commit the blocker's Run Completed with, the step fails with `base_unavailable`: there is no fallback to the default branch.
  A Child Run without a blocker starts from the default branch.
  With several blockers, before that step's Agent starts, cdeck merges the others in, with git and no Agent, in the order of the list: the commit each Completed with, leaving out any that the branch already holds (a blocker that another holds, or the first).
  A blocker whose work is already in the default branch is merged in too, as the first blocker's branch may be older than that, and its own branch may be gone by then.
  It is the same all-or-nothing merge as the [Combine step](#combining-adr-0029), done in the Task's Worktree with the write lock held: on a conflict the Child Run Fails with `blockers_conflict`, naming the other blocker's branch, the Child Task's branch and the files that clash, and nothing is left half merged: every merge made is put back, the Worktree going back to the first blocker's commit (for one cdeck made), but only if the branch is as cdeck left it, never past a commit of yours; otherwise it is left alone and the message names the commit it began at (the same rule as [ADR-0038's](#letting-an-agent-resolve-conflicts-adr-0038) put-back).
  If putting it back fails too, the reason is `branch_not_restored`, and if the Worktree has uncommitted or untracked files cdeck merges nothing and the reason is `worktree_dirty`.
  Resolve it by opening a Session on that Task, merging the other blockers' branches, committing, and Retrying: cdeck merges nothing more, and the commit the Worktree stands at then is the Run's `base`.
  A restart between git merging and cdeck recording the base is found the same way.
  If the Delegate step has `resolve:` (the same block as a Combine step's, ADR-0049), each Child Run keeps a copy of it, fixed when the Run begins, and an Agent resolves such a Conflict instead, with no Gate: cdeck adds the step `cdeck:blockers`, labelled "Merging blockers" on the Run page, to the Run only, just before its first step that changes files, and only when there was a Conflict.
  One Attempt for each conflicting merge, admitted under the Agent step limit, the ceiling and the Plan limits like a Combine step's Agent; it can't ask, and may give back only `resolved` or `cannot_resolve` with a reason. Its time limit can't be extended, and the step is never a source for the Pull request's summary.
  On `resolved` cdeck keeps the merge commit, whose message says an Agent resolved the Conflict, and merges the next blocker; the Run's `base` is the commit after the last merge. Nothing is sent and nothing is left under Needs you. The Run page shows each Attempt with the merge it was for and the Agent's reason for each file.
  It fails all or nothing: on `cannot_resolve`, a give-up or a Worktree left unclean the step and the Child Run Fail with `blockers_conflict`, with the Agent's reason in the message, and every merge, those resolved included, is put back, the Worktree going back to the first blocker's commit (for one cdeck made), but only if the branch is as cdeck or its running Attempt left it, never past a commit of yours; otherwise it is left alone and the message names the commit it began at. A Conflict in `.claude/`, `.codex/`, `.agents/` or `.mcp.json` starts no Agent and fails with `blockers_conflict`: only you can resolve those, in a Session.
  **Retry** of the Child Run merges the blockers again from the start, and the step it ended at stays as it ended, with its Attempts. It starts an Agent only if a merge still conflicts, and then in a new step, `cdeck:blockers:2` (the number counts up with each try), so that every try keeps its history; the Child Run's `resolve:` is the copy it began with. After a merge you made by hand in a Session and committed, Retry starts no Agent and adds no step, and the commit the Worktree stands at is the Run's `base`.
  **Accept** is offered on a `cdeck:blockers` step whose Attempt failed only with `refs_changed`, as for a [Combine step](#letting-an-agent-resolve-conflicts-adr-0038): it puts back what the Agent resolved, finishes the merges that are left, and the Run goes on, with no Gate. It is available exactly when Retry is for that Child Run, so it is refused with `run_not_retryable` while its Parent Run is not unfinished.
  **What you change while the step waits** follows the Combine step's rules: a commit of yours on the branch is merged onto and nothing is put back past it; uncommitted or untracked files fail the step with `worktree_dirty`, and any other move of the branch (a reset, another branch checked out) with `branch_moved`, which leaves the branch to you.
  A success sends no Notification, and any failure notifies as `blockers_conflict` does.
- **The base.**
  The Run's `base` is where its own work begins: for one blocker the commit its branch started at; for several, the commit after the others were merged in, so that merging the blockers is never counted as the Child Run's work.
  It is what "nothing committed" measures from, also after a Retry that followed a merge by hand.
  Work you commit in that Session before the Retry counts as the blockers' merge, not the Agent's.
- **Commits.**
  cdeck never commits: the child Workflow's Agent step does.
  A Child Run that would Complete with no commit ahead of its base (the default branch, or `base`, which for a Child Run on several blockers is the commit after they were merged in) is Failed instead, with `nothing_committed` on its last Agent step, and a Retry runs that step again.
- **Cancel.**
  Cancelling a Parent Run cancels its unfinished Child Runs, with the same reason.
  Cancelling a Child Run leaves its Parent Run going.
  Deleting the Parent Run's Task cancels the children and leaves them with no Parent Run.

A Parent Run that [Run children](run-children.md) begins has a Delegate step of its own kind.
It names no creating Task step and no Gate (`tasks` and `approved_by` are left out): it holds the children, their text, order and blockers itself, as approved in the dialog, and your confirmation there is the Approval of every Child Run.
cdeck supplies that definition in code.
It is no file, so nothing Dispatches it by name and no file can shadow it.

### Joining (ADR-0024)

A Join step makes a Parent Run wait for the Child Runs of a Delegate step, so that a Step after it, such as a review, can run over the whole stack.

```yaml
- id: wait
  type: join
  delegate: hand         # the id of the Delegate step
```

- `delegate` must name a Delegate step that comes before the Join on every path.
- While it waits the Run is **At a Join**.
  That is an unfinished state, so the Task still has no other Run.
  It runs nothing, so it takes no place under the Agent step limit and holds up no Run, its children included.
- The Join completes when every Child Run is Completed or Cancelled.
  A **Failed** Child Run holds it until that Run is Retried (it can't be skipped), and an **Asking** one keeps it waiting like any Run that has not ended.
- The step's result has `outcome` and `summaries`.
  `outcome` is `completed` when every Child Run Completed, and `some_cancelled` when any was Cancelled, by you or by cdeck (for instance because its Task reached Done, or was deleted).
  `summaries` lists the `summary` that the last Agent step or Model step of each Child Run gave, passing over one that [writes the Pull request's description](#writing-the-pull-requests-description-adr-0067), in the order of the list, leaving out a Child Run that has none.
  A template writes the list one item to a line.
- A Condition may read `<join>.outcome`; its cases are `completed` and `some_cancelled`.
- **Cancel.**
  Cancelling a Run At a Join cancels its unfinished Child Runs, as for any Parent Run.
- **Which children a Retry of the Parent brings back.**
  `GET /api/runs/{id}/parent-retry` reads it for a Parent Run cancelled At a Join, and the Retry, under the lock, works it out again from the same module (`workflows/retry_plan.py`) and compares.
  It is offered only if at least one Child Run is `parent_cancelled`; a Parent with none, such as one cancelled before this existed, is not offered it.
  Candidates are the Parent's Child Runs that are Cancelled with `parent_cancelled` or `blocker_cancelled`; those Cancelled by `user`, `given_up`, `task_done`, `task_deleted` or `blocker_dropped` are never listed.
  A child that was Cancelled while Queued, with no Step, can come back, and goes back to Queued.
  A candidate **stays Cancelled** if its own Retry would be refused for another reason, with these reason codes:
  `task_done` (its Task is in Done), `task_occupied` (its Task has another unfinished Run), `task_deleted`, `later_run` (its Task has a later Run), `track_change_gate` (it is at the Track-change Gate), `suggestion_gate` (it is at the Gate of a Close or a blocker suggestion), `merge_made` (it is at a Merge step whose merge was made), `combine_not_put_back` (it is at a Combine step whose branch is yet to be put back) and `issue_moved` (`task_changed`: its Task is no longer linked to its Issue).
  Then, down the stacks, a candidate comes back only if every blocker of it that is Cancelled comes back in the same Retry; otherwise it stays Cancelled with `builds_on_cancelled`, naming that child (`blocker_task_id`), or `builds_on_deleted` where the child it built on is gone with its Task.
  Each excluded child has its Task id, title, reason `code` and the `message` the form shows; each returning child has its Task id, title and current text, which the Parent's one Retry approves.
- **Retry of a Parent Run cancelled At a Join (ADR-0047).**
  `POST /api/runs/{id}/retry` takes an optional `children`: the approved text of each returning child, in the shape of `approved`, by the id of its Task.
  A Parent Run At a Join with no `parent_cancelled` child is refused with `run_not_retryable`, as is one with Child Runs that is Cancelled at any other Step; a Cancelled Child Run on its own stays refused.
  The Parent's own refusals still apply: the Track-change Gate, a later Run of its Task and a moved Issue.
  A Linked child's Issue is read before the lock, as for the Parent's. Under the lock the set that returns is worked out again, and the Retry is refused with `issue_changed` if the keys of `children` are not exactly that set, or if the current text of any returning child is not what was approved; nothing is restored then.
  Everything is then applied in one transaction, which a look at the Join never sees part of: the Parent goes back to running At its Join Step, which waits again (`limits` apply only to the Parent's Step, which has none a Join could use), and each returning child holds its approved text and carries on from the Step where it ended, as a Retry of that Run on its own would: a new Attempt with its last Attempt's limits (the file's after an Answer), a Gate that waits again, and a Merge step that takes the branch head.
  A child that ended with no Step goes back to Queued, and waits for what it builds on through the Queue; a Retry of any other Run with no Step stays refused.
  The children keep their Run rows, so their places in the Queue by age don't change, and `cancelled_by` and `finished_at` are cleared.
  If any child can't be restored because its Task already has an unfinished Run, the whole Retry is rolled back and refused as "already has a Run".
  Children that stay Cancelled are left as they are: the Join counts them as Cancelled (`some_cancelled`) at its next look and Combine lists them in `left_out`.
  A Failed child is waited for by the Join again once its Parent is back At the Join, and its own Retry is allowed again then.

### Combining (ADR-0029)

A Combine step gathers the work of a Breakdown onto the Parent Task's own branch, so that the Parent Task holds all of it in one place.

```yaml
- id: combine
  type: combine
  join: wait             # the id of the Join step
```

- `join` must name a Join step that comes before the Combine step on every path.
  A file where it doesn't is invalid, with the reason stated, so that combining never runs while a Child Run may still be committing.
- cdeck does the work itself, in the Parent Task's Worktree.
  The step is not an Agent step: it runs no Agent and takes no place under the Agent step limit, unless it says that [an Agent may resolve its Conflicts](#letting-an-agent-resolve-conflicts-adr-0038) and meets one.
  It pushes nothing and writes nothing to GitHub; you open the Pull request yourself.
- If the Parent Task has no Worktree the step makes one by the usual rule, from the freshly fetched default branch.
  It waits, as an Agent step that changes files does, for a cancelled step of the Task to stop, for the Task's Session to end and for a Worktree to be made (`queued_for` `stopping`, `session` or `worktree`).
  With Parallel Sessions off it fails with `parallel_sessions_off`.
- It merges, in list order, the commit each Completed Child Run ended with (not the tip its branch has since moved on to), leaving out any that the commit another Completed child ended with already holds (compared commit to commit, so a branch that has since moved on changes nothing), so only the ends of the stack are merged.
  A merge is an ordinary one: it fast-forwards where it can, so a chain of stacked children fast-forwards to the last, and otherwise makes a merge commit.
  Nothing is rebased, cherry-picked or squashed, no child's branch is touched, and commits already on the Parent Task's branch stay.
  If a child's branch no longer holds the commit its Run Completed with, the step fails with `base_unavailable` and merges nothing.
- The merge is all or nothing.
  Where no Agent may resolve Conflicts, if a branch does not merge cleanly the step fails with `combine_conflict`, naming the child's branch, the Parent Task's branch and the files that clash, and the Parent Task's branch, index and Worktree are left as they were.
  If putting them back fails too, the step fails with `branch_not_restored`, naming the commit the branch began at, and the branch should be checked by hand.
  If the Parent Task's Worktree has uncommitted or untracked files the step fails with `worktree_dirty` before merging anything: cdeck never commits, stashes or discards for you.
  Resolve either by hand in a Session on the Parent Task and Retry: once its branch holds every tip the step succeeds having merged nothing.
  A Cancel during the merge waits for it to finish or roll back, so the branch is never left half merged.
- If the branch already holds every commit, the step succeeds having merged nothing.
- The step's result has `combined`, `left_out`, `branch`, `tip` and `resolved`.
  `combined` lists each Completed Child Run, in list order, as `{index, task_id, task_number, run_id, issue_number, title, commit}`, `commit` being the one its Run ended with; `left_out` lists each Cancelled Child Run in the same shape, and a Child Run whose Run is gone with only its `index`.
  Only Completed children are combined: a Cancelled child is left out, and a Failed one can't be, because it holds the Join.
  A Workflow that would rather not go on when a child was Cancelled puts a Condition on the Join's `outcome` before the step.
  `branch` is the Parent Task's branch and `tip` its commit after combining.
  `resolved` lists the Conflicts [an Agent resolved](#letting-an-agent-resolve-conflicts-adr-0038), and is always there, empty where there were none.
  Later Steps can use `{{ <id>.combined }}`, `{{ <id>.left_out }}`, `{{ <id>.branch }}`, `{{ <id>.tip }}` and `{{ <id>.resolved }}`; a list renders one item to a line, as the Join's `summaries` do.
- The Run page shows the step with its branch, the Child Tasks it combined and those it left out.
  The Card names the step only while it runs.

#### Letting an Agent resolve Conflicts (ADR-0038)

A Combine step may say beforehand that an Agent may resolve the Conflicts its merges meet.
A Gate then always follows, and nothing in the file can leave it out.

```yaml
- id: combine
  type: combine
  join: wait
  resolve:               # or `resolve: {}`, with no settings
    grants: [node]
    limits: { minutes: 20, usd: 3 }
    agent: claude-code
    model: opus
```

- All four settings are optional and follow the rules they have on an Agent step: each Grant is one the file defines, the limits are ones that Agent takes, and Codex refuses a Grant with `unix_sockets` or `command_minutes`.
  An error names the setting it is about.
- `agent` falls back to the file's `agent:`, then to Claude Code.
  With no `grants` the Agent has none.
  Limits are for each Attempt, by default those of an Agent step: 30 minutes and 5 USD for Claude Code, 30 minutes and 2,000,000 tokens for Codex.
- The model is the one chosen at Dispatch for that Agent, else the block's `model`, else the Agent's Default model.
  The Dispatch sheet therefore counts the block's Agent among those the Workflow uses.
- Nothing else is allowed in it, above all no `prompt` and nothing about the Gate.
- Opting in with no settings is written `resolve: {}`.
  A bare `resolve:` makes the file invalid, so that it never silently counts as on or off.
- A save that adds a Grant to it [asks for confirmation](using.md#confirming-a-save-that-widens), as for an Agent step.
- The Workflow's number of Gates does not count the one that may follow, as it may never come.
- A Delegate step may carry the same block: the keys are shared, but there no Gate follows and the Agent can't ask (see below).
- Run children has [a checkbox](run-children.md#letting-an-agent-resolve-conflicts) for the same.

A Delegate step may carry the same `resolve:` block, with the same keys, defaults and errors, to let an Agent resolve the Conflicts met when a Child Run merges its blockers, without asking: no Gate follows.
Its Grants are the ones the file that holds the Delegate step defines, and a save that adds one asks for confirmation as above.
Each Child Run keeps a copy of the block as the Parent Run held it when the Child Run began, with those Grants as they were then.
The copy stays as it is: a Retry does not read it again, and later edits to either file do not change it.
A Delegate step with no `resolve:` gives its Child Runs none.
The copy is used by the `cdeck:blockers` step of [Stacking](#delegating-adr-0024), where an Agent resolves a Conflict met when the Child Run merges its blockers.
The differences from a Combine step's: no Gate follows and the Agent can't ask, so a Conflict it can't resolve fails the Child Run with `blockers_conflict` and every merge is put back.

What happens in a Run:

- **Merging.**
  Nothing differs until a merge conflicts: the same waits, checks and order, and a merge that is clean runs no Agent.
  The merges are made one by one, and cdeck keeps the commit the branch began at and the one it last left it at.
- **Waiting.**
  A Conflict makes the step wait its turn as an Agent step that changes files does: for the Agent step limit, the ceiling, the Queued Runs ahead of it and the Plan limits.
  While it waits the Worktree is clean, though the branch holds the merges made so far.
  The merge is made again, and left open, only as the Attempt is about to start.
  If you commit on the branch while the step waits, cdeck merges onto what you left, and puts nothing back past your commit for the rest of the step, even if it merged more on top. If you leave uncommitted or untracked files, or move the branch any other way (reset it, check out another one), cdeck fails the step and leaves the branch to you: with `worktree_dirty` for files, else with `branch_moved`.
- **The Attempt** is one of an [Agent step that changes files](#agent-steps), with the block's settings: the same sandbox, record, cost, Steering, Activity line, Resume and checks afterwards, and it counts under the Agent step limit while it runs.
  Each merge that conflicts has an Attempt of its own, with its own limits, and the Run page says which merge it is for.
  Every later Attempt of the step is told of the earlier Steering messages and of the questions and Answers, each marked with the merge it was about.
  Its time limit can't be extended (ADR-0044), and the Pull request's summary is never taken from it.
- **What the Agent is told** is cdeck's to write: the two branches and the files in Conflict; the text of the Parent Task; the text and summary of the Child Tasks whose work the branch holds already, and of those being merged, all as their Runs hold them and not as edited since; and the rules.
  It only edits files, others than those in Conflict too where the combined code needs it.
  It doesn't commit, merge or move branches, and it leaves no stray files.
- **What it gives back** is `resolved`, `asking` or `cannot_resolve`, with a reason for each file in Conflict, or why it can't, or its questions.
  cdeck takes it only if every such file has a reason, none still holds the markers the merge wrote, the Task's own branch hasn't moved and the checks after the step pass.
  cdeck then makes the merge commit, with the branch as it was and the child's commit as its parents and a message that says an Agent resolved the Conflict.
  The next merge follows.
- **Asking.**
  The Agent asks only where the two sides contradict each other, never because edits merely touch the same lines, and gives a recommended answer to each question.
  The Attempt first goes through the checks after the step, which win, and the Task's own branch must not have moved.
  Then the Run is **Asking** with the questions ([Asking](#asking-adr-0021)), with its Notification and entry under Needs you.
  cdeck puts the branch and the Worktree back to just before the merge that asked: nothing is half merged, so a Session can be opened, and the Resolutions made earlier in the step stay.
  Your Answer starts a new Attempt on the same Conflict, with the block's limits, which waits its turn like any other.
  Where the branch has moved meanwhile the merge is made again on what it holds, and if it no longer conflicts, as where you resolved it in a Session, no Agent runs.
  The Attempt is told the earlier questions and Answers; there can be several rounds on one Conflict, and questions on different merges.
  **Carry on without answering** fails the step with `combine_conflict` and puts the branch back to before the step, where it lets an Agent step succeed; the page says so at the button.
- **The Gate.**
  Once all is merged and an Agent resolved something, the Run is At a Gate that cdeck adds (`cdeck:combine:<id>`, with a number after it where a Retry brings another), recorded in the Run only, as the Gate for a Track change is.
  There is one however many Conflicts there were, and none if there was none.
  Until `go` the Combine step has not Succeeded and has no result.
  Its answers are `go` and `no`, and it brings a Notification and shows under Needs you as any Gate does.
  See [Gates and Answers](using.md#gates-and-answers).
- **`resolved`** has an entry for each Conflict: `{index, task_id, task_number, run_id, issue_number, title, child_branch, branch, files, other_files, merge_commit}`.
  `files` are those that were in Conflict and `other_files` the others the Agent changed.
  After `go`, `tip` is the branch as it stands then, with any commit you added.
  `{{ <id>.resolved }}` renders a line for each, as `T-<number> <title>: a.txt, b.txt; also changed c.txt` (`#<number>` for a Sub-issue), and nothing where there was no Conflict.
- **Failure.**
  `combine_conflict` where the Agent can't resolve it, leaves markers or doesn't explain a file, and where you answer `no`.
  `branch_moved` where the Agent moved the Task's own branch, naming the commit it had moved it to.
  Anything else has its own reason, as for an Agent step: `time_limit`, `stopped_by_plan_limit`, `nested_configuration_changed`, `refs_changed` and so on.
  A Retry merges again from the start, with the limits of the file.
  Accept is not offered.
- **Putting the branch back.**
  After any failure, a `no`, or your Cancel At the Gate or while the step waits, the branch and files are as before the step: every merge of the step is dropped, earlier Resolutions included.
  cdeck does that only if the branch and files are exactly as it left them, or as the Attempt that just ended made them, in which case it checks the branch out again if the Agent had left it.
  Otherwise it leaves them alone, and the step says so and names the commit the branch began at.
  An Agent that asked has left the branch as just before its merge, and cdeck keeps it so, with no half merge, while the Run is Asking, also through a restart of cdeck and a Cancel.
  If git fails to put them back the reason is `branch_not_restored`.
  A Task moved to Done At the Gate keeps its branch as it is.
- **Cancel, however it comes.**
  A Cancel while the step waits puts the branch back at once.
  While the Agent runs, the put-back comes once it has stopped: until then, and after a restart of cdeck, the step counts as stopping, so no Session may open on the Task and the Worktree of a Done Task is not removed.
  The same holds for every way a Run is Cancelled (a Task moved to Done, a Parent Run Cancelled, a blocker Cancelled or dropped), not only your button.
  A Retry of a Run Cancelled so is refused until the branch is back.
- **A restart of cdeck.**
  Before it asks git for a merge, cdeck saves which commit it is merging.
  If it stopped in between, it ends a merge left open and takes a merge it made and did not record as its own, and a commit of yours on top of that stays yours.
  A put-back it stopped in is found done and not done twice, and a failure it was putting back for is found again from what the step left.
- **Your own commits.**
  Once you have committed on the branch during the step (a Session can be open while the step waits, is Asking or is At the Gate), cdeck puts nothing back past that commit, however it ends (a failure, carrying on, `no` or Cancel), and says so, naming the commit the branch began at.
  An Answer after your commit makes the merge again on the branch as it is, and from then on your last commit is where the branch is put back to.
  A Resolution made earlier in the step can stay below it with no Gate having shown it, so a Retry brings it to a Gate.
  A Resolution still on the branch that no Gate has shown always gets a Gate, also where a Retry finds every child merged already.
  After `no` with your commits on the branch the Resolution stays, a Retry takes it without another Gate, as you have seen it, and the step's message says so.
  `resolved` lists the Resolutions the branch holds.
  A Session that is open alone does not stop `no` or Cancel from putting the branch back: only a changed branch or changed files do.
  If the Worktree was removed while the Run was At the Gate, `no` and Cancel leave the branch as it is and say so.
- **Files no Agent may write.**
  A Conflict that includes `.claude/`, `.codex/`, `.agents/` or `.mcp.json`, at the top or deeper, starts no Agent and waits for no place.
  The step fails with `combine_conflict`, naming those files and saying that only you can resolve them, in a Session, and the branch goes back to before the step.
  Changes to such files that merge cleanly go through.
- **Other Tasks' steps.**
  The branch check after another Task's file-changing step leaves out the moves of this branch that cdeck made itself, a put-back included, whether the Combine step has ended or is still going on; any other move is judged as usual (see [the checks after a step](#agent-steps)).

- **Retry.**
  It carries out the whole step again, from the branch as it is.
  After a `no` with a note, each Attempt of the Retry has the note in its prompt, which says it is about all the step's Conflicts, so a part of it may be about another merge.
  Without a note, or if the last Answer was not a `no`, the prompt is as the first time.
  The Retry may raise the limits, as for an Agent step, and a limit the step's Agent doesn't take is refused (`limit_not_taken`).
  They hold for every Attempt of that Retry, the merges after an Accept included.
  If you merged every child by hand in a Session, the step succeeds with no Attempt and no Gate, and one the branch holds that no Gate has shown still gets its Gate.
  A Retry that needs a Gate records a new one (`cdeck:combine:<id>:2`), and the earlier one stays.
  A Run from Run children keeps its opt-in, and a Retry of a Parent Run or a Child Run changes nothing in the step.
- **Accept.**
  An Attempt that failed with `refs_changed` alone, where the Agent's result would have been taken, saves what is needed to make its merge commit again, and those of the step's earlier Resolutions, in its record before the branch is put back.
  It does not depend on commits git may delete.
  Accept (ADR-0013) then puts them back onto the branch, makes the merge commits with the same parents and messages, and goes on to the merges that are left and the Gate, which it never skips.
  It is refused (`changed_since`) if the branch has moved since or the Worktree isn't clean, and nothing is changed; a Worktree that is gone is made anew.
  The usual rules stay: you approve the text again, and each changed branch or tag is listed.
  Where the Attempt asked instead (and failed with `refs_changed` alone), Accept rebuilds the step's earlier Resolutions, leaves the Run Asking with the branch just before the merge that asked, and your Answer goes on as ever.
  It is not offered for `combine_conflict`, `branch_moved`, the limits or `refs_changed` together with another problem, nor where git could not save the work.
  A stopped Accept that left the Resolution on the branch has its Gate; one that could not begin (the Worktree can't be made, Parallel Sessions are off, or you changed files meanwhile) fails the step as `refs_changed` again, so Accept is offered again.

### Merging (ADR-0042)

A Merge step lets a Run merge its Task's branch by itself, at the place where the Workflow's checks passed.
Three things say so: the Workflow, with the step; the Project, with the switch **Let Runs merge without you**; and the Task's [Track](tracks.md#may-merge-without-you), with **May merge without you** (both off by default, and set only by you: an Agent is refused with `agent_forbidden`).
A Workflow file that is copied or shared can therefore hold a Merge step without merging anything.
The Approval that let the Run begin covers the merge; a Gate before the step asks you first.
The Dispatch sheet says, in a line, when the Run may merge without you (`merges_without_you` of its API answer): the Workflow has a Merge step, the Project has a GitHub repo and the switch on, and the [Tracks allow it](tracks.md#may-merge-without-you).

```yaml
- id: merge
  type: merge
```

- **Where it may be.**
  Only a Condition or a Notify step may come after a Merge step, on any path, which also makes it the only Merge step on a path.
  An Agent step that changes files, or a Combine step, must come before it on every path, so that there is something to merge: one before a Condition counts, and so does a Condition whose every branch (`otherwise` included) has one; if a path lacks it, the file is invalid.
  A file where it isn't is invalid, with the reason, and the error is put at the offending step (the Merge step's `type`, or the later step's).
- **`reviewed` and `tested`** are optional and name the steps whose word says that the work is good ([Ready to merge](#ready-to-merge-adr-0073)).
- **Skipped.**
  The step is Skipped, the Run goes on, and the Task waits To review with its Merge button, when: the Project's switch is off, the [Tracks don't allow it](tracks.md#may-merge-without-you), the Project has no GitHub repo, the Run is a Child Run (its work reaches the default branch through its Parent Run), or a Combine step before it in the same Run left a Child Task out (its `left_out` is not empty).
  The Run page shows a Skipped Merge step with its reason (`skip_reason`).
  The Run, the switch and the Tracks are read as the step begins and asked again right before cdeck merges, however the step waits (the push and the checks take time): a Cancel, the switch turned off, or a Track that no longer allows it, while a Run is under way stops the merge, and nothing is merged after that.
  If the Pull request was opened or marked ready by then, it stays so.
  Where it is Skipped, cdeck still makes its checks and [judges the Run](#ready-to-merge-adr-0073).
- **It holds back rather than guesses.**
  The step assesses the branch with the same module as the Merge button ([Merging a Task](../worktrees.md#merging-a-task)), and Fails, leaving the branch and the Pull request as they are, listing the Run under Needs you and sending a Notification, with these failure codes: `merge_conflict` (the branch conflicts with the default branch, and no [`resolve:`](#resolving-a-conflict-adr-0068) resolved it), `merge_github_changes` (it changes files under `.github/`, which can run on GitHub with the repository's secrets), `merge_worktree_dirty` (uncommitted or untracked work in the Worktree), `merge_branch_moved` (the branch is not where the Run's last step that changes files, or its Combine step, left it), `merge_check_failed` (a check on the exact commit that is merged failed; the message names each failing check, its failing step where GitHub Actions reports one, and the URL of its page), `merge_wrong_base` (the open Pull request does not merge into the default branch) and `merge_unavailable` (any reason the Merge button is disabled for, an unfinished Run of the Task other than this one excepted).
  No setting turns these off.
  You can still press Merge yourself, except on a conflict.
  With `resolve:`, a Conflict begins a round of [resolving it](#resolving-a-conflict-adr-0068) instead.
- **What git or GitHub can't tell also Fails the step.**
  A button only warns (a press that [waits for checks](../worktrees.md#waiting-for-checks-at-your-press) gives up on them as a step does); a step does not go on: `merge_unchecked` (git could not tell whether the branch conflicts, or what it changes under `.github/`), `merge_worktree_dirty` (the Worktree's state can't be checked), `merge_checks_unread` (GitHub could not be asked for the checks for the whole wait of 60 minutes), `merge_branch_unknown` (the Run recorded no head to compare with) and `merge_github_unavailable`.
  A push git refuses is `merge_push_failed`, and a merge GitHub refuses, in GitHub's words, `merge_refused`.
  So is a request GitHub took but did not make, as with a merge queue or auto-merge (`gh pr merge` exits 0 without merging): where GitHub answers that the Pull request is not merged but still open, the step Fails with words saying so, nothing is recorded, and once GitHub merges it a Sync finishes the Task.
  Only a GitHub that could not be asked leaves the merge taken as made, to be read back by a Sync.
- **The branch moved.**
  Each Agent step that changes files notes where the Task's branch stood when its work was applied (`end_commit`: before you answer, if the step asks, so commits a Session made while the Run was Asking count as the branch having moved; carrying on doesn't overwrite it, and Accept sets it at Accept), a Combine step has its `tip`, and a read-only step never moves it.
  The Merge step compares the branch with the newest of these, so commits a Session added since fail it.
  A Retry of the step takes the branch as it then stands as the accepted one, as it is your word after you dealt with the cause; everything else is checked afresh.
- **How it merges.**
  It pushes the branch without forcing, opens the Pull request ready for review with the title and [description](#writing-the-pull-requests-description-adr-0067) the Merge dialog fills in (or marks the draft ready), [waits for the checks](#waiting-for-checks) of the exact commit it pushed, and merges by the Project's Merge method telling GitHub which head commit it expects.
  If the head differs, GitHub refuses and the step Fails.
  cdeck deletes no branch and never uses administrator rights.
  GitHub and git are asked with no transaction open and no write lock held.
- **<a id="waiting-for-checks"></a>Waiting for checks.**
  With the Project's **Wait for checks** on (the default, under the Merging heading of Edit project; refused for an Agent with `agent_forbidden`, and unavailable, with the reason, for a Project with no GitHub repo), the step waits for the checks of the commit it pushed, between preparing it (the push, the Pull request made ready) and merging it.
  The Run stays Running; the Run page says "waiting for checks" and since when.
  The wait is stored with its start (the moment the commit was prepared), so it survives a restart of cdeck with the same start.
  The Run observer looks again on its usual round, but GitHub is asked at most once in 15 seconds for each waiting step, and nothing is asked while it waits between those looks, so other Runs are not slowed.
  A waiting step takes no place under any step limit.
  At a look, in this order: the Run is still unfinished and the Project's switch and the Tracks still allow it (else Stopped, or Skipped with nothing merged); the Task's branch is not already merged (you may merge by hand meanwhile: the step then succeeds without merging); the checks are read.
  A failed check Fails the step (`merge_check_failed`).
  Its message names each failing check, the step that failed where GitHub Actions reports one, and the URL of the check's page, one line per check.
  Checks that passed count at a look made 60 seconds or more after the wait began, as a quick check passes before a slower one has appeared, and while a suite with a check in it is unfinished they are still running, as a job that waits for another is listed only once that one ended.
  The step then assesses the branch afresh, as it did when it began, once more just before merging (the head locally and on GitHub, a conflict, uncommitted work, the base, changes under `.github/`) and Fails on what it finds, with the codes above; it does not push or open anything again.
  If no check has appeared at a look made 60 seconds or more after the wait began, there are none (a Project with no CI works) and it goes on.
  A check seen and gone again is not none.
  Checks still running 60 minutes after the wait began Fail the step with `merge_checks_timeout`; the Run is listed under Needs you and can be Retried.
  The checks are read before the 60 minutes are applied, so checks that passed while cdeck was down are merged.
  GitHub that can't be asked is asked again at the next look, until the 60 minutes are over: the step then Fails with `merge_checks_unread`, which says so.
  Cancel stops the wait and merges nothing (a merge GitHub made in the very moment of a Cancel is recorded, as above).
  The Wait for checks setting is read when the step begins and kept for that attempt (a Retry reads it again); with it off, the step does not read the checks at all, and GitHub's refusal of a merge (a required check, say) Fails it with GitHub's reason, `merge_refused`.
  Turning **Let Runs merge without you** off while it waits Skips the step, and so does a change to the rules or an Assessment after which the [Tracks no longer allow it](tracks.md#may-merge-without-you).
  A Sync leaves a Task alone while its Run's Merge step is waiting.
  A Retry begins a fresh wait.
- **`resolve:` (ADR-0068)** is an optional block that opts the step in to resolving its Conflict with the default branch.
  It takes `rounds` (an integer from 1 to 3, default 2), `verify`, `grants`, `limits`, `agent` and `model`, and `resolve: {}` takes every default.
  `verify` has the shape and rules it has [on an Agent step](#verify-commands), with its `model` checked against the block's Agent; its `rounds` count apart from the block's.
  It takes no `prompt`, as cdeck builds it; a bare `resolve:`, a `prompt`, any other key or `rounds` outside 1 to 3 makes the file invalid.
  A step may have both `resolve:` and `fix_checks:`, each with its own Agent, model, Grants and limits, and a save that makes either name a Grant it did not asks for confirmation.
  What the step does with it is [below](#resolving-a-conflict-adr-0068).
- **`fix_checks:` (ADR-0048)** is an optional block that opts the step in to fixing failed checks.
  It is shaped like a Combine step's `resolve:`: `rounds` (an integer from 1 to 3, default 2), `grants`, `limits`, `agent` and `model`, and `fix_checks: {}` takes every default.
  It takes no `prompt`, as cdeck builds it; a `prompt`, any other key or `rounds` outside 1 to 3 makes the file invalid.
  With it, a failed check does not end the wait while another check on that commit is still running, so that every failure is known together.
  Once none is running, within the 60 minutes, a round begins.
  If checks are still running after a failure when the 60 minutes run out, the step Fails with `merge_check_failed` and no round begins: the failure is known and the wait is spent.
  Only `merge_check_failed` begins one: a timeout, a conflict with the default branch and changes under `.github/` Fail the step as without the block.
  A round is an Attempt of the Merge step, in the Task's own Worktree on the Task's branch, with the `agent`, `model`, `grants` and `limits` of the block, as for a Combine step's `resolve:`.
  It waits for a place under the parallel cap and the Plan limits like any Agent Attempt; the wait for checks takes none.
  cdeck's prompt lists every failing check with its name, failing step and link, and, for each failing GitHub Actions job, the last 200 lines of its failing step's log (the Agent has no GitHub credentials, so cdeck reads it; about 20 KB in all, filled in the order the checks are reported, and a check past the cap is still listed, without an excerpt; a check from elsewhere gets name and link only, and a log that can't be read is left out, never ending the Run), tells the Agent to run the repository's own checks locally, fix and commit, or say it can't, and forbids questions.
  If the Attempt left a new commit, the step pushes it, opens no second Pull request, and waits for the checks of that exact commit with a fresh 60 minutes and its own one-minute "no checks" rule; only that commit is merged, assessed afresh as before.
  If it left none, the step Fails at once with `merge_check_failed`, with no further round: cdeck never re-runs CI by itself.
  A round that changes files under `.github/` Fails the step with `merge_github_changes`, and one that leaves the Worktree with work not committed with `merge_worktree_dirty`; nothing is pushed.
  An Agent that says it can't fix the checks, or writes questions though it may not, Fails the step with `merge_check_failed`, whose message carries its reason, questions and summary; no Gate opens.
  A round counts only when it pushes a new commit, and `rounds` bounds the step: checks that still fail after the last round Fail it with `merge_check_failed`.
  No Gate follows a fix: nothing waits for you.
  A Retry starts the step afresh: every round is available again and `fixes` is empty, fix commits already pushed stay on the branch, and the step waits for the checks of the branch's current head.
  A round whose Attempt failed only because other branches or tags changed (`refs_changed`, ADR-0035) with a new commit left can be Accepted, through the same Accept as a Combine step's: the round counts and has its `fixes` entry, the step takes the commit as it is, pushes it and waits for its checks as after any fix. Accept is not offered for a round that failed for another reason.
- **Its result** (`output`): `pull_request` (the URL), `head` (the commit merged), `merge_commit` (null where GitHub could not be read back), `method`, `fixes` (a list, empty where no round of fixing failed checks pushed a commit) and `resolved` (a list, empty where there was no Conflict).
  Each entry of `resolved` is one Resolution: `files` (those that were in Conflict), `other_files` (the others the Agent changed), `merge_commit` and `tested`: `verify` where the Verify commands passed on it, `checks` where a GitHub check succeeded on the commit that holds it, else null.
  A Retry begins the list anew, though the branch may still hold earlier Resolutions.
  `{{ <merge>.resolved }}` renders a line for each, as `a.txt, b.txt; also changed c.txt`, and nothing where there was no Conflict.
  Each round adds an entry: `checks` (each with `name`, failing `step` and `url`), the `commit` it pushed and the Agent's `summary`; log excerpts are in the prompt only, never stored.
  The Run page links the Pull request and names the merge commit.
  Only a Condition or a Notify step may follow and read them.
- **Retry first asks whether the branch was already merged**, and succeeds without merging again if so: after you merged by hand on GitHub, and after a merge GitHub made but whose answer was lost (or cdeck went down before it recorded it).
  An answer that the head was merged comes before everything else found of the branch.
  A Retry of a Failed Merge step also succeeds where the Task was since merged from cdeck or finished by a Sync, so that the Run can finish: if the Task is in Done and records a merge into the default branch, the step succeeds from that record, without asking git or GitHub, the Run goes on to what follows, and the Task is finished no further.
  Every other Retry is refused for a Task in Done.
- **The Task is finished when the Run ends, however it ends.**
  Moving a Task to Done cancels its unfinished Run, so the step only records the merge and notes that the finish is owed.
  As soon as the Run has ended (Completed, Failed after the merge, or Cancelled) cdeck finishes the Task as a Sync finds a merged Pull request: the combined Child Tasks too, the Worktree removed and the Queue looked at, so a Run waiting on it begins with no Sync.
  The sweep that does it also runs on each look at the Runs, so a restart loses nothing.
  A Sync that sees the merge while the Run is still going holds off, on both its paths (a merged Pull request and the Issue the merge closed), and records nothing, so that a later Sync still can; where it is a Parent Task's merge that would also finish a combined Child Task whose own unfinished Run has a Merge step that holds, the Sync leaves the Parent Task's whole merge alone this time and records nothing, so that a later Sync does it all; a Failed Merge step ended its Run, so a Sync acts as usual.
  A Cancel that arrives just as GitHub merges can't undo the merge: the Run stays Cancelled, the merge is recorded on the step, and the Task is finished.
  If the merged Pull request can't be read back, the next Sync finishes the Task.
- **Limits.**
  The step takes no place under any step limit, nor does its wait for checks.
  Only the Attempts of `fix_checks:` and `resolve:` do, like any Agent Attempt.
- In a Run's Workflow file, only a Run's Merge step and your Merge button merge anything, and always through a Pull request, into the default branch.

#### Ready to merge (ADR-0073)

A Run is **ready to merge** when it reaches its Merge step and cdeck's own checks pass there, also where the step then merges nothing.

```yaml
- id: merge
  type: merge
  reviewed: [review.verdict, page-check.verdict]
  tested: suite.outcome
```

- **The keys.**
  `reviewed` takes one value or a list, `tested` one value, each as `<step>.<field>`.
  A bare name means the word `clean` for `reviewed` and `passed` for `tested`; a file with other words writes `{ value: review.result, in: [ok] }`.
  The field is an `enum` field of the `output` of a step that comes before the Merge step: an Agent or Model step for `reviewed`, an Agent step for `tested`.
  Each word, the one a bare name stands for included, is in that `enum`; else the file is invalid.
  They work in version 1 and 2 files. A file without them merges as before.
- **`reviewed` holds** for a step whose latest output gives one of the words, or which never had to run (Skipped in every Pass), or whose list has no open blocking finding and either you [overruled](#overruling-findings-at-a-gate-adr-0075) one, or you gave, at a Gate after it, an Answer that has `findings` (so your Answer counts also where the last review said `fix` and left nothing open to overrule). Without such an Answer a verdict that isn't one of the words and has nothing you overruled doesn't hold, also where its blocking findings are fixed or rejected. With a list it holds for each.
- **`tested` holds** where the step's latest output gives one of the words and its latest Attempt began on the commit to be merged and left the branch there.
  A step that committed, and a commit made after it in a Session, were not tested.
  A commit the Merge step made itself, by `resolve:` or `fix_checks:`, counts as tested where its Verify commands or a GitHub check passed on it. A Retry clears the step's output and its rounds begin anew, but it still knows the commits it made before, so that one whose check has turned green is merged without running the tests again.
  A step that never ran doesn't hold.
- **cdeck's checks** are these, and none needs GitHub: the Verify commands of the Run passed; the Worktree has no uncommitted or untracked work; the branch is where the Run's work left it; it has no Conflict with the default branch.
  A commit after the review doesn't end readiness, and a default branch that moved on without a Conflict is not tested again.
  A step Skipped because a Combine step left a Child Task out, or because nothing tested a Resolution, leaves the Run not ready.
- **Retry and `tested`.** See [Retry after the branch moved](#retry-after-the-branch-moved).
- **Where a key doesn't hold** and the step would have merged, it Fails with `merge_not_reviewed` or `merge_not_tested` before it pushes (a commit of its own that no check passed on fails once the checks are read). Where it is Skipped anyway, it stays Skipped, and the Run is not ready.
- **A Merge step that Failed while it was at work**, as when a `fix_checks` or `resolve` Attempt gives up, is judged on the branch as it is once the failure is recorded (a `resolve` step has put it back by then): `commit`, whether that commit was tested and the commits since the review. A later commit ends the verdict as any other.
- **Not ready before the step.** A Run that Completed without reaching its Merge step is not ready: with the Guard's message as the reason where a Guard stopped it (`stopped_by_guard`), else `moved_to_track` or `ended_before_merge`.
- **Not judged:** a Run of a Workflow with no Merge step, a Child Run, a Run that Failed or was Cancelled before its Merge step, a Run that is unfinished, and every Run from before cdeck stored verdicts. A Retry or an Accept drops the verdict, and the Run is judged again.
- **Where you see it:** on the [Run page](using.md#is-it-ready-to-merge) and in the [Merge dialog](../worktrees.md#merging-a-task), where a Run that is not ready can still be merged with **Merge anyway**. A verdict that is not ready always has a `reason`: a Merge step that Failed without words is given those of its failure code.
- **What is stored** on the Run, as `merge_verdict` of its API answer (null where not judged):

| Field | What it holds |
| --- | --- |
| `ready`, `code`, `reason` | the verdict, and why not |
| `commit` | the commit it holds for, or null |
| `reviews` | for each step of `reviewed`: `step`, `field`, `value`, `holds`, `why` (`said`, `never_ran`, `overruled`, `not_said`); null where the file names no review step |
| `test` | `step`, `field`, `value`, `holds`, and the `commit` the step tested; null where the file names no test step |
| `verify` | `passed`, `failed` or `none` |
| `commits_since_review` | each `commit` and `subject` after the one the first named review that ran looked at, oldest first; null where unknown |
| `default_moved_on` | whether the default branch has commits the branch lacks, without a Conflict; null where not looked at or where there is a Conflict |
| `findings` | counts: `open`, `fixed`, `rejected`, `deferred`, `overruled` |
| `changed_files`, `ended_by_answer` | whether the Run reached a step that changes files, and whether your Answer at a Gate ended it before its Merge step (a Gate's Guard, or the Track-change Gate) |

##### Retry after the branch moved

A Retry of a Failed Merge step accepts the branch as it stands, and never stands in for the tests.

- Where the branch's head is where the latest Attempt of the step named by `tested` left it, or the step names none, or that never ran, the Retry carries on as any Merge step's does. So a commit that the tested step made itself is not a move since it ran, and the step fails again with `merge_not_tested`.
- Else the Retry **goes back to that step**: it and every Step recorded after it run again as new records, so that a Gate among them asks again. The earlier records stay, with their Attempts and Answers, marked `replaced`, and no longer count: not for `{{ ... }}`, `when`, `reviewed`, `tested`, the findings (their lists, what a `settles` said of them, your overrulings and your Answers to their step's questions) or where the Run ended. So a Gate that asks again lists every finding that is open now, also one with the number of a finding you overruled before. `limits` sent with the Retry, and those carried over, are those of the tested step's Attempt.
- A commit the Merge step made itself, by `resolve:` or `fix_checks:`, is no move where Verify commands passed on it. Else it is one only where the step failed with `merge_not_tested`.
- Where the tested step is inside a [Repeat](#repeat-steps-and-passes-adr-0063), or a Delegate, Join or Combine step comes after it, it is not run again: the Retry fails the Merge step once more, with `merge_not_tested` and words saying to merge by hand.

The Run read says this before you press: in `retry`, `from_key` is the step the Retry goes back to (else null) and `note` what it does, or why it fails.

#### Resolving a Conflict (ADR-0068)

With `resolve:`, wherever the step would Fail with `merge_conflict`, as it begins or just before merging, a **round** begins instead.
A default branch that moved without a Conflict begins none.

- **Only the Conflict.**
  Where something else would fail the step too (the branch moved, uncommitted work, changes under `.github/` of the Task's own), it fails for that, and no Agent runs.
  A Conflict that includes `.claude/`, `.codex/`, `.agents/`, `.mcp.json` or anything under `.github/` starts no Agent and fails with `merge_conflict`, naming the files.
  Such files that come in cleanly from the default branch are fine, and are not the Task's own changes.
- **A round.**
  It waits for its Task's Session to end and for a place, as any Agent Attempt.
  cdeck then fetches the default branch, merges it into the Task's branch and leaves the Conflict open for the Agent.
  Where git merges it cleanly after all, the merge is taken back, which uses up no round, and the step looks at the branch afresh.
  A step that is told of a Conflict again where git merges the same commit cleanly fails with `merge_conflict`.
- **The Agent** is told what a [Combine step's](#letting-an-agent-resolve-conflicts-adr-0038) is, with this Task's text and summary, and those of the Project's Tasks merged into the default branch since the branches parted (those with a recorded merge commit, the 20 newest).
  It only edits files, and gives back `resolved` or `cannot_resolve` with a reason for each file. It can't ask.
  cdeck checks the result as it does there, and makes the merge commit.
- **Verify commands** then run on that commit, on the same Attempt, with their [rounds](#verify-rounds), which count apart from the block's.
  The block's `agent`, `model`, `grants` and `limits` are those of every one of these Attempts, `verify.model` aside.
- **Rounds.**
  A new Conflict that turns up before the merge begins another, while one of `rounds` is left.
  With none left the step fails with `merge_conflict`.
- **Tested.**
  A commit that holds a Resolution is merged only if the Verify commands passed on that very commit or at least one GitHub check succeeded on it.
  No check appearing, checks that were all skipped or neutral (which still let the wait end and count as passed for everything else), and **Wait for checks** being off, are all not tested.
  This holds for every Merge step, with or without `resolve:`, and for every Resolution of the Task that the default branch lacks, whichever Merge step or press made it, in whichever Run; the Verify commands of all of them count. A step whose branch holds none is unaffected.
  Then the branch is pushed and its Pull request made ready as usual, and the step is **Skipped** with that reason: the Task waits To review.
  With `fix_checks:` too, a fix's commit on top is tested by its own checks.
- **Failure.**
  Where the Agent can't resolve it, or the Verify commands still fail after their rounds, the step fails with `merge_conflict` and the reason, and the branch is put back to where it was before the step's first Resolution.
  The same holds for a step that fails for anything else before it pushes.
- **Once pushed, nothing is put back.**
  Just before it pushes, cdeck drops its record of where the branch was.
  A tested Resolution whose push failed therefore stays, and so does one whose checks then fail (`merge_check_failed`).
- **Your own commits and files** are never dropped.
  A commit of yours on the branch while a round waits, or before the push, fails the step with `merge_branch_moved`.
  Files you edit while a Verify round waits for a place fail it with `merge_worktree_dirty`, and a Cancel leaves them and the branch as they are.
  While an Attempt runs, what is in the Worktree counts as its own, as for a Combine step.
- **Cancel** puts the branch back, at once or once the Agent or the commands have stopped. A restart of cdeck carries the round on.
- **The switch** turned off, or a Track that no longer allows it, noticed while a round waits, Skips the step with nothing merged: a finished Resolution stays on the branch, and an unfinished one is put back.
- **Retry** begins the step afresh, with every round. What the branch still holds stays, and is merged only if tested.
  Limits raised on the Retry are those of every resolving Attempt from then on, its Verify rounds included (as for a press). With `fix_checks:` too they are not those of the Attempts that fix checks, and where the last Attempt was one of those a Retry offers no limits and refuses any sent (`limit_not_taken`).
- **Accept** is offered for a round that failed only because other branches or tags changed (`refs_changed`): it puts what the Agent resolved back onto the branch, then runs the Verify commands again.
- The Run page shows each Attempt, its files and the Agent's reasons.

#### Resolving a Conflict by hand

**Let an Agent resolve it** in the [Merge dialog](../worktrees.md#let-an-agent-resolve-a-conflict) begins an ordinary Run whose definition cdeck supplies in code (id `cdeck:resolve-conflict`, which no file can have): one Step `cdeck:resolve` of type `resolve`, which no file, schema or editor offers.

- **Settings** are the Merge step's `resolve:` block in the Task's latest Run that has one, as that Run holds it, `rounds` and `verify` included, with that Run's Grants and its file's Agent. Without one: every default and no Verify commands.
- **Rounds** are those above. It never pushes or merges: with no Conflict left the step succeeds, and every Resolution stays on the branch, tested or not. A failure puts the branch back to where it was before the Run.
- **The Run** ends with a Notification. It does not wait for the Task's blockers, assesses nothing, begins no follow-on Run and leaves the Track as it was. Retry and Cancel work as for any Run, and as after any newer Run the Task's earlier Runs are no longer retried.
- **What it leaves alone.** The Pull request's description, its `Closes` lines and the combined Child Tasks are read from the Task's latest Run other than these.


### Findings (ADR-0070, ADR-0075)

`findings: <field>` on an Agent or Model step says that the field of its `output` holds the step's list of findings.
It works in version 1 and version 2 files.

```yaml
- id: review
  type: agent
  changes_files: false
  prompt: "Review the commits on this branch against the Task. {{ task }}"
  findings: findings
  output:
    type: object
    required: [verdict, findings]
    properties:
      verdict: { type: string, enum: [clean, fix] }
      findings: { type: array }
```

The field is `type: array` and has no `items`: cdeck fills in the shape as the step starts, and makes the field required.
Giving `items`, or naming a field that is not an array field of `output`, makes the file invalid.

Every finding has all of these fields.
A text may be empty.

| Field | Values |
| --- | --- |
| `number` | a whole number from 1, the same in every Pass |
| `title` | text |
| `grade` | `blocking`, `tidy_up`, `other` |
| `basis` | `wrong_behaviour`, `spec`, `test`, `unasked`, `rule`, `secret`, `none` |
| `where` | file and line |
| `problem` | what is wrong, and what should be instead |
| `trigger`, `path`, `outcome` | text, for wrong behaviour |
| `older` | `true` or `false`: whether it is older than the change |
| `state` | `open`, `fixed`, `rejected`, `deferred` |
| `reason` | text |
| `covered_by` | the open Task that covers it, such as `T-12`, or empty |

The Attempt fails as `output_not_matching_schema`, naming each finding that breaks a rule:

- a number is used twice;
- a `blocking` finding has the basis `none`;
- a finding with the basis `wrong_behaviour`, or a `deferred` one of the grade `other`, lacks a `trigger`, a `path` or an `outcome`;
- a `rejected` or `deferred` finding has no `reason`;
- a finding of the grade `other` is `open`;
- a `blocking` finding is `deferred` in a Run where you answered no question of that step, unless you [deferred that finding at a Gate](#overruling-findings-at-a-gate-adr-0075);
- the output has `verdict: clean` and a `blocking` finding is `open`.

The model keeps the list and returns it whole each time; cdeck has no table of findings.
It reads a step's findings from the latest Pass that gave a list, and never merges the lists of two steps.

A finding that is `deferred` in that list becomes a Task when the Run ends ([Deferred findings become Tasks](using.md#deferred-findings-become-tasks)).

In a prompt, a Note, a message and `{{ history }}`, the list reads as text: one paragraph for each finding, with its empty fields, and a basis of `none`, left out.

```text
#3 blocking, open: The total counts a discount twice
Basis: wrong_behaviour
Where: src/cart.py:41
Problem: The discount is taken from the sum and again from each line.
Trigger: A cart with a discount code
Path: checkout, then total
Outcome: The buyer pays too little
```

#### Overruling findings at a Gate (ADR-0075)

Where a review still blocks, you can say that it is wrong, or that the work can wait. An answer of a Gate says so with `findings`:

```yaml
- id: overrule
  type: gate
  message: The review still blocks.
  answers:
    - { answer: wrong, findings: rejected, does: The findings are dropped and the Run goes on. }
    - { answer: defer, findings: deferred, does: Each finding becomes a Task and the Run goes on. }
    - { answer: stop, does: Nothing is merged. }
```

It works in version 1 and version 2 files. `findings` takes `rejected` or `deferred`; any other value makes the file invalid, as does a Gate that has the key with no step with `findings` before it in the file. What `stop` does to the Run is for a Guard or a Condition to say, as for any answer.

- A Gate with such an answer lists every `blocking` finding that is `open` in the latest list of each step before it. Each step's list stays its own.
- You may mark single findings as **Wrong** (`rejected`) or **Defer** (`deferred`). A mark wins over the Answer for that finding.
- With an Answer that has no `findings`, marks don't count and the findings stay `open`.
- The Gate's output keeps `findings`: for each listed one its `step`, its `number` and its `state` (`open`, `rejected` or `deferred`).
- A finding you overruled has that `state` wherever cdeck reads it, such as `{{ review.findings }}`, the Run page and [the Tasks of deferred findings](using.md#deferred-findings-become-tasks). Its `reason` is your note, or "You overruled it at the Gate, without a note." No model reads the note.
- A number is the same finding in every Pass, so your overruling also holds on a list the step gives afterwards: a blocking finding you overruled stays so where that list calls it `open` again, and no Gate lists it again. Where the list calls it `fixed`, `rejected` or `deferred`, it has that state. A list that drops it has no finding to overrule.
- Such a list may show the finding as `open` beside `verdict: clean` without failing, and may repeat one you deferred as `deferred`.
- Only you answer a Gate. An Agent is refused.

`{{ <step>.findings }}` of an earlier Pass in `{{ history }}` is what the step returned; the Gate's own output there says what you did.

#### Settling the tidy-ups (ADR-0075)

`settles: { findings: <step>, from: <field> }` on an Agent step is for a small fix that nobody reviews. The step says what became of each tidy-up, and the list shows it without another review.

```yaml
- id: tidy
  type: agent
  prompt: |
    Fix the tidy-ups that are open in this list, and nothing else. Change only documents, comments, tests and names.
    Return one entry in `answers` for each, by its number. Where one is wrong, dispute it and say why.

    {{ review.findings }}
  settles: { findings: review, from: answers }
  output:
    type: object
    required: [answers]
    properties:
      answers: { type: array }
```

`findings` names an earlier step of the file that has `findings`. `from` names a field of this step's `output` that is `type: array` and has no `items`, and is not the step's own `findings` field. Anything else makes the file invalid. It works in version 1 and version 2 files.

cdeck fills in the shape of the array's entries and makes the field required: `number`, `result` (`fixed` or `disputed`) and `reason`, which may be empty.

- An entry counts only for an open `tidy_up` of the named step's list. `fixed` makes it `fixed`. `disputed` makes it `rejected`, with the entry's reason.
- An open tidy-up that no entry names stays `open`, and the Run page says **Not fixed** of it. It stops nothing.
- An entry for a blocking finding, or for a number the list lacks, is ignored. Where two entries name one number, the first counts.
- The entries count once the step has Succeeded, and only for the list it answered. If the named step gives a newer list afterwards, that one stands as it is.
- Where the named step was Skipped and never gave a list, there is nothing to settle.

The Run page and `{{ review.findings }}` show the list with the entries laid on. `{{ history }}` shows what each step returned: the review's list as it gave it, and then this step's entries.

### Writing the Pull request's description (ADR-0067)

An Agent step may write the description that the Task's Pull request is opened with:

```yaml
- id: describe
  type: agent
  skill: mattpocock-skills:pr
  model: haiku
  changes_files: false
  prompt: |
    Write the description of the Pull request for the branch you are on. Read its diff yourself.

    {{ task }}

    {{ history }}
  output:
    type: object
    required: [description]
    properties:
      description: { type: string }
  pull_request: { body: description }
```

- `body` names a text field (`type: string`) of the step's `output`, and the step must have `changes_files: false`.
  Anything else makes the file invalid.
  A Model step can't have the key.
- **What it is used for.**
  The Merge step and the Merge dialog, for **Open draft** too, take the description from it: the `Closes #N` lines, which cdeck writes itself, then the field.
  You can still edit it in the dialog.
  The title stays the Task's, and an open Pull request keeps its own description.
- **How long it counts.**
  It counts while no later Step of the Task, in this Run or a later one, has changed files.
  A later description step replaces it.
- **If it Fails**, by a limit, a crash, an output that doesn't fit or an empty field (`description_empty`), the Run goes on to the next Step.
  The Step is shown as failed, with why, no Notification is sent, and the fallback below is used.
  It is the only Step whose failure doesn't fail the Run.
  Cancel ends the Run as ever.
- As it may have given nothing, no other Step may name its fields.
- **The fallback**, also for a Workflow with no such step: the `Closes #N` lines; for a Parent Task the combined Child Tasks, those **Not included** and the Conflicts an Agent resolved; then the `summary` of each Step that changed files, in the order they ran.
  The summary of a Step that didn't change files, such as a review or a full test suite, is never in it.
- A Step **changed files** if the Task's branch stands elsewhere after it than before it, whatever its `changes_files` says; for a Combine step, always; for a Merge step, only where a round fixed failed checks, so that resolving a Conflict leaves a written description standing (ADR-0067).
- **Where to put it.**
  After the last step that changes files, and right before the Merge step if there is one.
  In a Workflow without a Merge step it is the last working step.
  Where a step runs only sometimes, as a fix that a Condition runs after a review, one description step after the Condition is enough: `{{ history }}` tells it whether there was a fix.

  ```yaml
  version: 2
  projects: [Website]
  steps:
    - { id: build, type: agent, prompt: "Design and build this page, and commit it. {{ task }}" }
    - id: review
      type: agent
      changes_files: false
      prompt: "Review the page this branch adds. Return fix with what to change, or pass. {{ task }}"
      output:
        type: object
        required: [verdict, findings]
        properties:
          verdict: { type: string, enum: [pass, fix] }
          findings: { type: string }
    - id: by-verdict
      type: condition
      value: review.verdict
      cases:
        fix:
          - { id: polish, type: agent, prompt: "Fix these and commit. {{ review.findings }}" }
      otherwise: []
    - id: describe
      type: agent
      changes_files: false
      prompt: "Describe this branch's change for its Pull request. {{ task }} {{ history }}"
      output:
        type: object
        required: [description]
        properties:
          description: { type: string }
      pull_request: { body: description }
  ```

#### The history

`{{ history }}` gives what happened on the Task so far, from cdeck's own records.
It is valid in every text a reference may stand in, is worked out only if the text names it, and never fails a Step.
It holds, in order:

- each earlier Run of the Task, marked as earlier, then this one;
- in a Run, each Step that has ended, with its kind, its Pass and its outcome, why it failed or was Skipped, and its output, so that of every Pass of a Repeat step and not only the last;
- the questions a step asked, with your Answers;
- the results of the [Verify commands](#verify-commands) and what each Verify round did;
- of a Combine step, the Child Tasks combined and left out, and the Conflicts an Agent resolved;
- after the Delegate step that began them, the Child Runs, each under its Child Task's number and title, told the same way.

It is at most 60,000 characters.
Where it would be longer, the longest values are cut, each with a final `[… cut, N more characters]`, and every Step is still named with its outcome.
Only with hundreds of Steps are the oldest left out, and it says how many.
With nothing to tell: `(nothing has been done yet)`.

### Guards (ADR-0063)

In a `version: 2` file, an Agent, Model, Condition or Gate step may say when the Run carries on after it, shaped like `ask.when`:

```yaml
guard:
  when: { outcome: [done] }
  otherwise: "Stopped at {{ implement.outcome }}: {{ implement.comment }}"
```

- A Guard is allowed on Agent, Model, Condition, Gate and Repeat steps only: the other kinds have no field to test.
- `when` has one field of the step's own output and the values that let the Run carry on. The field must be an `enum` of the step's `output` (a Gate's is `answer`, whose values are its answers), and each value one of that `enum`. A Condition has no output, so its field is `value`, what its `value:` reads, and the Guard is read before a branch is taken; what the Condition reads must be an `enum`.
- `otherwise` is the message, with `{{ ... }}` references to the step itself and the Steps before it, as a Notify step's `message` has.
- The Guard is read when the step has succeeded, by the core, not by its kind: after an Attempt that passed its checks and Verify commands, a Gate's Answer, an Accept, or carrying on unanswered, and after the step's `assess` (below). Where the field has none of the values, the Run **ends Completed**, not Failed, because what it stops for needs you, not a Retry. The Steps it never came to are recorded Skipped, and the message, filled in, is sent as the Run's Notification (the same as a Notify step's). If the message can't be filled in, the step fails as a Notify step does.
- The step's `assess` is applied first, and the Guard is read only where the Run would go on to the next Step: where the `assess` changes the Track (the Run ends there, or waits At a Gate cdeck adds), the Guard is not read, so an Escalate that moves the Task is not stopped by a Guard on `outcome: [done]`. Where it leaves the Track as it was, or the output doesn't match `assess`, the Guard is read, and the Assessment it saved stays.
- A problem with a Guard points at its place in the file, `guard.when.<field>` or `guard.otherwise`. A `version: 1` file with a `guard` is refused with "Use version 2".
- A Guard on a Step in the body of a Repeat ends the Run too: the Repeat step ends with the Pass it was in, the Steps of that Pass not yet run are Skipped in it, the Steps after the Repeat are Skipped, and the Passes before are as they were.
- A Guard on a **Repeat step** reads its output: the field is `met`, with the values `true` and `false`. It is read when the Repeat has ended, by a match of `until` or by `max` being spent. So `guard: { when: { met: [true] }, otherwise: "Not clean after {{ polish.pass }} Passes." }` lets a Repeat whose `max` is spent end the Run **Completed** with that message, where without a Guard it Fails with `repeat_spent`.

### Steps that run only when needed (ADR-0080)

In a `version: 2` file, an Agent, Model, Gate, Task or Notify step may say when it runs:

```yaml
- id: look
  type: agent
  changes_files: false
  prompt: Open the pages the change touches and use them.
  when: { value: review.page_check, in: [needed] }
```

- **`value`** is `<step>.<field>`: an `enum` field of the output of an earlier Step (a Gate's `answer`, a Join's `outcome`), or an earlier or enclosing Repeat's `pass` or `met`. What a Condition's branch gives is not named outside that branch, and in the body of a Repeat only the Steps before are earlier.
- **`in`** lists the values at which the Step runs, matched by their text. Each must be one the field can have; `pass` has the numbers 1 to `max`. Anything else is an error in the file.
- **What is read** is the latest output of the named Step, in any Pass. A Pass that Skipped that Step leaves the output of the one before.
- **No match, no run.** Where the value isn't listed, or the Step has no output yet, the Step is recorded Skipped with that reason and the Run goes on. Its [Guard](#guards-adr-0063), `ask` and `assess` are not read. A Gate so skipped doesn't wait.
- **Reading it later.** A later Step may name a Step that has `when`, also one in a Repeat's body from after the Repeat. It reads the latest output, or nothing: `{{ <step>.<field> }}` renders empty, a Condition on it takes `otherwise`, and a Task step's `create.from` creates nothing.
- **It isn't certain to run.** So a Step with `when` doesn't count as what a [Merge step](#merging-adr-0042) needs before it, it is not a [Delegate step](#delegating-adr-0024)'s `tasks` or `approved_by`, and a Gate with `when` doesn't stand between a list and the [Child Tasks created](#creating-child-tasks-adr-0036) from it.
- A version 1 file with `when` is invalid: it says to use version 2. The Workflow editor shows it on the Step's card and has no field for it: change it in the YAML view.

### Asking (ADR-0021)

An Agent step, file-changing or not, may say when its output means it has questions that only you can answer, and which field holds them:

```yaml
ask: { when: { outcome: [needs_info] }, questions: comment }
```

- Both keys are required.
  `when` has the shape of `fails_on` and is matched the same way: it matches if any field it names has one of the values given for it.
  Each such field must be a required `enum` of the step's `output`, and each value one of that `enum`.
  `questions` names a required text field (`type: string`) of the `output`.
  Anything else makes the file invalid.
- After an Attempt succeeds, the output schema, `fails_on` and the checks after a file-changing step are applied first, and a failure wins.
  Only then, if the output matches `when`, the Run is **Asking**: the Step waits, and no later Step is reached.
- You answer in cdeck with 1 to 10,000 characters, spaces at either end not counted.
  **Go with recommended** answers with that phrase, followed after a blank line by anything you typed, 10,000 characters in all; it is always offered.
  Nothing is written to GitHub because a step asked, and answering does not read the Issue again: the Run keeps the copy you approved.
- You may instead **carry on without answering**: the Step succeeds with its output unchanged, no Attempt is added and the next Step begins.
  The round keeps its questions and has no Answer.
  A Combine step whose Agent [asks](#letting-an-agent-resolve-conflicts-adr-0038) has no output to go on with, so it fails with `combine_conflict` instead and its branch is put back.
- Each of the three is final, is refused unless the Run is Asking, and is refused if meant for an earlier round.
- The Answer runs the same Step again as a new Attempt, in a new conversation, under the file's limits.
  It waits its turn like any Agent step.
  Its prompt is the skill invocation and the rendered `prompt`, followed by every round so far, each with its questions and your Answer.
  A Retry of a later failure keeps the rounds.
  Where the step failed after an Answer before its new Attempt began, Retry also runs it under the file's limits, with any you raise.
- The new output replaces the old, so later Steps see only the latest.
  There is no limit on rounds.
  A step that changes files finds in the Worktree what the earlier Attempts left there.
- Accepting the branch or tag changes of a step whose output also matches `ask` leaves the Run Asking instead of carrying on.
  Once you answer, the step no longer counts as accepted, as it runs again and is checked afresh.
- While Asking, a warning that doesn't stop you says if the Issue's title, body or Comments differ from the Run's copy, as at a Gate.

### Assessments (ADR-0061)

See [Tracks](tracks.md) for using them, and [Example Workflows](README.md) for the reference file of each Track.
It replaces `track:` (ADR-0026, ADR-0043): a Step no longer names the Track.
It describes the Task, and the Project's Tracks decide where it goes.

- A Task's Assessment is a Kind from its Project's own list ([ADR-0064](../adr/0064-each-project-has-its-own-kinds.md)), an Effort (`trivial`, `small` or `large`) and any number of the Project's Areas, or none (untriaged).
  A Project has an ordered list of Tracks, and the first rule that matches the Assessment is the Task's Track; its Workflow is a file id or `human`.
  A Project's Triage Workflow is a pick of its own.
- An Agent or Model step may declare `assess: { when: { outcome: [routed] }, kind: kind, effort: effort, areas: areas, reason: reason }`.
  `when` and `reason` are required, and at least one of `kind`, `effort` and `areas`.
  An optional `note: <field>` names a text field (`type: string`) of the `output` ([below](#the-note-of-an-assessment-adr-0089)).
  A Model step with a `backend` may not have it.
  An optional `suggest: { value: suggestion, reason: proof, related: tasks }` may hold the Run at a Gate ([below](#a-suggestion-adr-0089)).
  An optional `overlaps: <field>` names a required field of the `output` with `type: array` and `items: {type: integer}`.
  `when` has the shape of `fails_on`, and each value in it must be one of the `enum` of a required field of the `output`.
  `kind` names a text field (`type: string`) of the `output`, or one with an `enum` whose values are Kinds of the Projects the file names.
  `effort` names a text field with an `enum` whose values are all Efforts.
  `areas` names an array whose `items` are text (`type: string`), or have an `enum` whose values are Areas of the Projects the file names.
  `reason` names a required text field.
  Anything else makes the file invalid.
- <a id="the-note-of-an-assessment-adr-0089"></a>**The Note of an Assessment** ([ADR-0089](../adr/0089-triage-reads-the-code-and-may-suggest-closing-a-task.md)).
  Once the Assessment is accepted, cdeck writes the field that `note` names on the Task as a Note of the Category `triage`, by cdeck and with the Run: for a first Assessment and for an Escalate alike, also one that then waits At a Gate.
  The Follow-on Run holds it with the other Notes the Run wrote.
  It supersedes the earlier current `triage` Notes of the Task that are by Agents or cdeck, never yours.
  A Step of a Run writes one such Note: a restart, a Retry and a later Pass of a Repeat write no second one.
  An empty field writes none and marks nothing, and nothing is written where nothing is assessed (the output doesn't match `when`, or `ask` or a failed check holds the Step).
  A text longer than a Note may be (200,000 characters) is cut off.
- <a id="a-suggestion-adr-0089"></a>**A suggestion** ([ADR-0089](../adr/0089-triage-reads-the-code-and-may-suggest-closing-a-task.md)).
  `suggest` needs all three keys.
  `value` names a required field with an `enum`; `duplicate`, `already_done` and `not_worth_doing` suggest closing the Task, `blocked` suggests a blocker, and any other value suggests nothing.
  `reason` names a text field (`type: string`), and `related` an array of Task numbers (`items: {type: integer}`).
  A Task below this one in the tree never counts as what it duplicates, whether or not it is in Intake: it is dropped from `related`, and with none left the Task goes on.
  A duplicate of its own Parent Task, or another above it, still counts.
  `accept` checks this again, so one moved below this Task meanwhile counts as gone.
  A Model step with a `backend` may not have it.
  It counts only for a first Assessment.
  [Tracks](tracks.md#a-close-suggestion-adr-0089) says when the Run waits at the Gate `cdeck:suggestion`, and what `accept` and `refuse` do; for `blocked`, see [a blocker suggestion](tracks.md#a-blocker-suggestion-adr-0089).
- **`track:` is invalid**, and its message says to use `assess:`.
  There is no automatic rewrite of your own Workflow files.
- **What cdeck offers.**
  `{{ kinds }}` and `{{ areas }}` give one `name: description` line for each Kind and each Area of the Run's Project (a note says so where it has no Areas).
  As each Attempt starts cdeck fills in the `enum` of the `kind` field and of the `items` of the `areas` field, with every Kind and every Area of the Run's Project, where the file gives none, whether or not a rule uses it.
  A hand-written `enum` keeps working and keeps its order, less any value the Run's Project doesn't have, so that a file shared by several Projects may name the Kinds and Areas of all of them; a value that is no Kind, or no Area, of any Project the file names makes the file invalid with the reason.
  Where the Run's Project has none of the values written, it is offered all of its own.
  A Project with no Areas is offered an empty list only.
  A Kind or Area that was removed while the Step worked fails the Step, which can be retried: "the Kind design was removed while this Run worked. Retry the step."
- After an Attempt succeeds and `ask` does not hold it, an output matching `when` assesses the Task.
  When the Task is untriaged (a Triage step), `kind` and `effort` must be given, or the Step fails (`assessment_incomplete`); `areas` may be empty.
  The Assessment is saved with the source `triage`, routing works out the Track, and the Run ends at that Step as Completed with later Steps Skipped.
  When `overlaps` names a list that is not empty, the stored reason becomes `<reason> Overlaps open #12, #34.`, with the numbers in the model's order and without repeats.
  It is advisory: it never changes the Assessment or the outcome.
  (A failing output schema, `fails_on`, a ref check or `ask` wins over `assess:`.)
- On a Task that is already triaged the same output is an **Escalate**: it gives only the parts it revises, `kind`, `effort` and `areas` each optional (a field left out or empty keeps that part; the `areas` it gives replace the list, an empty list clears it), and routing works out the Track again.
  The same Track: the Assessment is saved with the source `escalation`, the change (`before`, `after`, `reason`, `source`) is recorded on the Run (`assessment_changes`), and the Run carries on to its next Step.
  Another Track: the Run ends there as Completed with later Steps Skipped and the old Assessment is kept.
  A move to a Track whose Workflow is `human` sets the new Assessment, sets `ready-for-human`, notifies and begins nothing, with no Gate.
  Any other move waits At a Gate cdeck adds, in no file: it shows the Assessment before and after, the old and new Track, the matching rule, the reason and the Workflow that would run.
  `go` saves the new Assessment and begins the Track's Workflow as a new Run whose Approval is that Answer (with its own Carry-over Note); `no` keeps the old Assessment and begins nothing ([Tracks](tracks.md#an-escalate), ADR-0061).
  A Kind or Area removed while the Step worked fails the Step, as for Triage.
- The Track's Workflow begins as one Run, approved by the ending Run's Approval, passed on once.
  Where the Track's Workflow is `human`, the Task gets the `ready-for-human` Label, you are notified (the Notification names the Task, not the Agent's reason), and nothing begins.
  A Task's Assessment records its source as `triage` (a Run set it), `escalation` (a Run revised it) or `you`, the same words a Run records.
  A Run records, as it begins, its Track, the place of the matching rule and the Assessment.
  A kept output (after Carry on or Accept) assesses the Task like a passing one.
  The exception is an Assessment given by a Step that had an Attempt on a local Backend, including one a Claude fallback then answered: it begins no Run, and waits for your Dispatch ([Tracks](tracks.md#what-approves-the-next-run), ADR-0028).
  So does a first Assessment given by a Run that a Take on approved, where the Track doesn't start when taken on (ADR-0082).
- A Workflow that declares `assess:` on any Step is refused as a Delegate step's `workflow` (ADR-0024).
- An empty pick, or a picked Workflow that is invalid or doesn't name the Project, refuses the Run with the reason, with no fallback.

### Grants and values

**A step's environment.** Every program cdeck starts for a step (the Agent, its commands, [Verify commands](#verify-commands) and MCP servers) gets a cleaned environment: `HOME`, `USER`, `LANG`, a `PATH` of the usual directories and the `read` paths of its Grants, and a private temporary directory in `TMPDIR`.
It also gets `XDG_CACHE_HOME`, set to a `cache` directory inside that temporary directory, so `uv run` and other tools that follow XDG have a cache they can write, and an empty one at the start of each step.
npm keeps its cache in `~/.npm` and does not follow XDG, so every program that gets `XDG_CACHE_HOME` also gets `npm_config_cache`, set to an `npm` directory inside it.
For any other tool that doesn't follow XDG, a Grant may have `caches`: variables that point into the step's cache (below).
Claude Code's own sandbox lets the Agent's commands write only in the working directories and its own temporary directory, so the adapter adds this `cache` directory to what it may write, and nothing else.
The cache is never your own `~/.cache`, and never shared between steps or Runs: an Agent that could write there could plant packages that your own `uv` would later run outside any Sandbox.
For the same reason Grants have no `write` key.
An Ollama step runs no commands, so it needs no cache.

- Everything that widens what an Agent step may reach sits in a named `grants:` block in the same file: domains, read paths, web tools, Unix sockets and the command timeout, machine-specific paths included.
  A Grant also holds the step's `caches`.
  Its limits are set on the Step.
  A Step's grants add up.
  Nothing can turn the sandbox off, hand over credentials or remove the time or spend limit (ADR-0013).
  Which read paths are refused is below.
- A `domains` entry is a domain name (`*.example.com` too) or an `IP:port`, such as `172.18.0.5:8080`, which grants that one port of that one IPv4 address.
  A program in the Sandbox reaches it through the Sandbox's proxy: cdeck narrows its `NO_PROXY` (and `no_proxy`) to `localhost,127.0.0.1,::1`, because `srt` sets it to the private ranges, whose traffic would skip the proxy and find no route.
  A file with an entry that has a colon but is not an IPv4 address and a port from 1 to 65535 (`172.18.0.5:0`, `example.com:80`) is refused, naming the Grant and the entry.
  Reaching a container this way needs its address to be fixed, as a compose file does with a static `ipv4_address` on a network with a set subnet; a name or an address Docker picks at start can't be granted.
  The bridge gateway (such as `172.17.0.1`) counts as a host address and is denied by `srt`, so grant the container's own address.
  A Codex step's own commands reach it too, through the same proxy (see [below](#codex-agent-steps-adr-0030)).
- `caches` is a mapping of variable name to a path inside the step's private cache:

  ```yaml
  grants:
    rust:
      domains: [index.crates.io, static.crates.io]
      read: [~/.cargo/bin, ~/.rustup]
      caches: { CARGO_HOME: cargo }
  ```

  The Agent of a step with this Grant, its commands and its Verify commands get `CARGO_HOME` set to the `cargo` directory in the step's cache, which exists before they start.
  It widens no path that can be written, as the cache is writable already.
  The file is refused, naming the Grant and the entry, where:
  - a name is not letters, digits and `_`, or starts with a digit;
  - a path is empty or not relative, or has `..`, `~`, a `$` variable or a `{{ }}` reference;
  - a name is one that decides what code runs, or that cdeck, the Agent or the Sandbox rely on, whatever its case, as the Agent could write what it points at and have it loaded outside its inner sandbox: `PATH`, `HOME`, `USER`, `LANG`, `TMPDIR`, `ENV`, `BASH_ENV`, `SHELL`, `ZDOTDIR`, `GCONV_PATH`, `LOCPATH`, `PAGER`, `EDITOR`, `VISUAL`, `MCP_TIMEOUT`, `npm_config_cache` (cdeck sets it), the proxy variables (everything ending in `_PROXY`), and everything beginning with `LD_`, `DYLD_`, `XDG_`, `BASH_`, `GIT_`, `NODE_`, `OPENSSL_`, `RIPGREP_`, `PERL5`, `RUBY`, `PYTHON`, `CLAUDE_`, `ANTHROPIC_`, `CODEX_`, `OPENAI_` or `CDECK_`;
  - two Grants of one Step give a name different paths.
- A path under `read:` is absolute, `~` or starts with `~/`, and has none of `* ? [ ] { }`.
  The folder itself and the `bin` in it are added to the end of the step's `PATH`, for its Agent and its commands, and nothing deeper.
  So for a version manager that keeps each version in a folder of its own, as nvm does, grant that version's folder.
  It is refused where it is a protected location, is inside one or contains one, so `~`, `/`, `~/.config` and `~/.local` are all refused.
  It is judged both as written and with symlinks resolved, against each location as written and resolved, whether or not the location exists.
  Granted directories are not scanned.
  Protected are:
  - keys and keyrings: `~/.ssh`, `~/.gnupg`, `~/.password-store`, GNOME's `~/.local/share/keyrings` and `~/.gnome2/keyrings`, KDE's `~/.local/share/kwalletd` and `~/.kde*/share/apps/kwallet`;
  - cloud and containers: `~/.aws`, `~/.azure`, `~/.config/gcloud`, `~/.kube`, `~/.docker`;
  - tool logins: `~/.config/gh`, `~/.netrc`, `~/.git-credentials`, `~/.config/git/credentials`, `~/.npmrc`, `~/.pypirc`, `~/.cargo/credentials`, `~/.cargo/credentials.toml`;
  - the Agent: `~/.claude.json` and `~/.claude`, except `~/.claude/skills`, `~/.claude/plugins/cache`, `~/.claude/plugins/marketplaces` and what is inside them; and Codex's `~/.codex` (and `$CODEX_HOME` where it is set elsewhere, which holds `auth.json` and your conversations), except `skills` and `plugins/cache` in it and what is inside them;
  - browser profiles: Firefox, Chrome and Chromium, with their Snap and Flatpak locations;
  - cdeck: its configuration directory, data directory (which holds the Worktrees it makes by default) and database file with SQLite's side files, wherever configured;
  - runtime: `/run` and `/tmp`.

  Where `XDG_CONFIG_HOME` or `XDG_DATA_HOME` moves any of these, the moved location is protected as well as the default one.
- Every Grant in a file is checked, used or not, and a refused path makes the file invalid, with an error naming the Grant and the path.
  The paths of a Step's Grants are checked again as each Attempt starts: one refused by then, as when a link has changed, fails the Step before the Agent starts.
  A path is never silently dropped and there is no override.
  Only these known locations are refused: you remain responsible for other secrets under a path you grant, such as a `.env` file or a token in a marketplace's git URL (ADR-0013).
- `{{ ... }}` is a plain reference: `task`, `issue`, `task.title`, `open_issues`, `files`, `commits`, `glossary`, `kinds`, `areas`, `history`, `parallel_work`, `open_tasks`, `your_words`, `tasks_folder`, `blocked_by` or `<step>.<field>`.
  No filters or logic.
  It may name only a Step certain to have run.
  Lists render one item per line.
  The Task's text appears only where `{{ task }}` is written.
  It is the title, the body, the current Notes and, on a Linked Task, the Issue's visible Comments, in that order; `{{ issue }}` is another name for it.
  Each Note is headed with its number, its [Category](../comments.md#categories-and-superseded-notes) (none for a plain one) and who wrote it, such as `Note 241 (brief) by an Agent`.
  A Superseded Note is never shown, yours included, and the text then ends with what was left out, such as `Not shown: 1 superseded`.
  A Note is text an Agent may have written, so it is set out and stripped of HTML comments exactly as a Comment is.
  A Run holds all of it as approved, each Note with its number, Category and mark: Notes added later are not in it, and a Category or mark changed later does not change it.
  A Run that began before cdeck held those shows its Notes without number or Category.
  An Agent or Model step may narrow the Notes with [`notes`](#the-notes-a-step-is-given-adr-0084).
  The four context names are described under [Context for Model steps](#context-for-model-steps), `history` under [The history](#the-history), `parallel_work` under [Parallel work](#parallel-work), `open_tasks` under [Open Tasks](#open-tasks), and `your_words` under [Your words](#your-words).
  `your_words` may stand only in the `prompt` of an Agent or Model step: anywhere else makes the file invalid.
  [`tasks_folder` and `blocked_by`](#the-other-tasks-adr-0089) may stand only in the `prompt` of an Agent step, likewise.

#### Sharing a service between Runs

Two Runs that use the same service at once, such as a test backend in a container, can disturb each other: read-only steps run side by side by default, and the step limits know nothing of services.
cdeck starts no copy for each Run ([why](../../.out-of-scope/service-container-per-run.md)).
Let the service take one Run at a time instead. Keep its container running at a fixed address, with a small HTTP server of your own in it that starts and stops the service:

- **Load.** The step sends the code to test, such as a `git archive` of its commit, with a name for who holds the service, such as the commit's SHA. The server throws away the state of the last test, starts the service on that code and answers once it is ready.
- **Busy.** While one holder has the service, a load by another gets `409`. Two Runs on the same commit look like one holder, so add something of the Run's own to the name if that can happen.
- **Stop.** The step frees the service when it is done.
- **Automatic stop.** The server also frees it after a set time, so that a Run that failed or was Cancelled blocks nobody.

The step needs a Grant for the `IP:port` of the server and of the service, and no Docker access, which no step should have.
Tell the Agent in its prompt to wait and try again on `409`, and to return an outcome that `fails_on` names if the service stays busy, so that you can Retry the step.
The wait counts against the step's `minutes`, so allow for a whole test by another Run on top of the step's own.

### The Notes a step is given (ADR-0084)

`notes`, on an Agent or Model step, is a list of [Categories](../comments.md#categories-and-superseded-notes), with `plain` for Notes without one, such as `notes: [spec, brief, plain]`.
`{{ task }}` and `{{ issue }}` then show only the current Notes of those Categories, in that step only: its prompt, and the prompt of its own [Verify rounds](#verify-rounds).
Without `notes` the step gets every current Note, as do a Gate's message and any prompt of a step without the setting, such as one that resolves a Conflict.
A `notes` on a step whose prompt never writes `{{ task }}` is allowed and matters only to its Verify rounds.

- Your Notes and Carry-over Notes are always shown, whatever the list says, so `notes: []` leaves only those.
- Superseded Notes are never shown.
- A `triage` Note is headed as Triage's first look, to be checked, not fact.
- The text ends with how many Notes were left out, of each Category, such as `Not shown: 1 spec, 2 reports, 1 superseded`.

The shipped steps that implement, review or fix, the Page check and the step that writes the Pull request's description have `notes: [spec, brief, decision, research, triage, plain]`.
Triage and the steps that write a brief or a spec have none.

### MCP servers (ADR-0058)

A file may hold a top-level `mcp_servers:` block, beside `grants:`, and an Agent step names the servers it gets with `mcp_servers: [names]`.
Each server is `{command, env, grants, tools}` and no other key:

- `command` is an argv list of strings, required and not empty; there is no shell string.
- `env` is a mapping of string to string, optional: literal values, not secrets.
- `grants` is a list of names of the file's own Grants, optional, apart from the step's.
  A server's Grant that holds `web_tools`, `command_minutes` or `caches` is refused, naming the server and the Grant; only `domains`, `read` and `unix_sockets` mean anything for a server, which has its own `env` and private home.
  Its read paths are refused as any Grant's are (above).
  A name that is not a Grant of the file is an error.
- `tools` is a list of strings, optional.

A step that names a server the block doesn't hold is an error, naming the step and the server.
Only Agent steps take `mcp_servers:`.

Adding a server, changing any field of its block (`command`, `env`, `grants` or `tools`) and a step naming a server it did not name before each [ask for confirmation](using.md#confirming-a-save-that-widens), as a new Grant does.
Removing a server or a name does not.

**Where a server runs (Claude Code steps).**
The Agent starts each server it is given already wrapped by the Sandbox, inside the Agent's own Sandbox: a nested `srt`, whose traffic goes through the Agent's proxy, so a `domains` Grant of the server (an `IP:port` of a container, say) is also allowed to the Agent's own process.
Its reach is the server's Grants alone (`domains`, `read`, `unix_sockets`), not the step's: the step's directory is read only to it even in a step that changes files, and it runs there.
It gets a private temporary directory and home of its own, in the step's.
Its `env` is set after `srt`, inside its Sandbox, and never on `srt` itself (a process outside it, with the Agent's reach, where `NODE_OPTIONS` or `LD_PRELOAD` would run code): the `env` of its entry in `mcp.json` holds only the `TMPDIR` of that private directory.
What the server sees is what `env -C` passes on: whatever `srt` was started with (the environment Claude Code starts its servers with, which cdeck does not choose, and the proxy settings `srt` adds), over which cdeck sets `HOME` (the private home), `USER`, `LANG`, a `PATH` of the usual directories and the `read` paths of its Grants, `TMPDIR`, `XDG_CACHE_HOME` (the `cache` directory beside the private home, in its private temporary directory) and `npm_config_cache` (the `npm` directory in it), and over those the server's own `env`. The variables of the step's `caches` are unset, as they point into the step's cache, which the server can't write; `env` removes nothing else, and the Agent's own `CLAUDE_CODE_*` and `BASH_*` settings and cdeck's environment are not added.
A file cannot name the private temporary directory in a literal `env`: cdeck expands no variables.
A server that needs a path in it, such as uv's `UV_PROJECT_ENVIRONMENT`, takes it from `$TMPDIR` in a shell command, and uv's cache lands in the server's own private `cache` directory (`XDG_CACHE_HOME`):

```yaml
command: [sh, -c, 'UV_PROJECT_ENVIRONMENT="$TMPDIR/venv" exec uv run --quiet --frozen --project tools/kodi-mcp kodi-mcp']
```

**Starting a server faster.** A server like that one downloads its dependencies again on every start, as cdeck keeps no cache between Runs ([why](../../.out-of-scope/mcp-server-install-cache.md)).
To avoid it, install the dependencies once, outside a Run, in a directory of your own, and give the server a `read` Grant for it. For a Python server with its code in `tools/my-mcp/src`:

```sh
UV_PROJECT_ENVIRONMENT="$HOME/.local/state/my-mcp/venv" uv sync --frozen --no-dev --no-install-project --compile-bytecode --project tools/my-mcp
```

```yaml
grants:
  my_mcp_venv:
    read: [~/.local/state/my-mcp/venv, ~/.local/share/uv/python]   # the second, if uv installed your Python

mcp_servers:
  my-mcp:
    command: [/home/you/.local/state/my-mcp/venv/bin/python, -c, 'from my_mcp import main; main()']
    env: {PYTHONPATH: tools/my-mcp/src}   # relative to the step's directory, where the server runs
    grants: [my_mcp_venv]
```

The code is still the step's own, only the dependencies are shared, and the server can't change them and needs no Grant for the package index.
`--no-install-project` keeps the code of the checkout you ran it in out of the venv, and `--compile-bytecode` is there because the server can't write any.
Run the command again whenever the lock file changes: until then every Run uses the old dependencies, one that changes the lock file itself included.

The Agent's own Sandbox also lets it read the real `node` that runs the server's `srt`, the `srt` package and the real `rg`, as the nested `srt` needs them.
The step's settings allow `mcp__<server>__*`, or, where the server has `tools:`, only `mcp__<server>__<tool>` for each tool listed: `tools:` narrows what the step may call, it does not stop the server from offering the others, and `--mcp-config` lists only the step's servers, with `--strict-mcp-config` so that `.mcp.json` and your own configuration stay out.
The wrapped command and `env` are in the Attempt's `mcp.json`, readable by you alone; `env` is not printed on the Run page or in logs beyond what the file shows.
A step ends as `mcp_unavailable`, naming the server, if the Sandbox can't wrap it (before the Agent starts) or if Claude Code's `init` message doesn't report it as `connected` (the message gives the status it reported, and the Agent is stopped); the step never runs without the server or with it uncontained, and nothing is checked at Dispatch. A Claude Code step that names servers waits up to two minutes for each to start (`MCP_TIMEOUT=120000` in Claude Code's environment, whose `init` message waits for a slow server instead of reporting it `pending`), so a server that installs its dependencies on every start still connects; a step with no server is left as it was.

#### MCP servers in Codex steps

A Codex step that names servers gets the same wrapped servers in the same nested Sandbox, given to `codex exec` as one `-c mcp_servers.<name>=` override each, holding the wrapped `command`, `args` and `env`.
Your own Codex configuration stays out (`--ignore-user-config`); approval policy and permission profile are the same as for a step with no servers.

- Every server is `required`: one that doesn't start ends the step before the turn as `mcp_unavailable`, naming the server and the reason Codex printed. Codex waits two minutes for each (`startup_timeout_sec`), as a Claude Code step does.
- The proxy variables of the step's Sandbox are passed on to the server (`env_vars`), as Codex starts it with a trimmed environment; without them the server's own Sandbox could reach no network.
- A Codex step with servers declares `unix_sockets: true`, as the nested `srt` makes sockets, so the Sandbox's seccomp filter is off for Codex and its commands in that step. A Codex step with no servers keeps it.
- **`tools:` approves.** Codex runs with approval policy `never`, and then refuses a call to a tool that needs approval (openai/codex#24135). With `tools:`, only the tools listed are offered (`enabled_tools`) and each is approved. **Without `tools:`, all of the server's tools are offered and none is approved:** Codex calls only the tools the server marks read-only, or neither destructive nor open-world, and refuses the others when it calls them. A server whose tools carry no such marks is therefore of no use to a Codex step until the file lists its tools.

### Triggers (ADR-0036, ADR-0018)

A Trigger names one label.
It is live while its file is valid, it does not say `enabled: false` and no other enabled Trigger of the same Project names the label, ignoring case.

A Trigger fires only when you add its Label to a Task, Linked or Local, in cdeck's pages: the route that adds a Label does it, for a request that is yours, and nothing else calls it.
So a Label that an Agent (`X-Cdeck-Author: agent`), a Task step, setting an Assessment, the copy of an Issue's labels or an Issue closing set never fires, and nor does a label added on GitHub, which cdeck does not read.
Adding a Label the Task already has fires only if an Agent, cdeck or the copy had set it: the Label then becomes yours (origin `user`, time now) and fires, which the Labels list offers as one action where a live Trigger names it.
If your own Label is there already, nothing happens; removing it and adding it again fires.

The firing is saved in the same transaction as the Label, so that a restart neither loses it nor doubles it: cdeck carries pending firings into Runs when it starts and after each Sync.
It then begins through the machinery Triggers had before: a firing on a Task with an unfinished Run, in Done, or whose Workflow can't be used on it, or whose Issue is closed, is dropped and not queued, leaving a note on the Task's Card until you dismiss it.
A firing on a Blocked Task is not dropped: its Run waits in the Queue for the blockers (`queued_for` `task_blocked`, ADR-0039), and a Follow-on Run on a Task that became Blocked waits the same way.
Several firings each get their own Run, Queued in the order the Labels were added.
Deleting or Dismissing a Task drops its waiting firings at once, with no note, also while cdeck is carrying them into Runs.

The Run holds the title and body as cdeck held them when you added the Label.
For a Linked Task the Issue is read as the Run begins: if its title or body differ, no Run begins and the Card's note says so (`issue_changed`).
If the Issue can't be read then, the firing waits for the next Sync or start, and taking the Label off before that takes it back (`label_gone`).
The Run leaves out Comments created or edited after the Label was added, and Notes written or edited after it.
It also holds as current a Note that was Superseded only after the Label was added, while one Superseded before it stays so, though its mark was changed since; each Note's Category is the one it has as the Run begins.
A firing whose Issue can't be read stays and is tried again at the next Sync or start.

In the file it is the top-level `trigger: {label: needs-triage}`, with `enabled: false` to switch it off; one per file, no other keys.

## Starting and ending a Run

- **Approval** is your Dispatch, your Take on of a Task in Intake or, for a Trigger, a Label you added yourself in cdeck (ADR-0013, ADR-0036, ADR-0082).
  A Take on is held to the text as a Dispatch is, and is recorded on the Run it begins, which a Retry keeps.
  It carries over after Triage only to a Track that [starts when taken on](tracks.md#start-when-taken-on) ([Take on](using.md#take-on-and-turn-down)).
  A Dispatched Run gets the Task's title, body, Notes (with each one's Category and Superseded mark) and, for a Linked Task, the Issue's visible Comments as you were shown them, is refused if they changed before cdeck read them (a Local Task's too: a request without the text is refused, as for a Linked one), and keeps that copy.
  A triggered Run gets the title and body as cdeck held them when you added the Label, and the Comments and Notes written before it (see [Triggers](#triggers-adr-0036-adr-0018)).
- In a Run, only an Issue step writes to GitHub, and only a comment, and a Sync follows it (ADR-0010, ADR-0036, ADR-0003).
  The other writes to GitHub are the draft Pull request that only you open, by hand (ADR-0020; see [Opening a Pull request](../worktrees.md#opening-a-pull-request)), and the merge, by your press or by a [Merge step](#merging-adr-0042) the Project allows.
- An Issue step's comment ends with a hidden marker naming its Run's id, the Step and the time the Run was created.
  A Step run again after a restart posts no comment if that marker is already on the Issue.
  The time keeps a deleted Run's comment from counting for a later Run given the same id.
- A Run is Queued, Running, At a Gate, At a Join, Asking, Completed, Failed or Cancelled.
  The first five are unfinished.
  An Asking Run waits as long as you leave it, survives a restart, and can be Cancelled.
  A failed Step fails the Run, with no "continue on error".
  Retry carries on a Failed or Cancelled Run from the Step where it ended, whoever cancelled it: an Agent step gets a new Attempt (after `verify_failed` only its [Verify commands run again](#retry-and-accept)), a Gate waits again and sends its Notification, and an Issue step is carried out again; a Cancelled Run that has begun Child Runs (other than a Parent Cancelled At its Join, which brings its Child Runs back: see Delegate), a Cancelled Child Run and a Run Cancelled at the Track change Gate can't be retried, and a Failed or Cancelled Run can be retried only while it is its Task's latest Run.
  Accept is offered only where a Step failed solely because branches or tags changed, and only while the Run is its Task's latest Run: after a later Run it is refused with `accept_not_offered`.
  Both are by hand and count as Approval.
  Nothing is retried automatically (ADR-0013, ADR-0015, `GLOSSARY.md`).
- cdeck notifies you when a Run reaches a Gate, each time it starts Asking, when it fails or is Cancelled by something other than you, when a Notify step runs, and once per Attempt when an Agent step comes near its Time limit ([Extending a running step's time](using.md#extending-a-running-steps-time)).
  A Task reaching Done counts as that, even when you moved it; deleting or Dismissing one does not.
  Following one opens that Run's page.
  The Notification for Asking names the Task and does not carry the questions.
- A Task reaching Done, or being deleted or Dismissed, Cancels its Run, whether you or Sync did it (a Merge step finishes its Task only once its Run has ended).
  A deleted or Dismissed Task's Runs and their logs are removed with it, except a log the supervisor is still writing.
  Gone with them, in the same transaction, are its waiting [Triggers](#triggers-adr-0036-adr-0018), its Trigger notes, the Workflow Drafts it wrote and the records of Tasks made by or as it.
  Kept: the record of an Agent still stopping (which goes on counting as running), on other Tasks' Runs the note of a dropped blocker and the id of a first blocking Run, and on other Tasks' Labels the id of the Run that set them.
  A Project with an unfinished Run, or a cancelled Agent step that is still stopping, can't be archived or have its working directory changed.
- **Queued on a Blocked Task** (ADR-0039, ADR-0040): a Run on a Task held by a blocker, open or Unmerged, is Queued with no Step reached, and a blocker reaching Done as `wontfix` Cancels it (see [Queued Runs](using.md#queued-runs)).
  Your own act asks first: removing or deleting a blocker, putting it in Done by a move, a Swap or a finish, or adding `wontfix` to it in Done, where that would start a Run past a blocker or Cancel Runs through `wontfix`, is refused with `queued_runs`, naming the Runs, until `runs_answered` holds every one of them ([ADR-0040's addendum](../adr/0040-a-waiting-run-needs-its-blockers-merged-not-only-done.md#addendum-your-own-act-asks-first)).
  An Agent is refused outright, with `agent_forbidden`, whatever it answers, and so is every `cdeck task` command that would do it; there is no flag to override it.
  The normal path frees Runs without asking: a Pull request merged, a Combine, a merge without one, and a plain finish of a Task with no branch of its own or whose work is merged; an Agent's plain finish is never refused, and holds the Runs while its work is Unmerged.
  A Sync that closes an Issue as not planned still Cancels the Runs waiting for it.

## Agent steps

- The interface, record and supervisor are ADR-0019.
  Containment, the profile and what a step may reach are ADR-0013.
  Waiting for a Session or the cap, which Worktree a step uses and the cap itself are ADR-0012; waiting for the Plan limits is ADR-0017.
  Survival of restarts and storage are ADR-0015.
- Cost, tokens and Plan limit readings per attempt, the optional hold and Stopped by Plan limit are ADR-0017.
- Queued steps start by Priority, highest first, and oldest Run first within one, across all Projects ([ADR-0087](../adr/0087-a-tasks-priority-comes-from-its-track-and-orders-the-queue.md), [Priority](tracks.md#priority)).
  A Run that was just Dispatched, begun by a Trigger, Answered, Retried or Accepted leaves as many free places as there are Queued Runs ahead of it that compete for them, and starts at once only if one is left over.
  One ahead counts only if it could start after those before it.
  The observer's look, admission and the queue position take the order from one place (`workflows/queue_order.py`).
  With no such Run ahead and nothing else to wait for, its step starts at once, except that a step still needing a Worktree after a Gate's Answer, carrying on without an Answer, a Retry or an Accept stays Queued until the next look.
  A Run going straight on by itself to its next Agent step passes the Queued Runs of its own Priority or lower, and only if that step counts under the same limit as the step it just finished (changing files, read-only, or local; Condition and Notify steps between don't matter).
  A Queued Run of higher Priority that competes with it for the place still goes first: the Run becomes Queued, waiting for the limit as any other, and from then on passes none. A running step is never stopped.
  The Verify rounds of a step and the Agents of Merge and Combine steps never go straight on: they leave places for all Runs ahead of them, the older ones of their own Priority among them.
  A Queued Run holds back one behind it only where they compete: the same Project and the same limit, the ceiling, or both local.
  A Queued Run that cannot start for a reason of its own holds up no other ([Queued Runs](using.md#queued-runs)).
- Cancel marks the Run, its Step and its Attempt Cancelled at once, while the supervisor may still be ending the Agent.
  Until the supervisor has gone, also across a restart of cdeck, the step counts as running (ADR-0011, ADR-0012):
  - opening a Session on the Task, Resume included, and removing its Worktree are refused, saying that the cancelled step is still stopping;
  - opening a Pull request for the Task is refused too (ADR-0020), while one already open is still linked;
  - the step keeps its place under the limit of its own kind (a step that changed files under the Agent step limit, a read-only one under the Read-only step limit, a local one under the cap on local Attempts; the kind is kept in a `changes_files` column, true for rows from before it was kept);
  - a new Run on the Task, by Dispatch, Retry or Trigger, is accepted but stays Queued, waiting for the step to stop even where the cap has room, and starts by itself;
  - the Worktree of a Task in Done is removed once the step has stopped, if the Task is still in Done and the usual rules allow it;
  - a Task without a Worktree can be deleted or Dismissed at once, its Agent still counting under the cap; with a Worktree that is refused;
  - the Project can't be archived or have its working directory changed.

  The cancelled Run's Card and Run page have no state or marker of their own for this, and nothing frees the Task sooner.
- A cancelled Attempt's cost appears once its step has stopped, if the Agent reported one, as do its turns, duration, tokens and Plan limit readings, which count for the Plan limit hold like any other.
  Nothing else about the Attempt or the Run changes then (ADR-0017, ADR-0019).
- The model an Agent step runs with is the first of these that is set:
  1. the model chosen for the Run at Dispatch, if it was chosen for this step's Agent and the step doesn't [keep its model](#keeping-a-steps-model-adr-0078).
     The Run records that Agent with the model (Runs from before it was recorded are Claude Code's), keeps both for a Retry, and passes both on unchanged to the Child Runs a Delegate step begins and to the follow-on Run after a Track change;
  2. the step's own `model:`;
  3. the Default model of the step's Agent, unless the Agent no longer offers it;
  4. none, so the step is given no `--model` and the Agent picks its own.

  A model chosen at Dispatch therefore beats the `model:` of the steps of its Agent that don't keep their model, and only theirs: the steps of another Agent take their own `model:`, then their Agent's Default model (a Codex model never reaches a Claude Code step, nor a Claude model a Codex step).
  The Dispatch request names the model's Agent (`model_agent`, Claude Code where left out), and Dispatch refuses a model that Agent doesn't offer (`unknown_model`) and begins no Run.
  A model carried over to a follow-on or Child Run is not checked again: one its Agent no longer offers is passed on as it is, and fails that Attempt with the Agent's own error.
  Each Agent has its own models and Default model ([ADR-0033](../adr/0033-each-agent-offers-its-own-models.md)).
  A Codex step takes, in order, the model chosen at Dispatch for Codex (unless it keeps its model), its own `model:`, then Codex's Default model if Codex still lists it, else none, which leaves it to Codex.
  A Codex step's `model:` is passed on as written and is not checked against Codex's list when the file loads: an id Codex rejects fails that Attempt with Codex's own error.
  A triggered Run has no chosen model.
  The Handoff note's model and the skill listing are not affected.
- A Model step that names no Backend is carried out as an Agent step is: Claude Code headless under the supervisor, with an Attempt record (ADR-0019) that the Run page and inspector show alike.
  It is given no tool (`--tools ""`) and starts in an empty directory, so it needs no Worktree and never changes files.
  It takes a place under the Read-only step limit and is held by the Plan limits like an Agent step, takes the model by the order above, and is not offered Steering.
- **Checks after a step that changes files (ADR-0013).**
  cdeck compares every branch and tag, and the Agent configuration below the top of the step's directory (`.mcp.json` and everything in a `.claude`, `.codex` or `.agents` folder), with what they were as the step began.
  Nested configuration that is new, changed or gone fails the Step as `nested_configuration_changed`.
  Folders git ignores under the ignore rules in force when the step began are left out and not walked, so a `.venv` or `node_modules` made by an install is not a change.
  Never left out: a folder named `.claude`, `.codex` or `.agents` or a `.mcp.json`, however it is ignored, and a folder that held configuration git tracked at the start.
  If the step only added ignore-rules files, as a tool does with the `.gitignore` in its cache folder, the older files still leave folders out, but a folder decided by an added file's pattern, or matched by no pattern itself, is checked.
  If the step changed or removed any ignore-rules file, nothing is left out.
  Either way a step can't hide a planted folder by ignoring it.
  Those files are the repository's `info/exclude` and every `.gitignore` except those in a folder that the rules of the folders above it ignore (a `.gitignore` that ignores itself counts, a file that can't be read counts as its own state).
  An Attempt made before cdeck kept the rules is checked in full.
  If git can't be read the Step fails as `checks_unavailable`.
  Of the branches and tags other than the Task's own branch, a change fails the Step as `refs_changed` only where work could be lost or the step's own commits landed elsewhere ([ADR-0035](../adr/0035-agent-steps-run-in-parallel-and-conflicts-are-shown-not-prevented.md#amendment-the-branch-check-looks-for-lost-work)):
  - **Passes:** a new branch or tag; a branch that only gained commits, whoever owns it; a deleted branch whose commit is still on a local branch.
  - **Passes if busy:** a rewritten branch (the new tip doesn't contain the old) that is the `worktree_branch` of another Task in the same Project that was busy during the Attempt.
  - **Fails:** any other rewritten branch, the default branch included; a deleted branch whose commit is on no local branch; a moved or deleted tag.
  - **Fails, whatever the above says:** an existing branch that gained commits the step added to the Task's branch, in this Attempt or an earlier one, and that were on no branch before, unless those are on the default branch of `origin` as the repository has it noted (`refs/remotes/origin/HEAD`; `origin` is not asked).
  - The moves of a branch that a Combine step made itself, a put-back included, pass (ADR-0038), and the moves between and after them are judged by these rules.
  - What git can't answer counts as a failure. Only the changes that fail the Step are listed on it; the others are shown nowhere.

  A Task was busy if an Attempt of it overlapped this one in time, a Combine step of it was carried out in that time, or it had a live Session or a cancelled step still stopping as this Attempt began or as it ended.
  cdeck keeps no history of Sessions, so the ids of the Project's other Tasks with a live Session or a stopping step are stored on each checked Attempt as it begins (an older Attempt knows none).
  If live Sessions can't be read, none are known, and that never fails the Step.
  Accept is unchanged.
- **A step's private directory (ADR-0019).**
  The supervisor makes a temporary directory for each Attempt, `cdeck-step-*` in the system temporary directory (normally `/tmp`), and writes its path in the Attempt's `status.json` as `temporary_directory` before anything else is set up.
  - It is there and not in cdeck's data directory because a socket's path has a low length limit, so the path must be short, and because commands may not read the rest of `/tmp`, so what is in it is the step's alone.
  - The supervisor removes it as the step ends, or fails to be set up, before it writes the outcome.
  - If the supervisor was killed cdeck removes it: when it finds the Attempt interrupted, when a cancelled step has stopped, when the Task's Runs are deleted, and once at startup, for every Attempt record on disk.
    The Agent may outlive its supervisor for a while and write there as it is removed, so what could not be removed whole is tried again at each look, up to 100 times.
    An Attempt from before cdeck recorded the path names none, so a directory left by one is yours to remove, or goes at a reboot.
  - It is never removed while its supervisor lives, and cdeck removes only a directory that an Attempt record of its own names, never one found by looking in `/tmp`, which other programs, even another cdeck, share.

#### A step's memory (ADR-0083)

- Each Attempt, and each run of an Attempt's Verify commands, runs in a systemd scope of its own, `cdeck-step-ID.scope`, in your user manager, apart from cdeck and from every other step.
  The supervisor moves itself there before it starts anything, and writes the scope's name and the limit in `status.json` (`verify-status.json` for Verify commands) as `scope` and `memory_limit`.
- The scope may use as much memory as [the setting](../sessions.md#memory-per-step) says, 8 GB by default, and no swap.
  The limit is for all processes the step starts together.
  They are in the group `work` of the scope, which has the limit; the supervisor is in the group `supervisor` beside it, so that it outlives them and can say what happened, and the whole scope may use 256 MB more.
  It is in the Attempt's request (`memory_limit`, in bytes, null if turned off), so a change applies to Attempts that start afterwards.
  Verify commands have the limit of their Attempt, except when a Retry or an Accept runs them again, which takes the present setting.
- If a process of the scope is killed for lack of memory, by the scope's limit or because the whole machine had none left, the Step fails as `out_of_memory`, even if the Agent itself went on.
  The message says which of the two it was, and where the setting is.
  A Cancel made before that wins.
  No Attempt follows by itself: no Verify round, and no fallback to another Agent or to Claude.
- If the supervisor was the process killed, cdeck asks systemd why the scope ended, and the Step fails the same way.
  What the Agent had used until then is not known in that case.
- When a step ends, whatever it ended by, everything left in its scope is killed, also a process that made a session of its own.
  If its supervisor was killed, cdeck ends the scope, at the same times as it removes the private directory.
  Where systemd doesn't answer then, cdeck tries again at later looks, up to 100 times and again when it next starts; a Step that fails meanwhile doesn't say that memory was the cause.
  The record of a deleted Task's Attempt stays until its scope is closed.
- Without a systemd user manager that can limit memory (another init, a container, macOS, no user bus), a step runs as it would have without all this, with no limit, and Settings says so.
  A scope that can't be made never fails a step. If that happens where it normally works, the Attempt's log has a line about it.
- systemd before 253 limits the memory too, but doesn't keep why a scope ended: a step whose supervisor was killed fails there as `interrupted`.

#### The Sandbox around the whole Agent process (ADR-0057)

- A Claude Code step and a Codex step run whole in cdeck's Sandbox: the supervisor puts `srt` before the Agent's command, so the Agent's own file tools, as well as its shell commands, reach only what the step's Grants give.
  A Model step runs no program of the Run and stays outside.
- The Sandbox gets the step's reach, as a Verify command does (the Worktree writable only if the step changes files, the shared `.git`, the Task's files read only, `read` paths, `domains`, `unix_sockets`), plus what the Agent's own process needs, which no Grant can name and Verify commands and MCP servers never get.
  For Claude Code that is its program's directory, its settings file read only, `~/.claude` writable (its login and state), `api.anthropic.com` and `*.anthropic.com`, `platform.claude.com`, where it renews its login, its own sandbox's Unix socket and a private temporary directory (`TMPDIR` and `CLAUDE_CODE_TMPDIR`, set after `srt`, which overwrites them).
  On Linux, `CLAUDE_CONFIG_DIR`, set the same way, names `~/.claude`, so a step keeps its state in `~/.claude/.claude.json`, which all steps share, and not in your `~/.claude.json`.
  No single file that another program may replace is mounted writable: Claude Code saves its state by renaming a new file over the old one, which leaves the mount on a deleted file, and its sandbox then can't start any command of the step.
  A directory finds the new file by name.
  Elsewhere there are no such mounts, and `~/.claude.json` stays writable where it is.
  For Codex it is its package (which holds the `vendor` directory its own sandbox runs), the directory it is started from, where npm usually has Node beside it, the directories of the `node` on cdeck's `PATH` and of the real one behind it, `~/.codex` (or `$CODEX_HOME`) writable, the one file of the Attempt's directory it writes its last message to, `chatgpt.com` and `api.openai.com`, `auth.openai.com`, where it renews its login, and a private temporary directory (`TMPDIR`).
  Codex needs no Unix socket.
  The adapter declares them in its `needs` function (see the supervisor's contract in [ADR-0019](../adr/0019-agent-steps-run-through-a-supervisor-and-an-adapter.md)); its builder turns no Grant into a boundary, bar `unix_sockets` (next).
- Claude Code's own sandbox stays on inside, with one fixed profile that names no Grant but `unix_sockets`: it hides `~/.claude`, `~/.claude.json` and `~/.codex` from the step's shell commands, so a command can't read the login, it lets the commands write the step's `cache` directory (`XDG_CACHE_HOME`), a path the adapter fixes, as well as where Claude Code's own defaults allow, it lets all network through to the Sandbox, whose allowlist alone decides, and it allows Unix sockets only when the step's Grants give `unix_sockets` (the Sandbox is always open to them for Claude Code, so this layer's filter is the one that refuses them otherwise).
  That needs the outer Sandbox to allow nested user namespaces, and for Claude Code all Unix sockets, which turns off `srt`'s namespace filter (and its Unix-socket filter for the Claude Code process itself).
  The user accepted this weaker outer layer (ADR-0057, Consequences); the protected configuration paths hold against the Agent's tools and against commands that don't try to evade them, not against a hostile one.
- **A command of a Claude Code step reaches a granted container `IP:port` only if it narrows `NO_PROXY` itself** (`NO_PROXY=localhost,127.0.0.1 curl http://172.18.0.5:8080`).
  Claude Code's own sandbox sets the full `NO_PROXY`, private ranges included, for its commands, and cdeck can't override it.
  A Codex step's commands inherit the narrowed `NO_PROXY` and need not.
  Verify commands and MCP servers don't have to: cdeck narrows it for them.
- `web_tools` stays the Agent's tool, and the Sandbox's network is still the Grants' `domains`: Claude Code's WebFetch reaches a domain only if the step grants it.
- A step that fails because the Agent's login did not work fails as `login_failed`, with the Agent's own message after cdeck's text.
  cdeck doesn't try again by itself, and no [`fallback`](#fall-back-at-a-plan-limit-adr-0081) starts.
  Claude Code marks such a failure in its stream (`error: "authentication_failed"` on the last message of the turn that failed, or `api_error_type: "authentication_error"` on its result).
  Codex gives only words, so cdeck looks for them in the error its stream ended with, and for "Not logged in" on standard error where the stream is empty.
  A login error the Agent recovered from fails nothing.
- A Sandbox that can't start fails the step as `sandbox_unavailable`, naming what is missing (`srt` not on cdeck's `PATH`, a `bwrap` that can't make a namespace, a missing `rg`); the Agent is never run without it.
  A `node` on cdeck's `PATH` that can't be run, or can't say within 10 seconds where the real program is (`process.execPath`), fails it the same way: the message names its path and what it printed, and says to put a real `node` on cdeck's `PATH`.
  So does an `srt` that ends with an error before the Agent in it starts and prints nothing on standard output, whatever its error says: the Sandbox notes its start in a file of the step's private temporary directory. An Agent that did start and then failed is `error_result`, unless its failure has a reason of its own.
  A server that can't be contained or isn't connected is `mcp_unavailable` instead, and so is anything above that is found while a step's servers are wrapped, which comes first: the message is the same, after the server's name.
  Nothing is checked at Dispatch.
  `srt` exits 0 for a child ended by SIGINT or SIGTERM, so the outcome is judged from the Agent's record, not its exit code.

#### The Task's files

- An Agent step may read the files kept for its Run's own Task, however they were [sent](../terminal.md#other-files), and no other Task's (ADR-0041).
  No Grant is needed, and none may name them.
  cdeck looks for the Task's directory at each launch and opens it if there is one, whatever the Task's body says.
  No step may write there, even one that changes files.
- In Claude Code both shell commands and the file tools can read them, and a `CLAUDE.md` among them is not loaded as instructions.
  In Codex the directory is a `read` entry of the profile.
- A Model step has no tools, so of an attached file it sees only the path in the Task's text.

#### Codex Agent steps (ADR-0030)

- A step with `agent: codex` runs `codex exec --json` under the same supervisor and record as any Agent step.
  The prompt goes in on standard input, and a skill is invoked as `$name`.
  The step's `output:` schema is passed with `--output-schema`, and the step succeeded when Codex finished its turn with its last message as that object.
  Every Codex failure exits with 1, so the exit code decides nothing.
- Codex has no tool list.
  The step runs whole in [cdeck's Sandbox](#the-sandbox-around-the-whole-agent-process-adr-0057), which holds what the Grants give.
  Codex's own sandbox stays on inside it, with one permission profile that names no Grant, passed as `-c` overrides (never `-s`, which would replace it), with approvals `never`, no user configuration, rules or hooks, and web search off:
  - Everything is readable that the Sandbox lets the step see (`/` is a `read` entry), less `~/.codex`, `$CODEX_HOME` and `$XDG_RUNTIME_DIR`, which are named out of reach where they exist: a command can't open the login (the open gives `Permission denied`). A `read` Grant inside the Codex home is therefore not readable by a Codex step's commands.
  - The step's directory is writable if the step `changes_files`, otherwise only readable; so is the repository's `.git`, and for a Worktree its shared `.git` and its own entry under `.git/worktrees`, which Git needs to commit.
    `.codex/` and `.agents/` at the top of the directory stay read-only even where they don't exist yet.
  - A private temporary directory (`TMPDIR`, Codex's `:tmpdir`) is writable, and removed when the step ends.
  - The network is on, with no proxy and no domain of Codex's own, so that a command goes through the Sandbox's proxy and the Sandbox's `domains` alone decide what it reaches.
    A granted public domain answers; another is refused.
    A granted container `IP:port` is reached by a plain `curl`, with no `NO_PROXY` of the command's own (cdeck narrows it), and another port at that address is refused.
    Codex's own proxy (`network_proxy`) is not used: with `domains` of `*` it refused a private address and got no answer for a public host.
  - The environment holds only `HOME`, `USER`, `LANG`, `PATH`, `TMPDIR`, `XDG_CACHE_HOME` (a `cache` directory in `TMPDIR`), `npm_config_cache` (in that directory), the variables of the step's `caches` and `CODEX_HOME` where you set it: no `TMUX`, API key or token.
- The profile covers the patch tool as well as shell commands.
  A patch the sandbox refuses is not in the stream, so it is read from Codex's conversation file (`~/.codex/sessions/**/rollout-*-<id>.jsonl`, which a step keeps) and shown as a permission denial; it fails nothing.
- Codex makes its own conversation id and reports it first thing in the stream.
  The Attempt has it from the moment the step ends; a step that dies before it has no conversation, so [Resume](using.md) is not offered, and a Retry begins a new one.
- Codex reports tokens and no cost: the cost of a Codex step shows as not reported, never $0, and its turns too.
- **Token limit.**
  A Codex step has `limits.tokens` (2,000,000 where the file gives none) in place of a spend limit.
  The supervisor reads the running total from Codex's conversation file twice a second (the last `token_count` record, its `total_token_usage.total_tokens`, which counts cached input) and, once it passes the limit, ends the step in stages (SIGINT, then SIGTERM, then SIGKILL) as it does at the time limit.
  The Attempt is Failed with the reason `token_limit`.
  Codex records a total only after each model call, so a step overshoots by up to one call.
  The Run page shows the tokens used beside the limit ("12,345 of 2,000,000 tokens"), live while the Attempt runs, and its cost as "cost not reported".
  Cancel and the time limit end a Codex step the same way: SIGINT first (Codex interrupts its turn and exits 1, printing no usage), then SIGTERM, then SIGKILL.
  The tokens of such a step, and of a cancelled one once it has stopped, come from the conversation file (`tokens_used`), as does its conversation id, which the cancelled Attempt keeps.
  **Retry** takes `limits.tokens` for a Codex step and refuses `usd` and `turns` (and `tokens` for a Claude Code step) with a 422 `limit_not_taken`.
  The reader of those totals, `token_totals` in `agents/codex/stepping.py`, reads only the end of the file.
- The step's Grants reach it through cdeck's Sandbox, not through Codex's profile, which they don't change:
  - `domains` and `read` paths are the Sandbox's, for the Agent's process and so for its commands.
    `~/.codex`, `auth.json` and your conversations can't be granted; `~/.codex/skills` and `~/.codex/plugins/cache` can be read by the process, while the profile above keeps them from its commands.
  - `web_tools` turns on Codex's web search (`web_search="live"`), which is otherwise off; it opens no network of the step's own.
  - `command_minutes` has no Codex counterpart, so a Codex step's Grants may not give it (the Workflow file is unusable, naming the Grant); the step's `minutes` limit still ends it.
    `unix_sockets` is refused in a Codex step's Grants too, as its sandbox blocks every socket.
- **Skill check.**
  Codex takes an unknown `$name` for text and would spend on it, so before launching a step with a `skill:` cdeck lists Codex's skills for the step's directory (a one-shot `codex app-server`, which sends no prompt) and fails the step as `unknown_skill` ("There is no skill 'name'.") without launching `codex exec`.
  A skill given by its bare name matches a plugin's `plugin:skill` as it does for Claude Code; one given with its plugin must match in full.
  If the list can't be had the step is launched without the check.
  A step's adapter declares this with `checks_skill_before_launch`; Claude Code's does not, as its `init` event shows an unknown skill at once.
- **Stopped by Plan limit.**
  A Codex step whose turn did not complete is Stopped by Plan limit, as a Claude Code one is (no reason; the Attempt records when the limit resets), when the last `token_count` of its conversation file has `rate_limit_reached_type` set, or an `error` or `turn.failed` message it printed names a Plan limit (in Codex's words, a "usage limit").
  Output that only mentions a limit is not one, and a completed turn is a success whatever the reading says.
  The reset time is that of the window the type names, else the fullest window, from the same reading (`resets_at`, epoch seconds); with no reading there is none.
  The readings the Attempt records, which hold the next Codex step, are those of ADR-0017 per Agent.
  These shapes come from the prototype; as ADR-0017 says of Claude Code, the first real hit confirms them, and none is provoked.
  A step with a [`fallback`](#fall-back-at-a-plan-limit-adr-0081) goes on with the second Agent.
- Not yet built, so a Codex step ignores it: Steering.
- Containment was checked against Codex CLI 0.174.0 and `srt` 0.0.84 on Linux by a real `codex exec` in the Sandbox with one tiny prompt (a heavy test): a command it ran couldn't read the login, and could read what the Sandbox let it.

#### Context for Model steps

A Model step has no tools (ADR-0028), so cdeck can fill what it should know of the Project into its text with four plain references (ADR-0032).
They are valid wherever `{{ issue }}` and `{{ task.title }}` are, have no dot and so never clash with a `<step>.<field>`, and work on a Local Task, like `{{ task }}`.
They are rendered when the Step's text is rendered, not when the Run is created, and a value is worked out only if the text names it.
All come from local data: cdeck's database and `git` on the Project's working directory.
None calls GitHub or the network, and none can fail a Step.

- `{{ open_issues }}`: the Project's other open Issues as Sync last saw them, one per line as `#356 Title [label1, label2]` (no brackets without labels), by number.
  The Run's own Issue and Task are left out.
  After 200 lines, a last line `and N more`.
  With none: `(no other open Issues)`.
- `{{ files }}`: the paths `git ls-files` lists, one per line, 300 at most, then `and N more`.
  Where git fails (not a repository, or a timeout): `(no files: <reason>)`.
- `{{ commits }}`: the last 20 commits at the working directory's HEAD, each as short hash and subject.
  Failures read `(no commits: <reason>)`.
- `{{ glossary }}`: `GLOSSARY.md` at the working directory's root, cut after 8000 characters with a final `[… cut, N more characters]`.
  Without the file: `(no GLOSSARY.md)`.

The values make the prompt longer; one too long for the Backend's context fails as `prompt_too_long` and falls back to Claude as below.
These values are sent only to the Backend or to Claude.

#### Parallel work

`{{ parallel_work }}` tells a Step which files other unfinished Tasks of the Project have changed (ADR-0068), so that a plan can name an overlap and an edit to a shared file can stay small.
It is a plain reference like those above: valid in the prompts of Agent steps and Model steps, on Local Tasks too, rendered as the Step's text is and worked out only if named.
It holds nothing back: no Run waits for another (ADR-0035).

It lists the Project's other Tasks that are not in Done and whose branch holds commits the default branch lacks, whether a Run or a Session made them.
A Child Run sees its siblings.
A branch that the Task's own branch already contains, such as that of a blocker it is stacked on, is left out.
The files are those the branch changes since it parted from the default branch; uncommitted work is not read.
Nothing is fetched: the default branch is that of `origin` as the repository knows it, and without an `origin` the branch of the main checkout.

One line for each Task, by number: `T-12 Title: a.py, b.py`.
At most 30 Tasks and 40 files each, then `and N more`.
With none: `(no parallel work)`.
It never fails a Step: a branch git can't read has `(files unknown)`, and a branch that is gone is left out.
A branch whose commits change no file in the end has `(no files changed)`.

Two Runs begun together don't see each other, as neither branch holds anything yet.
The shipped Workflows name it in their planning prompts and in the prompts of the steps that change files.

#### Open Tasks

`{{ open_tasks }}` lists the Project's other Tasks that are not in Done, Linked or Local, so that a review can say which of them already covers a finding.
It is a plain reference like those above, valid in the prompts of Agent steps and Model steps.
One line for each, by number, as `T-12 Title`.
The Run's own Task is left out.
After 200 lines, a last line `and N more`.
With none: `(no other open Tasks)`.

#### The other Tasks (ADR-0089)

Two references let an Agent step tell that another Task asks for the same, or that the work is done, and which blockers the Task has.
Both may stand only in the `prompt` of an Agent step, and each is worked out only if that prompt names it.

`{{ blocked_by }}` is the Task's open blockers, one `T-12 Title` to a line, in the order they were added.
With none: `(no open blockers)`.

`{{ tasks_folder }}` is the path of a folder with one file, `T-12.md`, for each other Task of the Project.
It is never the Run's own Task, nor a Task of another Project.
A Task is there if it is not in Done, has `wontfix`, or was finished in the last 90 days.
There are at most 2,000 files: the Tasks not in Done first, by number from the newest, then the finished ones, the latest finished first.

A file holds the number and title, `state`, the body and the Notes that are not Superseded, and no Comments:

```text
T-12: Export as CSV

state: open

The body.

Note 241 (brief) by an Agent:
The Note.
```

The `state` is `open`, `intake` (also a Task below one in Intake), `done` or `wontfix` (in Done with that Label).
A Task made of an Issue and never taken on has only its number, title and `state`, whatever its Column and also once it is Unlinked: a stranger wrote the rest, and it must not steer how your own Task is assessed.

The folder is made for the Attempt in its private temporary directory, and removed with it.
Both Agents may read it, through both layers of the Sandbox, and write nothing in it. It needs no Grant.
A Verify round is told what failed, not the step's prompt, and gets no folder.

#### Your words

`{{ your_words }}` holds everything you said in this Run, so that a later Step that judges or fixes goes by it (ADR-0076).
It is a plain reference like those above, valid only in the `prompt` of an Agent step or a Model step, and worked out only if named.
It is gathered as the Carry-over Note is, and in the order of time:

- each question a Step asked you, with your Answer: `Asked (step plan): …` and `Answered: …`;
- each note you wrote at a Gate: `Note at Gate ok (go): …`;
- each Steering message, delivered or not: `Steering (step build): …`.

The questions, Answers and Steering messages of the Step it is rendered for are left out, as its prompt has them already.
Those of the same step in earlier Passes of a Repeat are in it.

- A Parent Run also has what you said in each Child Run, each entry under `In Child Task T-12 Title:`.
- A Child Run also has your note at the Gate that approved it, and nothing else from its Parent Run.
- What you said in an earlier Run is not in it.

With nothing said: `(nothing)`.
The limit is 20,000 characters.
Over it, the longest questions are cut, each ending with `[… cut, N more characters]`.
What you wrote is never cut, even if it alone is longer, and no model shortens anything.

The prompts cdeck writes itself hold the same text: those for [Verify rounds](#verify-rounds), for an Agent that fixes failed checks (`fix_checks:`) and for one that resolves a Conflict.

#### Model steps on a local Backend

- The Attempt is one `POST` to the Backend's Ollama `/api/chat`: no tools, the step's `output:` schema as `format`, `temperature` 0, `num_ctx` the Backend's context size, and the Backend's model.
  The model chosen at Dispatch, and the step's own `model:`, never apply: the Backend's model always does.
- It runs under the supervisor as any Attempt does (ADR-0019): detached, so it survives a cdeck restart, ended by Cancel, held to the time limit (30 minutes by default) and recorded in the Attempt's directory.
- Before the call, the prompt and schema are estimated at about 3 characters per token.
  If that plus room for the answer (1024 tokens) is more than the context size, the Attempt fails as `prompt_too_long` and the Backend is not called, since Ollama would trim an overlong prompt without saying so.
- Failure reasons: `backend_not_answering` (not reached, an error status, or a reply that isn't a chat reply), `time_limit`, `output_not_matching_schema` and `prompt_too_long`.
  `backend_not_set` is the Backend having been removed from Settings since Dispatch: no Attempt begins, so the Step fails and there is no fallback.
  Of the others, see [Fall back to Claude](#fall-back-to-claude).
- Local Attempts have their own cap (Settings, Backends; 1 by default), separate from the Agent step limit, Read-only step limit and ceiling, so a local Attempt never waits for a Claude one or the other way round.
  They are not held by the Plan limits.
- The Attempt records its Backend and model, shows its cost as "none (local)" and not unknown, records no Plan readings, and is offered no Resume or Steering: it has no conversation.

##### Fall back at a Plan limit (ADR-0081)

An Agent step may name `fallback: { agent, model, thinking, limits }`, where `agent` is required.
An Attempt of it that is Stopped by Plan limit is followed by exactly one more Attempt of the same Step, with that Agent.
The `resolve`, `fix_checks` and `verify` blocks take no `fallback`.

- The file check refuses a `fallback` whose `agent` is the step's own (a Plan limit belongs to an Agent), a limit that Agent doesn't take, a Grant of the step it can't be given (`unix_sockets` or `command_minutes` for Codex), an unknown key, and `fallback` on any other kind of step.
- The Attempt has the same prompt, skill, Grants, MCP servers and output schema. The `model`, `thinking` and `limits` are those of `fallback` and never the step's own. Where `model` is left out, the Agent's Default model applies, else its own; where `thinking` is, the Agent's own default. Limits left out are that Agent's defaults. A model chosen at Dispatch never reaches it, and a `verify.model` doesn't either.
- Its note says that the Attempt on the first Agent was stopped, and when the limit resets if known. It is not in the prompt.
- It waits like any Attempt: for the caps, and for the Plan limit hold of its own Agent.
- Only a reached Plan limit starts it: no other failure does, a missing or logged-out Agent included, and neither does cdeck's own hold. A real hit that cdeck doesn't recognise fails the step.
- Nor does it start where the checks after the stopped Attempt found something (branches or tags changed, Agent configuration changed, or they could not be made): a new Attempt would take that state as it is. The Step fails as Stopped by Plan limit, with what was found.
- If it fails, the Step fails. There is no second fallback.
- Every other Attempt of the Step, a Retry, an Answer or a Verify round, starts with the step's own Agent, and may fall back again. A Verify round that was stopped is made by the fallback Agent, under the same number. A Retry starts from the file's limits where the last Attempt was a fallback's.

##### Fall back to Claude

- An Attempt on a local Backend that fails as `backend_not_answering`, `time_limit`, `output_not_matching_schema` or `prompt_too_long` is followed by exactly one more Attempt of the same Step, on Claude, as a Model step on Claude is carried out (ADR-0028).
  It has the same prompt and output schema.
  Its Attempt has a note saying why the local one failed, which the Run page shows with the Attempt's Backend (none, for Claude) and model.
  The note is not in the prompt.
- Its model is the one chosen at Dispatch if that is a Claude Code model and the Step doesn't [keep its model](#keeping-a-steps-model-adr-0078), else the Step's `model:`, else `haiku`: not the Default model, and never the Backend's.
- It is an Attempt on Claude in every other way: it counts against the Read-only step limit and ceiling, is held by the Plan limits, and waits in the ordinary Queue, so the Run is Queued meanwhile and the failed local Attempt is not retried.
- A fallback that fails fails the Step, as its own reason says.
  There is no second fallback and no return to the Backend.
  Cancel during either Attempt ends the Run as usual.
- Retry of the Step starts a new Attempt on its own Backend again, and a failure of that is followed by a fallback again.
- A step has no Session state and leaves the Handoff note alone.
  You can Resume its conversation in a Session only after its Run has ended, after a confirmation (ADR-0011, ADR-0013).

## Screens

- **Dispatch:** `▷ Run` on the Card begins the Workflow of the Task's Track, the first of the Project's Tracks that matches its Assessment (the Project's Triage pick while untriaged), through `POST /tasks/{id}/track-run`, and is refused with a reason, with no fallback, for a Workflow of `human` or an empty or unusable one.
  **Run another Workflow**, in the Card's **⋯** menu, lists the Workflows for the Task's Project, and an unusable one stays, disabled, with its reason.
  Either opens a sheet of the Step outline and, the text you approve, Notes included, then **Dispatch**.
  `POST /tasks/{id}/runs` Dispatches any Workflow by hand, unchanged.
- **Run page** (`/runs/<id>`): a page of its own, full screen on a phone.
  Header with the Task, Workflow and Run state, Cancel Run (after a confirmation) and a picker of earlier Runs.
  A timeline in order, a Condition as "took *branch*", Steps not reached hidden unless asked for.
  An Agent step has a fold per attempt with time and spend against its limits, the read-only log and the reason it failed, and for an attempt that asked, its questions and your Answer.
  A notice to review the code of a Run that reached a file-changing Step like a stranger's pull request, with **Merge** (ADR-0020, ADR-0042).
  Each Attempt can be Resumed in a Session once the Run has ended.
- **Pinned at the bottom** is what needs you: a Gate (a sheet, evidence first: what the Run wants, then what each Answer will do, then the evidence, folded by default, then the Answers and the optional note, which stay at the bottom; a warning that is not blocking if the Issue changed).
  What each Answer will do is `gate.effects` of `GET /runs/{id}`, one entry for each answer, in order, each with the answer's name and its effect, which is cdeck's own words where it knows, else the file's `does`, else none.
  cdeck derives it at a Delegate step's `approved_by` Gate (how many Child Tasks it creates, the child Workflow, that the Child Runs go one at a time or up to N at a time, N being the Agent step limit or the ceiling if lower, and how many build on an earlier one as a stack; for the answers of a Condition on the Gate that lead to the Delegate step, or every answer where none does) at the Gate cdeck adds for a Track change (`go`: saves the new Assessment, changes the Track from the old to the new and begins the Workflow picked for it; `no`: the Assessment and the Track stay) and at the Gate it adds after an Agent resolved Conflicts (`go` keeps the merges, `no` puts the branch back).
  At any Gate with a [Guard](#guards-adr-0063), the effect of an answer the Guard stops is the file's `does`, else `Ends the Run here.`, never what a Delegate step would do.
  The Gate also carries the Task's Track, the Workflow's name and its number of Gates, shown in the evidence.
  Or it is an Asking Run (the questions as plain text, a box for your Answer, **Answer**, **Go with recommended** and **Carry on without answering**, and the same Issue warning), or Failed or Cancelled (the reason, **Retry from** with limits to raise, and, for a Failed Run, **Accept** with each ref's old and new value).
  The reason a Cancelled Run gives is who cancelled it.
- **Card:** one line that begins with the Run's state: tinted amber At a Gate or, reading "Has questions", Asking, tinted rose when Failed, "Running" and the Step's name while Running, "Queued", the Step's name and what it waits for while Queued (and **At a Join** while it waits for its Child Runs), a quiet "Last Run" line otherwise.
  **Header:** **Desk**, with the number of items that need you.
  **Workflows** is beside it (a bottom tab on a phone).
- **Workflows page:** tabs for **Runs** (one Project's, grouped At a Gate, Has questions (Asking), At a Join, Running, Queued and the 20 finished ones begun most recently), **Queue** (one Project's Queued Runs, by Priority and then age, which is the [order they start in](using.md#queued-runs)) and **Workflows** (every file, [grouped by Project](using.md#the-workflows-tab), with its error and its Trigger as Live, Disabled or Clashing; each opens, whatever Project it names, as a [Step tree](using.md#the-step-tree), where Steps can be [added, moved and deleted](using.md#adding-moving-and-deleting-steps) and [edited](using.md#editing-a-step), as can the [settings and Grants](using.md#editing-settings-and-grants), or as [editable YAML](using.md#editing-a-workflow-file), with one switch between them, and files can be [created, renamed, duplicated and deleted](using.md#creating-renaming-duplicating-and-deleting)).

## The reference pipeline

1. A read-only Agent step reads the code and the Project's [other Tasks](#the-other-tasks-adr-0089) and returns what it found as structured output.
   It declares [`ask`](#asking-adr-0021) for `needs_info`, so you are asked in cdeck and your Answer runs it again.
2. Every other result assesses the Task, with its [Note](#the-note-of-an-assessment-adr-0089) and, where it says so, a [suggestion](#a-suggestion-adr-0089) that waits at a Gate.
   The Run ends there and the Workflow of the Task's Track does the work.
3. `needs_info`, reached only by carrying on without answering: a Condition on `suggestion` relabels `needs-info`, adds the questions to the Task as a Note, a Notify step sends a Notification, and the Run is Completed.
   Once you have the answers, add them as a Note and Dispatch again.
4. The prompts of the steps that may ask require a recommended answer with every question, which Go with recommended relies on.

The file is [`triage.yaml`](triage.yaml), described in [Example Workflows](README.md).

## Not in this spec

A node-and-wire canvas, a block plugin registry, library features such as import and export, versioning of files, arbitrary DAGs, webhook triggers, and sharing or untrusted files.
