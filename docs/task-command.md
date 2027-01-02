# The `cdeck task` command

An Agent in a Session works with cdeck's Tasks through the `cdeck` command, which is a client of cdeck's HTTP API on this machine. It never opens the database. Run with no arguments, `cdeck` still starts the server.

```
cdeck task create TITLE [--body TEXT|-] [--label NAME]... [--parent T-40] [--blocked-by T-41]...
cdeck task show T-42 [--notes LIST | --note NOTE]   # or '#42'
cdeck task list [--column COLUMN]... [--label NAME]... [--parent T-40] [--ready]
cdeck task edit T-42 [--title TEXT] [--body TEXT|-]
cdeck task label T-42 [NAME]... [--remove NAME]...
cdeck task note T-42 [TEXT|-] [--category CATEGORY] [--supersedes NOTE]...
cdeck task mark NOTE [--category CATEGORY] [--superseded-by NOTE|TASK | --current]
cdeck task move T-42 later|next
cdeck task finish T-42 [--wontfix]
cdeck task parent T-42 T-40     # or: cdeck task parent T-42 --remove
cdeck task block T-42 --by T-41 [--by T-43]... [--remove]
cdeck task export T-42 [--with-children] --to DIR   # or: cdeck task export --all --to DIR
cdeck task claim T-42 [--release]
cdeck task guide
cdeck run list [T-42]
cdeck run show RUN [--output STEP_KEY]
cdeck run log RUN [--step KEY] [--attempt N] [--all]
cdeck workflow list
cdeck workflow show ID
cdeck workflow patterns
cdeck workflow validate PATH
cdeck workflow draft PATH [--workflow ID] --reason TEXT
cdeck workflow kinds
cdeck workflow kind NAME
cdeck workflow templates [NAME]
cdeck workflow guide
cdeck project show
cdeck project draft PATH --reason TEXT
```

Every subcommand but the two `guide`s takes `--project NAME` and `--json`.

- **create** makes a Local Task and prints its number, such as `T-42`. It is in [Intake](board.md#intake) until you take it on, which the command says on standard error, so that standard output is the number alone. Under a `--parent` that is taken on, the Task is that Task's Child Task, Open and taken on. `--body -` reads the text from standard input. `--label` may be repeated. If a Label can't be set, the Task still exists and the message says so.
- **show** prints the title and number, the Issue (or that it is a Local Task), the Column (**open** for a Child Task that is neither in Now nor in Done), the Labels (cdeck's own), the Assessment (Kind, Effort and Areas) and the Track the Project's rules give it, or that it is untriaged, the [Priority](board.md#priority) and where it comes from (`Priority: High, from Track bug`, also set on this Task, from the Parent Run, or the default; `--json` has `priority`, `priority_source` and `own_priority`), the Parent Task, the Child Tasks with how many are done, the blockers with their state (open, done, or done as `wontfix`) and the Tasks it blocks, then the text and, for a Linked Task, the Issue's Comments (without those hidden on GitHub, which it counts). If GitHub can't be reached it says so in place of the Comments.
- **list** prints one line per Task of the Project: number, Column, Issue and title, then Labels. Without `--column` it leaves out Done; the Tasks in Intake are listed with the rest, and `--column intake` lists them alone. `--ready` leaves them out. `--label` and `--column` may be repeated; a Task must have every Label given, whatever its case. Only cdeck's own Labels count and are shown, not those the Issue had when it came in.

- **edit** changes a Local Task's title and text (`--body -` reads standard input). A Linked Task's come from its Issue, so it is refused and says so.
- **label** adds the Labels named and, with `--remove`, takes Labels off. Setting one of the five Triage labels takes any other off. An Agent's Label never begins a Run through a Trigger.
- **note** adds a Note, with the text given or read from standard input. **show** prints the Task's Notes after its text. See [Note Categories and Superseded Notes](#note-categories-and-superseded-notes).
- **move** puts a Task that is in Later or Next at the bottom of Later or Next, and nothing else: Now and Done are not offered, and a Task that is in Now or in Done is not moved by an Agent.
- **finish** moves the Task to Done; `--wontfix` also sets the `wontfix` Label. It is refused while another Session is live on the Task, and it never ends a Session. A Session may finish its own Task, and goes on running. A Task with open Child Tasks is refused, with the reason `children_open`: whether to finish them as `wontfix` is for you to say on the board, and an Agent may not. So is a Task with an unfinished Run, since finishing would cancel it (`agent_forbidden`, naming the Run); you may finish it. So is `--wontfix`, or finishing a Task that carries `wontfix`, while Runs wait in the Queue for it as a blocker, which would Cancel them (`agent_forbidden`, naming the Runs). A plain finish is never refused for the Runs waiting for the Task: they start only if it has no branch of its own or its work is merged, and otherwise wait until it is.

- **create** with `--parent` puts the new Task under a Parent Task, and `--blocked-by` (repeatable) makes it Blocked by Tasks of the same Project. All of it is checked by the API in the one request, so if the parent or any blocker is refused nothing is created.
- **parent** puts a Task under a Parent Task, moving it if it has one, and `--remove` takes it out of its parent. **block** makes a Task Blocked by the Tasks given with `--by` (repeatable), and with `--remove` stops it. They are refused for what the rules for Child Tasks and blockers forbid: a loop, another Project, a blocker above or below it in the tree, a parent in Done for an open Task. A Parent Task counts as waiting for its Child Tasks, so a loop that goes through the tree is refused too. Removing a blocker that would let a Run waiting in the Queue start is refused (`agent_forbidden`, naming the Run), as is `label` adding `wontfix` to a Task in Done that Runs wait for, which would Cancel them: you do those on the board, and no flag overrides it ([ADR-0040's addendum](adr/0040-a-waiting-run-needs-its-blockers-merged-not-only-done.md#addendum-your-own-act-asks-first)).
- **claim** holds a Task for the Session the command runs in, so that another Session working through the same list doesn't take it; `--release` lets go. See [Claims](#claims). **show** says who holds it.
- **list** with `--parent T-40` lists only its direct Child Tasks, and with `--ready` only what can be picked up: not in Done, not Blocked, and not a Parent Task with open Child Tasks, whose work is in those (a Child Task [in Intake](board.md#intake) doesn't count). Together they give the frontier of a ticket list. Either way the Tasks come in the order they were made, which keeps the order of a ticket list, and the API works out "ready" (`GET /api/projects/{id}/tasks?parent_id=&ready=`). A Task is ready the moment its last open blocker is in Done, with no other step. Without `--column` Done is left out, as in any list.

## As the issue tracker

**guide** prints one Markdown document, shipped with the installed cdeck, on how an Agent uses cdeck as the issue tracker: every operation of a tracker document with its exact command (create, read, list, sub-issue, blocking, comment, Labels, close, and the map, ticket, frontier, claim and resolve of wayfinding), what an Agent may not do and to ask you instead, that work is closed with `finish` and never through a pull request, that each Task (sub-issues of a spec included) is finished as soon as its work is done rather than all at the end, that Claims keep Sessions apart and not the subagents of one Session, that `T-42` is the Task and `#42` the Issue, and how to build a Workflow with `cdeck workflow` (read the files, the Step kinds, Patterns and Starting points, `validate`, then submit a Draft for the user to save). It needs no running cdeck and no Project. Every command in it is run by a test, taken from the document, and every command it names (`cdeck workflow` too) is parsed by the real command, so it can't go out of date.

A repository that switches to cdeck as its tracker makes `docs/agents/issue-tracker.md` read:

```markdown
# Issue tracker: cdeck

Issues and specs live in cdeck as Tasks. Run `cdeck task guide` for how to do each operation: it has
the sections "When a skill says 'publish to the issue tracker'", "fetch the relevant ticket" and
"Wayfinding operations", and the commands under Conventions.
```

Skills read the file the repository points them at, so they find those headings through the one command. Nothing else is needed from cdeck: it does not change a repository's files.

## Reading a Run: `cdeck run`

A second group, **read-only**: it sends nothing but GET, so there is no Dispatch, retry, resume, cancel, steer, Gate answer or Accept (ADR-0013, ADR-0016, ADR-0036; the API refuses them to an Agent with `agent_forbidden`). It makes no API change. Each subcommand takes `--project/-p NAME` and `--json` as `task` does. Agent steps of a Workflow still get no `cdeck` (ADR-0036): this is for an Agent in a Session.

**Naming a Run.** `17` and `R-17` (or `r-17`) are Run 17. `T-42`, or `'#42'` for a Linked Task, is that Task's latest Run; a Task with no Runs is an error. A `T-42` or `#42` is read in a [Project](#which-project). With `--project`, a Run of another Project named by its number is refused.

- `cdeck run list [TASK]`: the Task's Runs, newest first; with no Task, the Project's Runs: every unfinished Run and at most 20 finished ones. One line each: Run, Task, Workflow, state, the Track (only where the source has it; the Project's list does not) and when it started. `--json` prints the API's list without Task ids.
- `cdeck run show RUN`: a header (Run, Task and title, Workflow, state, Track and its reason, model, created, finished), one line for each Step (key, type, state, the branch a Condition took, the failure reason and message) and under each its Attempts (number, state, reason, agent and model, turns, duration, cost). A Skipped Step is left out unless it has a `skip_reason`. `--output STEP_KEY` prints only that Step's output as indented JSON (`null` if none); an unknown key is an error that lists the keys. `--json` prints the Run without Task ids.
- `cdeck run log RUN [--step KEY] [--attempt N] [--all]`: an Attempt's events, each on one line cut to 200 characters, after a line naming the Run, Step and Attempt picked. The API takes an Attempt's id, so the command reads the Run first and resolves the Step key and the Attempt number (which count for each Step). Without `--step` it takes the failed Step if the Run failed, else the last Step that has Attempts; without `--attempt`, that Step's last Attempt. It prints the last 200 events and says how many it left out; `--all` prints every one. `--json` prints the raw `events` list, with the same limit. A Step or Attempt that does not exist, or a Step with no Attempts, is an error.

## Reading Workflow files: `cdeck workflow`

A third group, read-only, through the HTTP API only (ADR-0060). It takes no `--project`: it needs no Project, and what an Agent sees follows its Session. Each subcommand takes `--json`.

- `cdeck workflow list`: one line for each file: id, name (if it differs from the id), its Projects and, for a file that cannot be used, why. `--json` prints the API's list unchanged.
- `cdeck workflow show ID`: the file's name and error, if any, its text, and a line for each Step, nested ones too, with its plain sentence (the check's `sentences`). `--json` prints the file as the API gives it plus `steps`, the sentences by Step id. A file that is not text has no Steps.
- `cdeck workflow validate PATH`: checks the file at PATH with cdeck's own check, through `POST /api/workflow-check` (the id is the file name without `.yaml`), so the file need not be in the Workflows directory. It prints `Valid` or `Invalid`, after `Valid` a `Warning:` line for each [missing Verify directory](workflows/spec.md#verify-commands) (which leaves the exit code 0), for an invalid file the error with its place (`steps[0] > message`: the Step by its place in `steps`, each branch (`case N` or `otherwise`) with the index in it, then the field), then a line for each Step with its sentence and, under it, the Steps it reads. Exits 0 for a valid file and 1 for an invalid one, with the result on standard output; a file that cannot be read is the usual one-line failure on standard error. `--json` prints the check's answer unchanged (`error`, `location`, `sentences`, `reads`, `used_by`, `warnings`) and exits the same way.
- `cdeck workflow draft PATH [--workflow ID] --reason TEXT`: submits the text of the file at PATH as a [Draft](adr/0060-agents-may-submit-workflow-drafts-that-only-you-save.md) through `POST /api/workflow-drafts`. Without `--workflow` it is a new file, named by the file's name without `.yaml`; with it, a change to that Workflow file, sending the version read when the command runs (a file that has changed since is then for the person to see as stale). It says that nothing runs until the person saves it, and that they will find it in the Workflows tab. A later Draft of the same file replaces the earlier. A text that is not valid, a new file whose name is taken, and (for an Agent) a file that does not name its Project are refused with a one-line failure on standard error giving the reason. `--json` prints the Draft as the API answers it.
- `cdeck workflow kinds`: every Step kind under its group, in the editor's order of groups, one line each with its name and the first sentence of its description. `--json` prints the kinds in that order, each with `name`, `group`, `description`, `use_when`, `examples`, `required` and `fields`.
- `cdeck workflow kind NAME`: the kind's group and description, its use-it-when line, an example and its fields (name, type, whether required, description). An unknown name is refused in one line that lists the valid names. `--json` prints the one kind as `kinds` does. Both read the published Workflow schema (`GET /api/workflow-schema`), so they show what the editor shows.
- `cdeck workflow templates [NAME]`: with no name, one line for each Starting point cdeck ships: id, description and what it needs (skills, Grants, parallel Sessions). With a name, that Starting point's file text. An unknown name is refused in one line that lists the valid names. `--json` prints the API's list, or with a name the entry plus its `text`.

- `cdeck workflow guide`: how an Agent updates your copies of the shipped Workflows ([ADR-0079](adr/0079-an-agent-updates-your-workflow-copies-by-a-guide-and-old-files-keep-working.md)).
  It prints one Markdown document that ships with cdeck: the guide, then the [block that makes Codex the reviewer](workflows/codex-review.md), then the text of the three skills `breakdown` names.
  It needs no running cdeck and no Project, and changes nothing.
  A test holds the guide to the shipped files: the keys, Steps and commands it names exist.
- `cdeck workflow patterns`: each Pattern (`GET /api/workflow-patterns`) as its id and name, its sentence, its Steps (id and type) and the fields left to fill in, as `step.field`. `--json` prints the API's list unchanged.

These commands always count as an Agent's (ADR-0036). Inside a Session (`CDECK_SESSION_TASK` set) they are filtered as below. Run by hand with no Session, there is no Project to filter by and they see every file. An id that is not found, and a file hidden from an Agent, give the same one-line failure.

## Workflow files an Agent sees

The API gives an Agent only the Workflow files whose `projects:` names the Project of its Session (that of the Task in `X-Cdeck-Session`): the list leaves the others out, and reading one answers 404 exactly as an unknown id does. A file `projects:` can't be read from is not shown. An Agent with no Session, or whose Session's Task is gone, has no Project to filter by and sees every file. You are not filtered.

## A Project's lists: `cdeck project`

A fourth group, for the Kinds, Areas and Tracks of a Project ([Assessments and Tracks](workflows/tracks.md)). Both take `--project` and `--json`.

- `cdeck project show`: the three lists, in order, each Track with its condition, its Workflow and, where it has [Start when taken on](workflows/tracks.md#start-when-taken-on), "starts when taken on", where it [May merge without you](workflows/tracks.md#may-merge-without-you), "may merge without you", and its [Priority](workflows/tracks.md#priority) where it isn't Normal ("Priority High"), and a warning for one that can never match. `--json` prints an object with `version`, `kinds`, `areas` and `tracks`, which can be edited and submitted as it is. Each Track of it has `start_when_taken_on`, `merge_without_you` and `priority` (null for `human` alone).
- `cdeck project draft PATH --reason TEXT`: submits the JSON file at PATH, in that form, as the Project's [Draft](workflows/tracks.md#drafts-of-the-lists). A list left out of the file is kept as it is. Keep `version`: it lets cdeck tell whether you changed the lists after the Agent read them. The command says that nothing changes until the person saves the Draft in Edit project, and lists what would block that save, the Tracks that can never match and those whose Start when taken on or May merge without you it would turn on or off (a Track listed without `start_when_taken_on` or `merge_without_you` has it off), and those whose Priority it would change (a Track listed without `priority` is Normal). An unknown level is refused. Invalid lists, a field cdeck doesn't know, a Project other than that of the Session, and running it outside a Session are refused with a one-line failure on standard error. `--json` prints the Draft as the API answers it, with `blocks_save`, `never_match`, `starts_on`, `starts_off`, `merges_on`, `merges_off` and `priorities_changed` of its summary.

For example, to have `finance` work reviewed:

```sh
cdeck project show --json > lists.json
# edit lists.json: add the Area `finance`, and a Track naming it above the wider ones
cdeck project draft lists.json --reason "Finance work needs a Workflow with a Gate"
```

## Letting an Agent run it

The command has to run without asking each time, and, in a sandbox, to reach cdeck on this machine. cdeck sets up neither by itself: it changes no settings of either Agent and passes no permission flags. Add the rule yourself.

- **Claude Code**: the allow rules `Bash(cdeck task *)`, `Bash(cdeck run *)`, `Bash(cdeck workflow *)` and `Bash(cdeck project *)`, in `.claude/settings.json` of the repository or in your own settings.
- **Codex**: a `.codex/rules/cdeck.rules` file in a trusted project, or in your own rules, holding `prefix_rule(pattern = ["cdeck", "task"], decision = "allow")`, `prefix_rule(pattern = ["cdeck", "run"], decision = "allow")`, `prefix_rule(pattern = ["cdeck", "workflow"], decision = "allow")` and `prefix_rule(pattern = ["cdeck", "project"], decision = "allow")`. Without them the sandbox blocks the command. They match `cdeck task`, `cdeck run`, `cdeck workflow` and `cdeck project` only, not the server.

## Note Categories and Superseded Notes

What they are, and what an Agent may not do with them, is in [Comments](comments.md#categories-and-superseded-notes). A Note is named by its number, which **show** prints; it is unique across Projects, so **mark** needs no Task.

```
cdeck task note T-42 --category brief --supersedes 241 -
cdeck task show T-42                      # current Notes in full, Superseded ones as one line
cdeck task show T-42 --notes spec,brief   # only these in full, the other current ones as one line
cdeck task show T-42 --note 241           # one Note in full, also if Superseded
cdeck task mark 241 --category spec       # `plain` takes the Category off
cdeck task mark 241 --superseded-by 245   # or a Task: T-99
cdeck task mark 241 --current             # takes the mark off
```

- **note** `--category` takes `spec`, `brief`, `decision`, `research`, `report`, `triage` or `plain`. `--supersedes` may be repeated. If any of those Notes can't be marked, such as one of yours, the whole command is refused: no Note is added and nothing is marked. Adding a `spec` or `brief` while the Task has a current one, without `--supersedes`, succeeds, names the old Note and says how to mark it (on standard error with `--json`).
- **show** heads each Note with its number, Category (none for a plain one), author and time. A Superseded one is that line and what superseded it. With `--notes`, a comma-separated list that may name `plain`, the current Notes of other Categories are one line each too, with their length. `--note` prints that one Note and nothing else of the Task.
- With `--json`, each Note holds `category`, `superseded` and `supersedes`, and `--notes` keeps only the current Notes of the Categories listed.
- **mark** changes a Category, a mark, or both in one request. `--superseded-by T-99` is read in the Note's own Project, unless `--project` names one.

## Export

**export** writes Tasks as Markdown, so your specs and Notes can be read or moved without cdeck. `export T-42 --to DIR` writes one Task, `--with-children` also every Task below it, and `export --all --to DIR` the whole Project, Done included. `DIR` is made if it is missing. There is one file for each Task, named `T-42-<slug of the title>.md`.

A file is YAML front matter, then the text, then the Notes, oldest first, Superseded ones included, each headed with its number, Category (if it has one), who wrote it (you, an Agent or cdeck), when, and what superseded it. The front matter holds `number`, `title`, `column`, `labels` (each with `set_by`: you, an Agent, cdeck or the Issue it was copied from), `assessment` (`kind`, `effort` and `areas`, or null while untriaged), `track` (or null), `parent`, `blocked_by`, `issue` (its number and address, or null for a Local Task), `created_at` and `finished_at`. Titles and Labels are quoted, so any of them, with quotes, colons or line breaks, parses back as it was.

It never overwrites a file it didn't write. Every file it writes has a line `# written by cdeck task export: T-42` in its front matter. A file of the same name without that line, one of another Task, or a symbolic link, is left alone and named on standard error, the other files are still written, and the exit code is 1. Writing again replaces cdeck's own file, and when the title changed, the earlier file of that Task under its old name (the same number in its marker and the same `created_at`, so that another Task with that number, as of another Project, is not taken for it) is removed, so the new one is not left beside it. A Linked Task's Comments are not exported: they live on GitHub.

The command reads the Tasks of the Project in one request and the Notes of each exported Task in another.

A Task is named `T-42`, its number in the [Project](#which-project), or `#42` for the Linked Task of the Project whose Issue that is (quote it in a shell, which may take `#` for a comment). A number a Task had before its Project was [renumbered](board.md#renumber) still names it, and the output gives the number it has now.

## Claims

A **Claim** is a Session's hold on a Task, so that no other Session takes it up. `cdeck task claim T-42` Claims it for the Session it runs in. Outside a Session, or from a Session that is not live, it is refused with the reason. Claiming again from the same Session succeeds; from another it is refused, naming the Task whose Session holds it. A Task with a live Session of its own can be Claimed only by that Session, and is refused to another, naming it. Two Claims at the same moment can't both succeed: a Task has one Claim, enforced by the database.

A Claim is kept with the Session's own key, which each Session has. It counts only while the live Session on that Task has that key. So it lapses by itself when its Session ends in any way, a crash or cdeck being off included, and a new Session on the same Task does not inherit it; the rows left behind are cleaned up when convenient and nothing relies on that. If the Sessions can't be queried, Claims are taken as held, and a refusal says so. A Claim also ends when the Task is finished, moved to Done or deleted, and when it is released: you may release any Claim, in the Task panel or by `--release`, and an Agent only its own Session's.

Claims keep Sessions apart, not the subagents of one Session: a subagent counts as the Session it works in, so claiming twice from it succeeds.

A Claimed Task is left out of `list --ready`, as is one with a live Session or an unfinished Run. Another Session's Agent may not finish a Claimed Task (409, `task_claimed`, naming the holder); you may. On the board, the Card says **Claimed** and the panel names whose Claim it is, with **Release**. **Start** on a Task another Session has Claimed warns you, as on a Blocked one, in the same dialog if both apply.

A Task in [Intake](board.md#intake) can't be Claimed, and is not moved (`task_in_intake`). **show**, **note**, **label**, **edit**, **parent**, **block** and **finish** work on it as on any Task, and `#42` finds it. **create** with a `--parent` that is in Intake makes the new Task there. **list --ready** leaves out every Task in Intake.

## Which Project

`--project` names it. Otherwise it is the Project whose working directory holds the current directory, the innermost if one is inside another, or the Project of the Task whose Worktree holds it. A new Worktree counts from the moment the Agent starts in it, though its Task is given it only once the Session has opened. `T-42` is read in that Project, as `#42` is: each Project [counts its own numbers](board.md#task-numbers), so a number is unique only within its Project, and `T-1` of one Project is not `T-1` of another. With no Project from any of these, the command fails, and a number that no Task of the Project has is not found.

## Authorship

Every request says it is an Agent's (`X-Cdeck-Author: agent`), even when you type it. Labels and Notes set through the command are recorded as an Agent's.

## What the API refuses an Agent

The refusal is the API's own, so it holds for any caller that sends the header, not only the command. An Agent is refused, with status 403, the reason `agent_forbidden` and a message beginning "An Agent may not", for: moving a Task into Now (by a move, creating a Task there, Start, Resume or New session), to Done by a plain move (it finishes instead) or creating one there, moving a Task that is in Now or in Done, finishing a Task that has an unfinished Run, stopping a Session, deleting a Task, setting or clearing an Assessment, setting or taking off a Task's Priority, attaching a file to a Task, writing a Handoff note, removing a Worktree, Linking, Publishing as an Issue, opening a Pull request, merging a Task, every way to Dispatch, retry or resume a Run, Run children and Run Next among them, extending a step's time limit, answering a Gate, accepting, cancelling or steering a Run, answering an Agent that is asking, Dismissing a note, editing or deleting a Note, taking a Task on or turning it down, taking an open Task an Agent made out of its Parent Task (unless it is in Intake), and all of Ideas, Project settings, renumbering, syncing, Workflow files, Starter skills, backends, the default Agent and model, notifications and pasting into a Terminal. A Task in Intake it may not move or Claim (409, `task_in_intake`), and a Task that is taken on, or has such a Task below it, in Done or not, it may not put under one there (`parent_in_intake`). It may create Tasks (not in Now or Done), which are in Intake unless made under a Task that is taken on, edit a Local Task's text, set parents and blockers, add and remove Labels (but not remove a blocker or add `wontfix` where that would start or Cancel a waiting Run), add Notes, mark them and change their Categories (within [the rules](comments.md#categories-and-superseded-notes)), Claim a Task for its own Session and release that Claim, move a Task between Later and Next, and finish (but not as `wontfix`, or a Task that carries it, where that would Cancel a waiting Run). A test walks every writing route and fails for one that neither allows nor refuses an Agent.

## Output and errors

Text by default, JSON with `--json`. The JSON of `task` and `run` names Tasks by `number`, `parent_number`, `task_number` and so on and leaves cdeck's internal Task ids out, Step outputs included, so that none is taken for a number. A failure prints one line to standard error that says what to do, writes nothing to standard output and exits with 1, also when cdeck isn't running. When the connection is refused by a sandbox rather than by nobody listening, it says that the sandbox blocks it and gives the rules that allow it. For Codex, put these in `.codex/rules/cdeck.rules` of a trusted project (they match `cdeck task`, `cdeck run`, `cdeck workflow` and `cdeck project` only, not the server): `prefix_rule(pattern = ["cdeck", "task"], decision = "allow")`, `prefix_rule(pattern = ["cdeck", "run"], decision = "allow")`, `prefix_rule(pattern = ["cdeck", "workflow"], decision = "allow")` and `prefix_rule(pattern = ["cdeck", "project"], decision = "allow")`. For Claude Code, the rules are `Bash(cdeck task *)`, `Bash(cdeck run *)`, `Bash(cdeck workflow *)` and `Bash(cdeck project *)`. A command line it doesn't understand exits with 2.

## How a Session finds it

cdeck keeps a `bin` directory in its data directory (`~/.local/share/cdeck/bin`) holding only a `cdeck` launcher that runs this installation's Python on the command. It is put at the front of a Session's `PATH`, and works from any directory and with any other virtualenv active. cdeck's own virtualenv is never added to the `PATH`. The Session also gets `CDECK_URL`, the address of cdeck, as the port is configurable. It also gets `CDECK_SESSION_TASK`, the internal id of its Task (not its number), which the command sends as `X-Cdeck-Session` so that cdeck knows which Session finishes or Claims a Task. Without `CDECK_URL` the command uses `CDECK_PORT` or 8420 on `127.0.0.1`.

Agent steps of Runs get neither, and cannot use the command (ADR-0036).
