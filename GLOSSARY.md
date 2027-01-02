# cdeck

A personal kanban board that tracks work across your Projects and, later, runs a Session of a coding Agent behind each Task. Built for one user.

## Language

### Work

**Project**:
A repo you work on, tied to a local working directory and optionally to a GitHub repo.
_Avoid_: Repo, workspace

**Task**:
One unit of work within a Project. A Task belongs to the same Project for its whole life. It is written `T-42`, by a number no other Task of its Project has, and that none is given again, save as Renumber's limit says (a Task of another Project may have the same one); `#42` always means an Issue. A Run is written `R-17`, or just `17`, in the `cdeck run` command, which also takes a Task (`T-42`) for its latest Run.
_Avoid_: Ticket, item, issue

**Renumber**:
Your action on one Project that gives its Tasks the numbers 1 to n in the order they were made, keeping the old ones as Aliases.

**Alias**:
A number a Task had before its Project was renumbered. It still finds the Task, and no other Task of the Project is given it.
_Avoid_: Old id, redirect

**Card**:
How a Task appears on the board. "Moving a card" means moving its Task.

**Label**:
A short name cdeck keeps on a Task, with who set it: you, an Agent, or cdeck for what a Run's Task step wrote. The labels of an Issue are copied onto its Task once, when the Issue first comes onto the board, and the two sets are separate from then on.
_Avoid_: Tag, status

**Triage label**:
One of five Labels saying how far a Task is specified: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human` or `wontfix`. A Task has at most one. It says neither which Workflow the Task runs, which is its Track, nor when you will do it, which is its Column.
_Avoid_: Triage state, status

**Note**:
A message on a Task, kept in cdeck, by you, an Agent, or cdeck for what a Run's Task step wrote. It never goes to GitHub, and a Task may have many.
_Avoid_: Comment (which is on an Issue), Handoff note (a Task has only one)

**Category**:
What a Note is for, from a list that is the same in every Project. A Note has at most one, and one without is a **plain Note**. They are spec, brief, decision, research (what an experiment, a prototype, an investigation or a diagnosis found), report (what was done), triage (what Triage found out about the Task), continuation and carry-over. It says nothing of who wrote the Note. Two of them, the Continuation Note's and the Carry-over Note's, only cdeck gives.
_Avoid_: Kind (which is a Task's), type, Label (which is on a Task), finding for research (a Finding is a review's)

**Superseded**:
Said of a Note that another Note or a Task of the same Project has taken the place of, and which the mark names. Its text stays as it was, and the mark can be taken off. A Note that is not Superseded is **current**. An Agent can't mark a Note of yours.
_Avoid_: Outdated, obsolete, archived, resolved

**Parent Task**:
A Task that holds Child Tasks and shows how many of them are in Done or, while its Run is unfinished and they have Runs, their Runs by state. It may itself be a Child Task. A Child Task in Intake under a Parent Task that is not does not count, as open or at all, until taken on.
_Avoid_: Epic, group

**Child Task**:
A Task held by one Parent Task of the same Project, whoever put it there: you, an Agent or a Run. On the board it is found inside its Parent Task. While it is neither in Now nor in Done its place is **Open** (stored as Later): it is inside its Parent Task, and has a Card of its own only if that is in Done. Pages say Open for it, never Later.
_Avoid_: Sub-issue, subtask, child issue

**Blocked**:
Said of a Task with at least one blocker, another Task of its Project, that is not yet in Done. A Task may have several. Starting a Session on it only warns you; a new Run on it waits in the Queue, before its first Step, until every blocker is in Done and none is Unmerged. A Child Run waits instead until the Child Runs of its blockers are Completed.
_Avoid_: Waiting, stuck

**Blocked view**:
The Board's map of a Project's Blocked Tasks and their blockers, in place of its Columns, with the next step of each Task that isn't waiting for another.
_Avoid_: Graph, dependency graph, diagram

**Unmerged**:
Said of a Task in Done whose own branch holds work that hasn't reached the default branch, unless you moved it to Done yourself. It no longer makes another Task Blocked, but still holds a Run that waits for it.
_Avoid_: Unfinished (which is about a Run or a Worktree), not landed

**Claim**:
A Session's hold on a Task, so that no other Session takes it up. It lapses when that Session ends.
_Avoid_: Assign, lock

### GitHub

**Issue**:
A GitHub issue in a Project's repo. Every open Issue is backed onto the board as one Task, and a Task is linked to at most one Issue. An Issue is not itself a Task.

**Pull request**:
The proposal on GitHub to bring a Task's Worktree branch into the default branch, opened by you, as a draft or as part of a Merge, or by a Merge step. A Task's Pull request is whichever one GitHub shows for its branch.
_Avoid_: PR (in prose about the model), merge request

**Merge**:
To bring a Task's branch into the default branch through its Pull request, from cdeck, by your press or by a Merge step, which moves the Task to Done. A Merge step does so only where the Project lets Runs merge without you, and the Task's Track, and that of every Task whose work its branch holds, says it may. Where its Workflow allows, a Merge step may run an Agent on a failed check or a Conflict and try the merge again.
_Avoid_: Land, ship, auto-merge, combine (which gathers Child Runs' work onto one branch)

**Local merge**:
The Merge of a Project with no GitHub repo, made with git by your press: a merge commit of the Task's branch on the branch the main checkout has checked out, or, where `origin` is not on GitHub, on `origin`'s default branch, pushed. It moves the Task to Done like a merged Pull request, and is recorded as cdeck's own act so that a waiting Run is freed. A Project with a GitHub repo has none.
_Avoid_: Merging by hand (which is done outside cdeck), squash or rebase (a Local merge is always a merge commit)

**Comment**:
A message on an Issue, which its Linked Task shows read-only, apart from its body.
_Avoid_: Reply, Note (which is cdeck's own)

**Sync**:
Bringing the board up to date with a Project's Issues. It only reads from GitHub, and acts on a Task's Column only when its Issue closes or reopens or the Pull request of its branch is merged.
_Avoid_: Import, pull, refresh

**Sync status**:
What a Project shows about its Syncs: when one last succeeded and, if the latest one failed, why.

**Linked Task**:
A Task tied to an Issue, which supplies its title and body.
_Avoid_: Synced task, imported task

**Local Task**:
A Task with no Issue.

**Link**:
To tie a Local Task to an open Issue in its Project by hand.

**Publish as Issue**:
To create an Issue from a Local Task's title and body, by hand, and Link the Task to it. Its Labels, Notes and Child Tasks stay in cdeck.
_Avoid_: Export, push, promote (which is about an Idea)

**Unlink**:
To turn a Linked Task back into a Local Task, keeping its text and Column. It happens when the Issue is gone or the Project's repo is changed or removed, never by hand.

**Dismiss**:
To delete a Linked Task, so that Sync never brings its Issue back.

### Board

**Column**:
One of the five fixed stages a Task sits in: Intake, Now, Next, Later or Done.
_Avoid_: Lane, status, stage

**Intake**:
The Column for Tasks you have not taken on yet: every Issue that Sync brings in, whoever filed it, every deferred finding, and every Task an Agent makes, unless it is a Child Task of one you have taken on. Only you take a Task out of it. It says nothing about whether the Task is triaged, and a Task you make in cdeck never goes there.
_Avoid_: Inbox (which holds Ideas), backlog, triage queue

**Take on**:
To move a Task out of Intake into Later, having read it. It begins the Project's Triage Workflow, unless you take it on without Triage, the Task has an Assessment already or it is a Parent Task.
_Avoid_: Accept (which is said of a Failed Run's changes), approve, promote (which turns an Idea into Tasks), admit

**Taking on**:
The state of a Task in Intake that you have taken on but that cdeck has not moved yet. It ends with the Task in Later, or Open under its Parent Task, or still in Intake, with the reason if it was refused.
_Avoid_: preparing, pending, queued

**Turn down**:
To move a Task from Intake to Done with `wontfix`.
_Avoid_: Reject (which is said of a finding), Drop (of an Idea), Dismiss (which deletes a Linked Task)

**Now**:
The Column for what you are working on right now, across all Projects.

**Next**:
The Column for Tasks queued up to start soon, in priority order.

**Later**:
The Column for Tasks you intend to do but not soon.

**Done**:
The Column for finished Tasks.

**WIP limit**:
The rule that Now aims for one fewer than its cap (2 by default, set by `CDECK_WIP_LIMIT`) and refuses more than the cap, counted across all Projects.
_Avoid_: Capacity, quota

**Swap**:
Moving a Task into a full Now by moving another Task out in the same step.

**Handoff note**:
A short "where I left off" summary of a Task: where the work stands and what to do next. A Task keeps only the latest one. It is written for you, by the Session's own Agent, when a Session ends, and you can edit it.
_Avoid_: Summary, recap

**Focus view**:
The screen that hides the board and shows only the current Task.

**Current Task**:
The Task in Now that the Focus view shows: the top one, unless you switch to the other.
_Avoid_: Focused Task, active Task

### Sessions

**Agent**:
The coding program that works on a Task, in a Session or in a Run's Agent step: Claude Code or Codex. You pick one at each Start, from those installed, and a conversation belongs for good to the Agent that began it.
_Avoid_: Assistant, tool, model, subagent (a helper the Agent itself launches)

**Session**:
One live instance of the Agent working on a Task that you attend through a Terminal, which ends when the Agent exits. A Run's Agent step is not a Session. A Task has at most one at a time, and so does a Project unless it has Parallel Sessions on.
_Avoid_: Run, terminal

**Parallel Sessions**:
A switch on a Project, off by default and only for one in a git repository, that gives each of its Tasks a Worktree, so several can have a Session at once. An Agent step that may change files needs it on.
_Avoid_: Worktree mode

**Worktree**:
A Task's own checkout of its Project's repository, which all of that Task's Sessions and Agent steps run in.
_Avoid_: Workspace

**Session state**:
What a live Session is doing, above all whether it is waiting on you. It ends with the Session and says nothing about whether the Task is finished.
_Avoid_: Task state, status

**Working**:
The Session state while the Agent is busy, including while subagents it launched are still running or waiting on background work they started.
_Avoid_: Running, busy

**Needs input**:
The Session state when the Agent cannot go on without you: a permission prompt or question is unanswered, even if other work continues, or a turn failed.
_Avoid_: Blocked, failed

**Ready**:
The Session state when a turn has ended and the Agent awaits your next prompt.
_Avoid_: Done, finished, idle

**Waiting on you**:
Said of a Session that is in Needs input or Ready.

**Context use**:
How much of its context window the conversation in a live Session takes up, as a percentage the Agent reports.
_Avoid_: Context size, token count

**Plan limits**:
The caps of your subscription to an Agent on use within 5 hours and within a week, each over a window of time, with a percentage used and a time it resets. They belong to that Agent's account, not to a Session, so each Agent has its own, and one of them alone is a plan limit.
_Avoid_: Quota, rate limit, usage limit

**Notification**:
A message cdeck sends to your device, even with no cdeck page open, about a Session or a Run. A Session sends one on becoming Needs input or Ready, and a Run on reaching a Gate, on Asking, on failing, on being Cancelled other than by you, or by a Notify step. Only a Workflow's own Gate with exactly two answers, that no Delegate step names in `approved_by`, can be answered from its Notification, by its two buttons (ADR-0051); every other Gate, and every Asking, is answered only in cdeck.
_Avoid_: Alert, push

**Terminal**:
The view of a live Session in the browser. Closing a Terminal never ends its Session.
_Avoid_: Console, shell

**Start**:
To open a Session with a new conversation for a Task, moving the Task into Now.

**New session**:
To open a Session with no prompt on a Local Task created for it, in Now, as if you had typed `claude` or `codex` in a terminal. Distinct from **Start**, which opens a Session for an existing Task and sends it a starting prompt.
_Avoid_: Blank session, empty session

**Starter skill**:
A skill of the Agent that you have switched on to be offered at Start, which then opens the new conversation.
_Avoid_: Template, preset

**Default model**:
A global setting for each Agent, chosen on the Settings page, that the model picker's "Default" choice resolves to for that Agent. One Agent's Default model never applies to another. When it is unset, the Agent's own model is used, as its own settings or last model used decide.
_Avoid_: Global model, fallback model

**Thinking level**:
How hard an Agent is told to think in a step, from `low` to `max`.
_Avoid_: Effort (which is a Task's size), reasoning effort

**Default Agent**:
The global setting, chosen on the Settings page, of the Agent that Start opens a Session with when none is chosen there. Claude Code until another is set. When the one set is not installed (or, for Codex, not logged in), Claude Code is the Default Agent meanwhile, so that Start is never blocked; the setting is kept.
_Avoid_: Default provider, preferred Agent

**Resume**:
To open a Session that continues a conversation of the Task, its last one or that of an ended Run's Agent step, moving the Task into Now.
_Avoid_: Restart, reopen

**Continue fresh**:
To have the Agent of a live Session write a Continuation Note, clear its conversation and go on with the Task from that Note, in the same Session. You start it; cdeck offers it more prominently once Context use is high. Distinct from **Start fresh**, which opens a new Session that is told nothing of the conversation before.
_Avoid_: Handoff, restart, compact

**Continuation Note**:
The Note that Continue fresh saves on the Task: what the Agent wrote for the fresh conversation to go on from, including the background work still running. Its text is the **handoff**: the reply the Agent gives when asked for it, which is only that until cdeck has saved it. Each Continue fresh adds one, and the fresh conversation gets the newest.
_Avoid_: Handoff note (which is written when a Session ends, and of which a Task has only one), Carry-over Note (which is a Run's)

**Stop**:
To end a Session from the board.
_Avoid_: Kill, close

### Workflows

**Workflow**:
A sequence of Steps, with branches, that you write in a file for cdeck to carry out on a Task. It names the Projects it applies to.
_Avoid_: Pipeline, automation, definition

**Track**:
A Project's rule that, from a Task's Assessment, picks the Workflow the Task runs. Each Project lists its own. A Track also says whether a Run on its Tasks may merge without you. `human`, built into every Project, gets no Workflow and may never merge. cdeck works out a Task's Track; Triage never chooses it.
_Avoid_: Size, tier, lane, priority, route

**Assessment**:
What Triage says about a Task: one Kind, one Effort and any number of Areas. Triage, an Escalate or you set it, and an Agent can read it but not otherwise change it. A Task without one is untriaged.
_Avoid_: Classification, triage result, labels

**Kind**:
What sort of work a Task is, such as interface design, technical work or research. Each Project lists its own, each with a description that Triage reads: the built-in `technical` and `human`, which is work only you can do and always goes to the `human` Track, and any you add.
_Avoid_: Type, category, Track

**Effort**:
How much work a Task is: `trivial`, `small` or `large`, in that order.
_Avoid_: Size, Track, estimate

**Area**:
A part of a Project that a Task's work touches, such as `finance`, `auth` or `docs`. Each Project lists its own, each with a description that Triage reads.
_Avoid_: Subsystem, scope, component, module

**Triage**:
The Workflow a Project picks to run on an untriaged Task, which ends by setting its Assessment, unless you accept its Close suggestion.
_Avoid_: Intake, sorting

**Close suggestion**:
What Triage says of a Task it thinks should not be done, and why: it is a duplicate of another Task, it is already done, or it is not worth doing. It waits for you at a Gate. Accepting it moves the Task to Done with `wontfix`; refusing it lets the Task go on to its Track with the Assessment Triage gave. Triage never closes a Task itself.
_Avoid_: Verdict, rejection, Turn down (which you do to a Task in Intake)

**Blocker suggestion**:
What Triage says of a Task that can't be begun before another open Task is done, and why. It waits for you at a Gate. Accepting it adds the blocker as yours; either way the Task then goes on to its Track, where its Run waits for its blockers.
_Avoid_: Close suggestion (which ends the Task), dependency

**Escalate**:
To revise a Task's Assessment from inside a Run. If that gives the Task another Track, the Run ends there, and the move passes a Gate unless the new Track is `human`.
_Avoid_: Promote (which turns an Idea into Tasks), reroute

**Breakdown**:
The long path for a Task too big for one step: questions that settle the design, a spec, a list of Child Tasks, and a Child Run on each.
_Avoid_: Pipeline, decomposition

**Step**:
One unit of a Workflow. Its kind says what it does: an Agent step puts the Agent to work, a Model step asks a model for one structured answer with no tools, a Condition step chooses a branch, a Task step sets Labels, adds a Note or creates Child Tasks on the Run's own Task, an Issue step comments on its Issue, a Delegate step begins Child Runs, a Join step waits for them, a Combine step gathers their work onto its own Task's branch, a Merge step Merges its Task's branch, a Notify step sends a Notification, a Gate waits for you, and a Repeat step runs its own Steps again.
_Avoid_: Block, node, action, merge step for a Combine step (a Merge is of a Pull request)

**Guard**:
A Step's condition for the Run to carry on after it. When it doesn't match, the Run ends as Completed with the Guard's message as a Notification, and the later Steps are Skipped.
_Avoid_: Check, assertion, early exit

**Description step**:
An Agent step that writes the description of its Task's Pull request. It changes no files, and its failure doesn't fail its Run.
_Avoid_: PR step, summary step

**History**:
What cdeck's records say happened on a Task so far, in all its Runs and Child Runs, as a Step's text may be given it.
_Avoid_: Log, context, transcript

**Repeat step**:
The kind of Step that runs its own Steps again and again, at most as many times as its Workflow says, until a condition on their output matches. Its last Pass may end at that check, so that what follows the check isn't run. It holds no Step that writes outside its Task's branch, and no other Repeat step.
_Avoid_: Loop, cycle

**Pass**:
One running of a Repeat step's own Steps. Each Pass is new work: an Answer given in one holds only for it.
_Avoid_: Iteration, loop, round (which is a Verify round), Attempt (which is one go of a single Step)

**Goal**:
What one change is for: what is different afterwards, and for whom. With what is out of scope, it is part of the text a review judges the change against: the Task's own, its agent brief or its spec. It is fixed before any code is written, and from then on only you change it.
_Avoid_: Summary, objective, intent, "Not a goal" (say out of scope)

**Finding**:
One thing a review says about a change. It is judged Blocking, a Tidy-up or neither, and is **open** until it has its one Disposition.
_Avoid_: Issue (which is on GitHub), comment, concern

**Blocking**:
Said of a Finding that keeps its change from being merged: wrong behaviour with a trigger, a path and a wrong outcome, an unmet point of the spec, something a user would notice that the Goal didn't ask for, a missing test that would let wrong code pass, a broken rule that the repository's own documents say blocks a merge, or a secret.
_Avoid_: Blocked (which is about a Task), critical, major

**Tidy-up**:
A true Finding about the change that is not Blocking and is cheap to fix, such as a document the change made false. It is fixed without another review.
_Avoid_: Polish, nit, minor

**Disposition**:
How a Finding ended: fixed, rejected or deferred, with the reason. A deferred one is real wrong behaviour older than the change, or a Blocking one that you put off, and becomes a Task when its Run ends. To reject or defer, at a Gate, what a review still calls Blocking is to **overrule** it, which only you can do.
_Avoid_: Mark, resolution (which is about Conflicts), status

**Page check**:
A look at what a change does to what a user sees, by an Agent other than its author that opens and uses the changed pages, not only reads the code or a picture. It gives Findings like any review. Pages it couldn't see are **unseen**, which is never a pass.
_Avoid_: UX review, visual review, screenshot review, design review (which is a design Workflow's own)

**Ready to merge**:
Said of a Run that reached its Workflow's Merge step with cdeck's own checks passed there, whether or not it then Merges: its review ended clean or you overruled it, and its tests passed on the very commit to be merged. A later commit ends it. A Run that ended before that step is **not ready to merge**; work with no Merge step in its Workflow, or done in a Session, is not judged.
_Avoid_: Ready alone (which is a Session's state), Completed (which says nothing of the work), approved, green

**Pattern**:
A few Steps that are often used together, already wired to one another, that you add to a Workflow in one go, such as a Gate with a Condition on its Answer.
_Avoid_: Recipe, snippet, macro, template (that is a Starting point)

**Starting point**:
A whole Workflow that cdeck ships, which a new Workflow file can begin as a copy of. Each says what it does and what it needs.
_Avoid_: Template, preset, example (when it is offered to start from)

**Draft**:
What is submitted for you to look over and takes no effect until you open it and save it. A Workflow Draft, from an Agent or you, is a new Workflow or a change to one. A Project Draft, from an Agent, is a Project's Kinds, Areas and Tracks as they would become.
_Avoid_: Proposal, suggestion, pending change

**Verify command**:
A command that a Workflow names on an Agent step. cdeck runs it in the Task's Worktree after the step's Agent has finished, and any failure is given back to the Agent to fix.
_Avoid_: check, hook, pre-commit, lint step

**Verify round**:
One Attempt of the Agent, started by cdeck because a Verify command failed, to fix what failed.
_Avoid_: fix loop, retry, Resolution

**Grant**:
A named block in a Workflow file that widens what the Agent steps naming it may reach. It may also point a tool's variables into the step's private cache, for the Agent and the Verify commands. A Step's Grants add up, and none may read a place known to hold credentials, cdeck's own files or a runtime directory.
_Avoid_: Permission, scope

**Sandbox**:
What cdeck runs the programs of a Run in: an Agent step's Agent, a Verify command, an MCP server. Each reaches what its own Grants add up to over a restrictive default, and nothing in the repository or your own settings widens it. Never an Agent's own built-in sandbox, which is that Agent's business.
_Avoid_: Containment, jail, isolation

**Sandbox backend**:
One way of providing the Sandbox, such as a process sandbox on this machine or a container. Every program of a Run goes through the same Sandbox, whichever backend provides it.
_Avoid_: Sandbox adapter, runtime

**MCP server**:
A program that gives an Agent step tools of its own, named in a Workflow file and given to the Agent steps that name it, never taken from a repository or your own Agent settings. cdeck treats it as untrusted, whatever its code, and contains it with Grants of its own, apart from its step's.
_Avoid_: Plugin, connector, tool server

**Gate**:
The kind of Step where a Run asks you, never anyone else, and waits in cdeck until you answer. cdeck also adds Gates of its own, which no Workflow lists and none can leave out: for a Combine step's Resolution, for an Escalate that moves a Task to another Track, and for a suggestion of Triage's (a Close suggestion or a Blocker suggestion).
_Avoid_: Human Gate, approval, pause

**Asking**:
Said of a Run whose Agent step, or whose Combine step's Agent, has questions only you can answer, and awaits your Answer. Not At a Gate, which is about a Gate. You may instead carry on without answering, which lets an Agent step succeed as it stands but fails a Combine step.
_Avoid_: Needs input (which is about a Session), waiting

**Answer**:
Your reply to a Gate or to an Asking Run. At a Gate it is one of the choices its Workflow lists, with a note if you add one, or, where a Combine step has a Resolution, `go` or `no`; to an Asking Run it is your own text. It is final.
_Avoid_: Approval (which lets a Run begin), decision, response

**Your words**:
What you said during a Run: your Answers with the questions they answered, your notes at its Gates and your Steering messages. Later steps that judge or fix go by them, and the latest wins.
_Avoid_: Instructions, feedback, history (which is what the steps did)

**Conflict**:
Two branches changing the same thing in ways git can't merge by itself.
_Avoid_: Clash, collision

**Parallel work**:
The other Tasks of the same Project that are not in Done and whose branches hold commits the default branch lacks, whether a Run or a Session made them. An Agent may be told of it; it never makes a Run wait.
_Avoid_: Concurrent work, Parallel Sessions (which is a Project's setting)

**Resolution**:
What an Agent made of the Conflicts a merge met, in a Combine step, as a Child Run took in its blockers' work, or as a Task's branch took in the default branch to be merged. A Combine step's counts only once you answer `go` at its Gate; a Child Run's counts at once, with no `go` and no Gate, and the Run's own tests, review and Merge step check it. A Merge step's is merged without you only once Verify commands or a check on GitHub passed on it.
_Avoid_: Fix, merge, Answer (which is yours)

**Put back**:
What cdeck does to a Task's branch when a Combine step, a Child Run's merging of its blockers, or a Resolution not yet pushed, fails, is cancelled or is answered `no` at its Gate: the branch goes back to where it was before cdeck merged onto it. Only cdeck's own merges are undone: a commit someone else added stays.
_Avoid_: Revert, roll back, reset

**Run**:
One carrying out of a Workflow, about exactly one Task for its whole life. A Workflow that comments on an Issue can only have a Run on a Linked Task, and no Run begins on a Task in Done. "Workflow Run" only where "Run" alone is unclear.
_Avoid_: Execution, job

**Dispatch**:
To begin a Run by hand: on one Task, or on several of the Next Column's at once with one confirmation, which begins a Run on each and keeps no record of them as a group.
_Avoid_: Start (which opens a Session), launch, batch (there is no such thing to open or Cancel)

**Approval**:
What lets a Run begin: your Dispatch, or, for a Trigger, your own adding of the Label in cdeck's pages, for the title and body cdeck held then, or, for a Child Run, your Answer at the Gate where you saw the list it came from or your confirming of Run children, or your taking on of a Task in Intake. A Run that sets a Task's first Assessment passes its own Approval on to one Run of its Track's Workflow, unless its own Approval was passed on to it, or the Step that set it had an Attempt on a local Backend, or it was begun by taking the Task on and the Track doesn't start then; any other change of Track from inside a Run, except to `human`, needs your Answer at a Gate. An Approval covers the Run's Merge step too. What cdeck, an Agent or anyone else does is never one.
_Avoid_: Permission, consent

**Unfinished Run**:
A Run that is Queued, Running, At a Gate, Asking or At a Join. A Task has at most one.
_Avoid_: Active Run

**Queued**:
Said of a Run, or its Agent step, that is waiting for its turn to run, for its Task's blockers to be in Done and merged, or for the Plan limits to fall below the threshold you set.
_Avoid_: Pending, waiting

**Queue**:
A Project's Queued Runs, in the order they will run: by Priority, and oldest first within one. One that cannot start for a reason of its own holds up no other, and a Run going straight on to a next step under the same limit as its last may go ahead of those of its own Priority or lower. It is not the Next Column.
_Avoid_: Backlog, task queue

**Priority**:
Which Queued Run gets a free place first: Urgent, High, Normal or Low. A Project sets one for each Track, Normal unless it says otherwise, and only you may set another on a single Task. An untriaged Task is Normal, and a Child Run has its Parent Run's unless you set one on the Child Task. It means the same in every Project. It never stops a running step, and a Run that needs no place holds back no other, whatever its Priority.
_Avoid_: Importance, severity, rank, weight

**Agent step limit**:
How many Agent steps that may change files may run at once in one Project, a cancelled one still stopping among them. Each Project has its own count. Sessions and read-only steps don't count.
_Avoid_: Cap, WIP limit (which is about Now), concurrency

**Read-only step limit**:
How many Agent steps that may not change files, and Model steps on Claude, may run at once in one Project, counted as for the Agent step limit but apart from it.
_Avoid_: Cap, concurrency

**Agent step ceiling**:
An optional limit on the steps under the Agent step limit and the Read-only step limit, counted together across all Projects, to protect this machine and the Plan. Where it leaves less room than they do, it is the one that holds.
_Avoid_: Global cap, global limit

**At a Gate**:
Said of a Run that has reached a Gate and awaits your Answer.
_Avoid_: Waiting on you (which is about a Session), paused

**At a Join**:
Said of a Parent Run that has reached a Join step and awaits its Child Runs.
_Avoid_: Waiting, blocked

**Child Run**:
A Run that another Run, its Parent Run, began on a Child Task. It works from the text cdeck wrote, not from later edits, and may not begin Child Runs of its own.
_Avoid_: Sub-run, nested run

**Run children**:
To begin, by hand, a Parent Run on a Parent Task that carries out its `ready-for-agent` Child Tasks in the order their blockers set, and combines their work onto the Parent Task's branch. Your confirmation is the Approval of exactly the children, text and blockers it showed, and of Merging the result if you chose that there.
_Avoid_: Dispatch (which begins a Run of a Workflow on one Task), run all

**Parent Run**:
A Run that began Child Runs. It stays about its own Task, and waits for them only at a Join step.

**Follow-on Run**:
The Run cdeck begins of the Workflow of a Task's new Track, when a Run ends by setting the Task's first Assessment or by changing its Track. It holds the Task's text as the Run before it did, with the Notes that Run wrote, its Carry-over Note among them, but no other Note added since. It runs with the model chosen at Dispatch, carried over from the Run before it, if one was chosen.
_Avoid_: Next Run, continuation

**Carry-over Note**:
The Note cdeck writes when a Run ends by setting or changing a Task's Track, for the Follow-on Run or, on `human`, for you: your Answers with the questions they answered, your notes at its Gates and your Steering messages from that Run, and why the Track changed. It tells the Follow-on Run to treat them as already said and not to ask them again, except to revisit one by name. A Run that asked you nothing and did not Escalate writes none.
_Avoid_: Handoff note (which a Session writes), answer log

**Completed**:
How a Run ends when it gets through its Workflow.

**Failed**:
How a Step ends when it doesn't do its job, which ends its Run as Failed too.

**Stopped by Plan limit**:
How an Agent step ends when the Agent could not go on because a plan limit was reached. It is a kind of Failed, which ends its Run, and carries the time the limit resets.

**Skipped**:
Said of a Step on a branch the Run did not take, of a Step whose `when` didn't match, or of a Merge step that was not allowed to Merge.

**Cancel**:
To end an unfinished Run before it gets through, by hand, or by cdeck when its Task reaches Done or is removed.
_Avoid_: Stop (which ends a Session)

**Cancelled with its Parent** (`parent_cancelled`):
A Child Run ended because its Parent Run was Cancelled, and not for a reason of its own. It is never retried on its own: its Run page points to the Parent Run.
_Avoid_: orphaned, cascade-cancelled

**Retry**:
To carry on a Failed or Cancelled Run, by hand, from the Step where it ended. Retrying a Parent Run cancelled At a Join also brings back the Child Runs its Cancel took with it, and the Parent waits At the Join for them again. A Child Run is never retried apart from its Parent while the Parent is not unfinished.
_Avoid_: Resume (which opens a Session), restart, re-run, rerun

**Attempt**:
One carrying out of an Agent step, a Model step, a Combine step's Agent or a Merge step's Agent. A Step has one, and another for each Retry, for each Answer to its questions, once if an Attempt on a local Backend fails, which then runs on Claude, and once if an Attempt of an Agent step with a fallback is Stopped by Plan limit, which then runs on the other Agent. A Combine step has none until a merge meets a Conflict, and a new one for each merge that does. A Merge step has none until a check fails where its Workflow allows fixing failed checks, and then one for each round. Each has its own conversation, record, cost and limits, and names the Backend and model it ran on, and its Thinking level where one was set.
_Avoid_: Try, execution

**Time limit**:
How many minutes an Attempt of an Agent step may run, counted from its start, before it is ended as `time_limit`. Set by the Workflow file or a Retry, and you may extend it while the Attempt runs, with **+15 min** or **+30 min**; a Retry then starts with the extended limit.
_Avoid_: Timeout, deadline, budget

**Backend**:
A named place, set only in cdeck's settings, where a Step's model runs: Claude's own service by default, or a local one such as Ollama. A Model step names a Backend, never its address, and a Workflow naming one that isn't set is invalid. Local Backends have a cap of their own and draw nothing on the Plan limits.
_Avoid_: Provider, endpoint, server, local model (which names the model, not where it runs)

**Steer**:
To send a running Agent step a Steering message. Only you can, in cdeck, and only while the step's current Attempt is running. It never widens what the step may do.
_Avoid_: Answer (which replies to a Gate or an Asking Run), prompt, nudge, interrupt

**Steering message**:
Your short text to a running Agent step, which the Agent reads once its current tool call finishes, without the step restarting. It is Delivered, or Not delivered if the Attempt ended first, and any later Attempt of the same Step is given it either way. Not an Answer: it starts no Attempt and settles nothing.
_Avoid_: Answer, comment, prompt

**Activity line**:
A one-line summary, written by a local Backend, of what a running Agent step is doing now. It is advisory: nothing acts on it, and it is never written on Claude.
_Avoid_: Status (which is a Step's or Run's state), summary, progress

**Accept**:
To let a Run carry on past an Agent step, a Combine step's Agent or a Merge step's Agent Attempt that failed only because branches or tags changed, taking those changes as they are.
_Avoid_: Approve (Approval lets a Run begin), ignore

**Trigger**:
A rule in a Workflow, that a Task gaining a Label you add in cdeck begins a Run without a Dispatch, on a Linked or a Local Task. Adding a Label the Task already has fires only if an Agent, cdeck or the copy of an Issue's labels had set it, which makes it yours. A Label that an Agent or cdeck set, a copied one, or one added on GitHub never counts.
_Avoid_: Webhook, event

### Desk

**Desk**:
The single place, shared across Projects, that lists the Runs and Sessions that need you, the Runs in progress, and finished work for you to review. A Child Run is listed under its Parent Run, except when it needs you. Last, and apart from what needs you, it says which Projects have Tasks in Intake. Not the Inbox, which holds Ideas.
_Avoid_: Inbox, queue (a Project's Queued Runs), dashboard, home

**Needs you**:
Said of a Desk item that waits on you: a Session that is Waiting on you, or a Task whose latest Run is At a Gate, Asking, Failed, Cancelled by something other than you or than the cancelling of the Run it was blocked by, or not ready to merge after a Step that changes files, with no commit since and not ended by your Answer at a Gate. A Failed, Cancelled or not ready one stays until its Task has a newer Run, and is not listed while its Task is in Done.
_Avoid_: Waiting on you (which is about a Session alone), attention, blocked

**In progress**:
Said of a Desk item whose Run is Running or At a Join.
_Avoid_: Working (a Session state), active, running

**Queued** (Desk section):
Said of a Desk item whose Run is Queued. It is listed under its own section, which starts folded, not under In progress.

**To review**:
Said of a Desk item whose Task's latest Run Completed after reaching a Step that changes files, or is not ready to merge yet does not need you for it, until the Task reaches Done or a newer Run begins. A Child Run is never listed so: its Parent Run is.
_Avoid_: Done (a Column), finished, ready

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
