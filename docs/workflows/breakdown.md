# Breaking down big Tasks

How a Breakdown takes one big Task, a Linked Task or a Local one, to one reviewed, combined branch, with you answering rounds of questions and approving at two Gates, and Agents doing the rest. [`breakdown.yaml`](breakdown.yaml), the Workflow you pick for the Track of large work (Effort `large`, say) in [Tracks](tracks.md), is the parent and [`implement.yaml`](implement.yaml) is what each Child Run carries out. The Child Tasks are made by a Task step with `create` ([ADR-0036](../adr/0036-cdeck-owns-the-work-and-github-is-an-intake.md), which took over from the Issue step that made Sub-issues on GitHub, [ADR-0023](../adr/0023-an-issue-step-may-create-sub-issues-from-a-list-you-approved.md)), and the Child Runs are in [ADR-0024](../adr/0024-a-run-may-begin-child-runs-that-a-gate-approved.md).

The plan is left in cdeck, not in the repository's Issues: each item becomes a Local Task under the Task the Run is on, with the blockers the plan gave it, and so has no Card of its own on the board while it is in Later. The spec is added as a Note on the Task, which stays in cdeck. Nothing is written to GitHub.

## The idea

A large Task goes in, already routed here by [Triage](README.md#triageyaml). It is first grilled: an Agent asks you rounds of questions, each with a recommended answer, until the design is settled, much as `/grill-with-docs` does in a conversation. A spec is written from your answers, then the Child Tasks from the spec, mirroring `/to-spec`, `/to-tickets` and `/implement-spec`. The spec begins with a Goal and ends with what is out of scope. Each Child Task says the Goal of the whole and what it leaves alone, which binds only its own Run: the combined branch is judged against the spec. What comes out is one branch that holds the work of every Child Task, ready for you to review and open as one Pull request. Each Child Task is built on its own branch first, and a Combine step merges them. If the grilling shows the Task isn't large after all, the Agent escalates to another Track instead.

Your attention goes to three places, and two more only if something needs you:

1. **Questions.** The grilling is where most of them come: round after round, each question with a recommended answer (ADR-0021), and one press on "Go with recommended" is the usual reply. The spec and decompose steps ask only if something can't be decided. Carry on without answering and the step goes on with the decisions it has.
2. **The spec Gate.** You read what will be built before anything is planned on it.
3. **The plan Gate.** You read the list of Child Tasks before any of them is created or worked on. Your `go` here is the Approval for every Child Run (ADR-0024).
4. **The Gate after a Conflict.** If an Agent had to resolve Conflicts as the branches were combined, you judge [what it made of them](using.md#gates-and-answers) before the review begins (ADR-0038).
5. **The Gates after the review.** Only if something still blocks after the third Pass (`wrong`, `defer` or `stop`), or the Page check could not see a page (`looked` or `stop`).

Everything else, including labelling, noting the spec, creating Child Tasks, running the children in order and waiting for them, happens without you. What doesn't change is the safety model. Agent steps stay sandboxed with no GitHub access (ADR-0013), a Task step writes to cdeck only, and only an Issue step's comment is written to GitHub (ADR-0010, narrowed by ADR-0036), only you open Pull requests, unless the Project and the [Tracks](tracks.md#may-merge-without-you) let a Merge step merge the one for the combined branch (ADR-0020, ADR-0042, ADR-0088), and the Plan limits cap the volume (ADR-0017).

## The stages

| Stage | Step kind | In `breakdown.yaml`? |
| --- | --- | --- |
| Grill: rounds of questions that settle the design, the terms and the ADR-worthy decisions | Agent, read-only, `ask:` | Yes |
| Spec: the Task and the decisions as a spec | Agent, read-only, `ask:` | Yes |
| Spec Gate, then note the spec on the Task | Gate, Task | Yes |
| Decompose: the spec as small, testable Child Tasks with blockers | Agent, read-only, `ask:` | Yes |
| Plan Gate | Gate | Yes |
| Create the Child Tasks | Task with `create:` | Yes |
| Implement each Child Task in its own Worktree | Delegate | Yes |
| Wait for all of them | Join | Yes |
| Combine the children's branches onto the Parent Task's branch, with an Agent resolving any Conflicts | Combine with `resolve:` | Yes |
| Gate on what the Agent resolved, only if it did | Gate | No, cdeck adds it |
| One plain review of the combined branch against the spec, in Pass 1 only; it reports and judges nothing for good | Agent, read-only | Yes |
| The orchestrator: in Pass 1 it runs the two-axis `code-review` skill, then judges every finding by one bar, keeps the one list and briefs one fixer; later it settles that list | Agent, read-only, `ask:` | Yes |
| Use the changed pages in the running app, where a page changed | Agent, read-only | Yes |
| Stop and tell you where a child was Cancelled, before anything is reviewed | Condition with a Guard | Yes |
| Fix what blocks, from the briefs, and commit; the reviews and the fix are a Repeat of at most three Passes, Pass 3 only checking | Repeat, Agent, `ask:` | Yes |
| Where something still blocks or a page couldn't be seen, ask you; then fix the tidy-ups that are left | Task, Gate, Agent | Yes |
| Run the repository's full test suite once on the branch, after the review is over, and report | Agent | Yes |
| Write the Pull request's description from the diff and everything the Runs did | Agent, read-only, `pull_request:` | Yes |
| Say whether the Run is ready to merge, and merge the Pull request if the Project and the Task's Track let it merge | Merge | Yes |
| Tell you it's ready | Notify | Yes |

Triage is its own Workflow, `triage.yaml`. Triage only describes a Task: a small one gets its `small` Track's Workflow, as your Project's rules say, and only a Task the rules send here begins this one.

## The files

Two files, both in `~/.config/cdeck/workflows/`, and three skills in `~/.claude/skills/`: [`breakdown-grill`](skills/breakdown-grill/SKILL.md), [`breakdown-spec`](skills/breakdown-spec/SKILL.md) and [`breakdown-tickets`](skills/breakdown-tickets/SKILL.md), automation-adapted copies of the `mattpocock-skills` ones (MIT, see [`skills/LICENSE`](skills/LICENSE)). They are read-only: the grill step returns the glossary terms and ADRs it would write in `decisions` rather than writing them, and the spec lists them for the Child Tasks that introduce them. Each Child Run keeps `/implement`. `implement.yaml` is what each Child Run carries out on its Child Task: one `/implement` Agent step whose prompt tells it to commit its work (a Child Run that commits nothing Fails with `nothing_committed`) and to [check it itself](README.md#the-authors-own-check) before it returns, and a Notify. It has no Delegate step. Both files are `version: 2` ([ADR-0063](../adr/0063-workflow-version-2-adds-guards-and-a-bounded-repeat.md)). `implement.yaml` has no fork to flatten. `breakdown.yaml` is a flat list, with a Guard wherever the version 1 file only notified and stopped, and a Repeat of the review and its fix. It is the parent, shown here shortened (the file has the full prompts and outputs):

```yaml
version: 2
name: breakdown
projects: [cdeck]

steps:
  - id: grill
    type: agent
    skill: breakdown-grill
    changes_files: false
    prompt: |
      Grill the Task until its design is settled. Nobody can answer you while you work:
      return needs_info with the round of questions, a recommended answer with each, and you
      are run again with the answers. `decisions` holds every decision settled so far.
      If the Task is not large after all, return escalate with the Effort it needs.
      {{ task }}
    output: { ... outcome: [done, needs_info, escalate], required: [outcome, decisions, questions, reason] ... }
    ask: { when: { outcome: [needs_info] }, questions: questions }
    assess: { when: { outcome: [escalate] }, effort: effort, kind: kind, reason: reason }

  - id: spec
    type: agent
    skill: breakdown-spec
    changes_files: false
    prompt: |
      Write the spec for the Task from the decisions: ...
      {{ task }}
      {{ grill.decisions }}
    output: { ... outcome: [done, needs_info], required: [outcome, spec, questions] ... }
    ask: { when: { outcome: [needs_info] }, questions: questions }

  - id: spec-gate
    type: gate
    message: "{{ task.title }}: the spec is ready. Note it on the Task and plan the work?"
    answers: [go, no]
    guard:
      when: { answer: [go] }
      otherwise: "You answered {{ spec-gate.answer }}: the spec was not noted and nothing was planned."

  - { id: post-spec, type: task, note: "{{ spec.spec }}", category: spec, supersedes: true }

  - id: decompose
    type: agent
    skill: breakdown-tickets
    changes_files: false
    prompt: |
      Split the spec into Child Tasks an Agent can each finish and test alone.
      Give each a title, a body with its acceptance criteria, and `blocked_by`
      (the indexes of the earlier items it builds on, if any).
      Each body must stand alone: its acceptance criteria and the context it needs.
      {{ spec.spec }}
    output: { ... outcome: [done, needs_info], required: [outcome, subtasks, questions] ... }
    ask: { when: { outcome: [needs_info] }, questions: questions }

  - id: plan-gate
    type: gate
    message: "{{ task.title }}: the Child Tasks are in this Run's decompose step. Approve the plan? ..."
    answers: [go, no]
    guard:
      when: { answer: [go] }
      otherwise: "You answered {{ plan-gate.answer }}: no Child Task was created."

  - id: create-subtasks
    type: task
    create: { from: decompose.subtasks, add: [ready-for-agent] }
  - id: build
    type: delegate
    tasks: create-subtasks
    workflow: implement
    approved_by: plan-gate
    resolve: {}
  - id: wait
    type: join
    delegate: build
  - id: combine
    type: combine
    join: wait
    resolve: {}

  # Where a child was Cancelled, the Run ends here: nothing is reviewed, fixed or tested.
  - id: told
    type: condition
    value: wait.outcome
    cases: { completed: [] }
    otherwise: []
    guard:
      when: { value: [completed] }
      otherwise: "Combined into {{ combine.branch }}. These Child Tasks were cancelled and are not in it:\n{{ combine.left_out }}\nNothing was reviewed or merged: it needs you."

  - id: polish
    type: repeat
    max: 3
    last_pass: check_only
    until:
      - { value: review.verdict, in: [clean] }
      - { value: page-check.verdict, in: [clean] }
    steps:
      - id: plain
        type: agent
        when: { value: polish.pass, in: [1] }
        changes_files: false
        model: sonnet
        thinking: high
        keep_model: true
        prompt: |
          Review the combined branch against the spec and report every finding. Change nothing.
          {{ spec.spec }}
          {{ wait.summaries }}
          {{ your_words }}
        output: { ... required: [report] ... }
      - id: review
        type: agent
        skill: mattpocock-skills:code-review
        changes_files: false
        model: opus
        thinking: medium
        keep_model: true
        findings: findings
        prompt: |
          In Pass 1, run code-review, then judge the findings of both reviews by the bar. From Pass 2 on,
          settle your list and read what the fix changed.
          {{ spec.spec }}
          {{ wait.summaries }}
          ## Conflicts an Agent resolved
          {{ combine.resolved }}
          {{ your_words }}
          {{ plain.report }}
          {{ review.findings }}
          {{ fix.summary }}
        output: { ... required: [verdict, findings, tidy_ups, brief, page_check, head, note, questions, reason] ... }
        ask: { when: { verdict: [needs_info] }, questions: questions }
        assess: { when: { verdict: [escalate] }, kind: kind, reason: reason }
        guard:
          when: { verdict: [clean, fix] }
          otherwise: "Combined into {{ combine.branch }}. The review waits on your decisions. Nothing was merged: ..."
      - id: page-check
        type: agent
        when: { value: review.page_check, in: [needed] }
        changes_files: false
        findings: findings
        prompt: "Use the changed pages in the running app ... {{ spec.spec }} ... {{ wait.summaries }}"
        output: { ... required: [findings, verdict, pages, unseen, brief, checked] ... }
      - id: fix
        type: agent
        changes_files: true
        grants: [python, node, tests]
        limits: { minutes: 60, usd: 10 }
        prompt: |
          Fix every item of the briefs on the branch you are on, and commit. Do not push.
          Run only the tests your change affects, never the full suite.
          {{ spec.spec }}
          {{ review.brief }}
          {{ page-check.brief }}
        output: { ... outcome: [fixed, partial, needs_info], required: [outcome, summary, questions, pages] ... }
        ask: { when: { outcome: [needs_info] }, questions: questions }

  # What still blocks after the third Pass, and a page nobody could see, wait for you.
  - { id: stuck-note, type: task, when: { value: polish.met, in: [false] }, note: "{{ review.findings }} ...", category: report }
  - id: overrule
    type: gate
    when: { value: polish.met, in: [false] }
    message: "... the review still blocks after {{ polish.pass }} Passes. ..."
    answers: [ { answer: wrong, findings: rejected }, { answer: defer, findings: deferred }, { answer: stop } ]
    guard: { when: { answer: [wrong, defer] }, otherwise: "You stopped it at the review. Nothing was merged." }
  - id: look
    type: gate
    when: { value: page-check.pages, in: [unseen] }
    message: "... the Page check could not see everything. {{ page-check.unseen }} ..."
    answers: [looked, stop]
    guard: { when: { answer: [looked] }, otherwise: "You stopped it at the Page check. Nothing was merged." }
  - id: tidy
    type: agent
    when: { value: review.tidy_ups, in: [some] }
    model: sonnet
    prompt: "Fix the tidy-ups that are left ... {{ review.findings }}"
    output: { ... required: [answers] ... }
    settles: { findings: review, from: answers }
  - id: suite
    type: agent
    prompt: "Run the full test suite once ..."
    output: { ... outcome: [passed, failed, not_run], required: [outcome, summary] ... }
    fails_on: { outcome: [not_run] }
    guard:
      when: { outcome: [passed] }
      otherwise: "Combined into {{ combine.branch }}. Review {{ review.verdict }}, full test suite {{ suite.outcome }}. Nothing was merged: it needs you."
  - id: describe
    type: agent
    skill: mattpocock-skills:pr
    model: haiku
    changes_files: false
    prompt: "Write the description of the Pull request ... {{ task }} ... {{ history }}"
    output: { ... required: [description] ... }
    pull_request: { body: description }
  - id: merge
    type: merge
    reviewed: [review.verdict, page-check.verdict]
    tested: suite.outcome
    resolve: {}
    fix_checks: { grants: [python, node, tests] }
  - id: tell-merged
    type: notify
    message: "... Merged, or waiting for your review if the Project or the Task's Track doesn't let it merge."
```

A list of entries, as `combine.combined` and `combine.left_out` are, is written one `#<issue number> <title>` to a line for a Sub-issue and one `T-<number> <title>` for a Child Task. In `combine.resolved` the files follow on the same line, and with no Conflict it is empty, which the review's prompt explains. Templates have no filters or `if`, so the Notification that names the left-out Child Tasks is the Guard of a Condition on the Join's `outcome`: only a Cancelled child is left out, and `some_cancelled` is how the Join says so. Its Guard is read before a branch is taken, so its one case, `completed`, is empty. A template may name only Steps certain to have run, so after the Repeat the messages read `review`, the last Pass's, and not `fix`, which a clean review in Pass 1 Skips. Likewise the plan Gate's message can't count the list. At a Gate that a Delegate step names in `approved_by`, cdeck itself shows the child Workflow (`implement`) and the list as it will be written, so the message needn't. `wait.summaries` is the Join's `summaries` (see the [spec](spec.md#joining-adr-0024)).

## What is built, and what is not

All of the stages above are built: one `go` at the plan Gate creates the Child Tasks, runs each in its own Worktree, one child at a time, and waits for them. A Parent Run waiting on its children is At a Join. A Combine step ([ADR-0029](../adr/0029-a-combine-step-merges-the-child-runs-branches-onto-the-parent-tasks-branch.md)) then merges the Completed children's branches onto the Parent Task's branch, in the Parent Task's Worktree, which it makes if the Task has none. A Cancelled child is left out and listed in `combine.left_out`, which the Notification of the `told` Guard lists. Where a merge meets a Conflict, an Agent with no Grants [resolves it](spec.md#letting-an-agent-resolve-conflicts-adr-0038) and the Run waits At a Gate for your `go`; `no` puts the branch back and fails the step. A copy of the file you made before it had `resolve: {}` fails at a Conflict, as cdeck never changes your copies: add that line to the Combine step to opt in. The combined branch is then reviewed and fixed in the Repeat [`polish`](README.md#breakdownyaml), of at most three Passes: a plain review in Pass 1, the orchestrator's review with the two-axis skill, a Page check where a page changed, and one fixer for what blocks ([ADR-0070](../adr/0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md), [ADR-0045](../adr/0045-workflow-reviews-are-an-orchestrator-that-runs-the-two-axis-review-and-briefs-one-fixer.md), [ADR-0046](../adr/0046-the-breakdown-fixes-review-findings-in-one-parent-step.md)). No Gate comes before the fix: your `go` at the plan Gate covers it. The Child Runs are told not to run `code-review` (`implement.yaml` has no review of its own), so review is paid for once. Where a child was Cancelled, the Run ends before the review, with a Notification that lists the Child Tasks left out, so the Run never rebuilds a Cancelled child's work and you finish in a Session on the Parent Task.

After the Repeat, a Gate asks you about what still blocks or a page nobody could see, the tidy-ups are fixed, and the full test suite is run once on the branch (the Child Runs run only the tests their change affects), failures being reported and not repaired. A [Merge step](spec.md#merging-adr-0042) then says whether the Run is [ready to merge](spec.md#ready-to-merge-adr-0073), and merges the one Pull request for the whole Breakdown if the Project's **Let Runs merge without you** is on and the Task's Track, and the Track of each Task whose work is on the branch, [may merge without you](tracks.md#may-merge-without-you); otherwise it is Skipped, and you open and merge the Pull request yourself. A review that waits on your decisions, a `stop` at a Gate or a suite that `failed` ends the Run Completed through a Guard, the later Steps Skipped, and nothing is merged. A suite that could not be run (`not_run`) instead fails the `suite` step and the Run, and you **Retry from** `suite`. A `fix` step that fails (its limits, the checks after a step that changes files) fails the Run, which you can Retry, as any Failed step. `implement.yaml` has no Merge step, so the Child Runs never merge: their work reaches the default branch through the Parent Run's Pull request. The Combine step needs Parallel Sessions on, as a file-changing step does, so a Breakdown needs them even where only its parent's steps would run.

Each is its own decision, for later:

- A plan Gate answer that reruns decompose with your note.
- Running children side by side, which needs lifting ADR-0012's cap of one Agent step.
- Fixing one finding per step.

## Decisions on the open questions

- **The spec stays a Note only.** It lives as a Note on the Task and in the parent Run's `spec` output, not as a file on any branch. The Parent Task has no branch until the Combine step gives it one, and each Child Task body stands alone, so a Child Run never needs the spec.
- **Any number of blockers per item.** An item names the earlier items it builds on, one index or a list. The Task step makes them all blockers, and a Child Run starts from the work of all of them: its branch starts at the first one's and the others are merged in (see [Delegating](spec.md#delegating-adr-0024)). A conflict between two of them is resolved by an Agent, in a step cdeck adds ("Merging blockers"), because the Delegate step has `resolve: {}` and no Gate follows (ADR-0049); where it can't, or the files are protected, that Child Run Fails with `blockers_conflict` and you resolve it in a Session on its Task and Retry. A copy of the file you made before it had `resolve: {}` on the Delegate step fails there: add that line to opt in.
- **The Join waits on an Asking child.** The child's own Notification is how you are asked. Only a Failed child holds the Join, and any Cancelled child counts toward `some_cancelled`.
