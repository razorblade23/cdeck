# Workflow spec

What cdeck's Workflow engine does, in one place, for whoever slices it into issues or builds a slice. It holds no decision of its own: each section says where the decision was made. Terms are those of `GLOSSARY.md`; reasons are in the ADRs. Where this and an ADR differ, the ADR wins, and this should be corrected.

The reference pipeline every decision was tested against is the real one: `/triage` then `/implement` on cdeck's own Issues and labels.

## Build order

Each slice is one end to end, and leaves cdeck working.

1. **Tracer bullet.** Load and validate Workflow files, list them for a Task, Dispatch a one-step Workflow whose read-only Agent step triages the Task's Issue, and show its structured result. It takes in Run and Step storage, the supervisor and the Claude Code adapter with its sandbox profile (ADR-0019, ADR-0013), a minimal Dispatch sheet and the Run drawer.
2. **Condition, Issue and Notify steps**, with `fails_on`, Cancel, Retry, restarts and Notifications. The triage pipeline then runs to its needs-input branch.
3. **The file-changing Agent step** (`/implement`): Worktree only, the cap of one Agent step, waiting for a Task's Session, the branch, tag and nested configuration checks, and Accept.
4. **Plan limits:** recording per attempt, Stopped by Plan limit and the optional hold (ADR-0017).
5. **Gates** and the `◆ n` button (ADR-0016).
6. **Label Triggers** in Sync (ADR-0018).

Confirming that a Plan limit hit is detected waits for a real one, and is a standing follow-up, not a slice.

## Concepts

- **Workflow, Step, Run, Dispatch, Approval, Trigger, Gate, Answer, Attempt** and the Run and Step states are in `GLOSSARY.md`. A Run is about exactly one Task, Linked or Local, and never one in Done. A Task has at most one unfinished Run.
- A Run never moves a Card, counts toward the WIP limit or stops a Session (ADR-0012).
- Agent steps are not Sessions (ADR-0011) and run through a supervisor and an adapter (ADR-0019, ADR-0015).

## Workflow files (ADR-0014)

- YAML in `~/.config/cdeck/workflows/*.yaml` or `*.yml`, never read from a repository. The file name without its extension identifies the Workflow (where both `x.yaml` and `x.yml` exist, only `x.yaml` is read); `name` is shown; `version: 1` is required.
- `projects:` lists Projects by name. It is required, there is no "all", and an unknown name is an error.
- Plain data, described by one JSON Schema that cdeck publishes. Unknown keys are errors. `description:` holds anything worth keeping.
- An invalid file is listed with its error and can't be Dispatched, with no fallback to an older version. Files are read when listed and at Dispatch, and a Run keeps the copy it began with.
- A file with an Issue step or `{{ issue }}` is refused at Dispatch on a Local Task. A file with a file-changing Agent step is refused where Parallel Sessions are off (ADR-0012).

### Steps

A tree. Every Step has a unique `id` and a `type`: `agent`, `condition`, `issue`, `notify` or `gate`.

- **agent:** optional `skill:` and an inline `prompt:`; `changes_files` (true unless said); `output:`, a JSON Schema with a top-level object, where a field a Condition reads is a required `enum`; `grants:` names; `limits` and `model`. A step fails on `fails_on`, such as `{outcome: [blocked]}`, besides the failures cdeck finds itself.
- **condition:** `value:` names one earlier value, matched exactly against `cases:`, with a required `otherwise` (it may be empty). No expressions. After a branch the Run carries on with what follows the Condition. There are no jumps and no `end`.
- **issue:** adds or removes labels and posts a comment on the Task's Issue, literal labels only, and nothing else (ADR-0010).
- **notify:** sends its message, naming the Task.
- **gate:** `message` and `answers` (at least one, no default), both required. Later Steps read `{{ <gate>.answer }}` and `{{ <gate>.note }}` (ADR-0016).

### Grants and values

- Everything that widens an Agent step sits in a named `grants:` block in the same file: domains, read paths, web tools, Unix sockets and the command timeout, machine-specific paths included. A Step's grants add up. Nothing can turn the sandbox off, add MCP servers, hand over credentials or remove the time or spend limit (ADR-0013).
- `{{ ... }}` is a plain reference: `issue`, `task.title`, `<step>.<field>`. No filters or logic. It may name only a Step certain to have run. Lists render one item per line. The Issue text appears only where `{{ issue }}` is written.

### Triggers (ADR-0018)

A Trigger names one label and is live unless `enabled: false`. Sync compares an Issue's labels with those stored on its Task: a gain fires, a stored label never does, and cdeck's own label writes never do. Rules on repeats, drops, clashes, many at once, downtime and the Project's first Sync are in the ADR.

In the file it is the top-level `trigger: {label: needs-triage}`, with `enabled: false` to switch it off; one per file, no other keys.

## Starting and ending a Run

- **Approval** is your Dispatch, or a label you added yourself for a Trigger. The Run gets the Issue's title, body and visible Comments as approved, refuses if they changed before cdeck read them, and keeps that copy (ADR-0013).
- Only Issue steps write to GitHub, and a Sync follows each (ADR-0010, ADR-0003).
- A Run is Queued, Running, At a Gate, Completed, Failed or Cancelled. A failed Step fails the Run, with no "continue on error". Retry and Accept are by hand and count as Approval. Nothing is retried automatically (ADR-0015, `GLOSSARY.md`).
- cdeck notifies you when a Run reaches a Gate, fails, or is Cancelled by something other than you, and when a Notify step runs. Following one opens that Run's drawer.
- A Task reaching Done, or being deleted or Dismissed, Cancels its Run. A Project with an unfinished Run can't be archived or have its working directory changed.

## Agent steps

- The interface, record and supervisor are ADR-0019. Containment, the profile and what a step may reach are ADR-0013. When one waits, which Worktree it uses and the cap are ADR-0012. Survival of restarts and storage are ADR-0015.
- Cost, tokens and Plan limit readings per attempt, the optional hold and Stopped by Plan limit are ADR-0017.
- A step has no Session state and leaves the Handoff note alone. You can Resume its conversation in a Session only after its Run has ended, after a confirmation (ADR-0011, ADR-0013).

## Screens

- **Dispatch:** a `▷ Workflow` button on the Card, hidden while the Task has an unfinished Run or is in Done. It lists the Workflows that name the Task's Project, and an unusable one stays, disabled, with its reason. Picking one opens a sheet of the Step outline and the text you approve, then **Dispatch**.
- **Run drawer:** over the board, full screen on a phone. Header with the Task, Workflow and Run state, Cancel Run (after a confirmation) and a picker of earlier Runs. A timeline in order, a Condition as "took *branch*", Steps not reached hidden unless asked for. An Agent step has a fold per attempt with time and spend against its limits, the read-only log and the reason it failed. A notice to review the code of a Run that reached implement like a stranger's pull request.
- **Pinned at the bottom** is what needs you: a Gate (message, answers, optional note, a warning that is not blocking if the Issue changed), or Failed or Cancelled (the reason, **Retry from** with limits to raise, and **Accept** with each ref's old and new value).
- **Card:** an amber banner At a Gate, a red one when Failed, the Step's name while Queued or Running, a quiet "Last Run" line otherwise. **Header:** `◆ n`, only while Runs need you.

## The reference pipeline

1. A `/triage` Agent step returns the outcome as structured output, with propose-only writes.
2. A Condition on its category. `ready_for_human`, `wontfix` and `blocked` only notify. The category Condition sits inside both writing branches.
3. Needs input: an Issue step comments the questions and relabels `needs-info`, a Notify step sends a Notification, and the Run is Completed. A reply gets a new Run.
4. Otherwise a Gate asks you to post the brief and implement it. On "go", Issue steps write the labels and brief, and an `/implement` Agent step takes the brief through `{{ triage.comment }}`. On "no", nothing is written.

The files written by hand in the prototypes (`prototype/definition-208`) are the starting point, and are not to be merged.

## Not in this spec

A builder UI, a block plugin registry, library features such as import and export, arbitrary DAGs, webhook triggers, and sharing or untrusted files. The file format is kept fit for a builder to read and write later.
