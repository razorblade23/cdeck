# Breaking down big Tasks

How a Breakdown takes one big Task, a Linked Task or a Local one, to one reviewed, combined branch, with you answering rounds of questions and approving at two Gates, and Agents doing the rest. [`breakdown.yaml`](breakdown.yaml), the Workflow you pick for the Track of large work (Effort `large`, say) in [Tracks](tracks.md), is the parent and [`implement.yaml`](implement.yaml) is what each Child Run carries out. The Child Tasks are made by a Task step with `create` ([ADR-0036](../adr/0036-cdeck-owns-the-work-and-github-is-an-intake.md), which took over from the Issue step that made Sub-issues on GitHub, [ADR-0023](../adr/0023-an-issue-step-may-create-sub-issues-from-a-list-you-approved.md)), and the Child Runs are in [ADR-0024](../adr/0024-a-run-may-begin-child-runs-that-a-gate-approved.md).

The plan is left in cdeck, not in the repository's Issues: each item becomes a Local Task under the Task the Run is on, with the blockers the plan gave it, and so has no Card of its own on the board while it is in Later. The spec is added as a Note on the Task, which stays in cdeck. Nothing is written to GitHub.

## The idea

A large Task goes in, already routed here by [Triage](README.md#triageyaml). It is first grilled: an Agent asks you rounds of questions, each with a recommended answer, until the design is settled, much as `/grill-with-docs` does in a conversation. A spec is written from your answers, then the Child Tasks from the spec, mirroring `/to-spec`, `/to-tickets` and `/implement-spec`. What comes out is one branch that holds the work of every Child Task, ready for you to review and open as one Pull request. Each Child Task is built on its own branch first, and a Combine step merges them. If the grilling shows the Task isn't large after all, the Agent escalates to another Track instead.

Your attention goes to three places, and a fourth only if the children's branches conflict:

1. **Questions.** The grilling is where most of them come: round after round, each question with a recommended answer (ADR-0021), and one press on "Go with recommended" is the usual reply. The spec and decompose steps ask only if something can't be decided. Carry on without answering and the step goes on with the decisions it has.
2. **The spec Gate.** You read what will be built before anything is planned on it.
3. **The plan Gate.** You read the list of Child Tasks before any of them is created or worked on. Your `go` here is the Approval for every Child Run (ADR-0024).
4. **The Gate after a Conflict.** If an Agent had to resolve Conflicts as the branches were combined, you judge [what it made of them](using.md#gates-and-answers) before the review begins (ADR-0038).

Everything else, including labelling, noting the spec, creating Child Tasks, running the children in order and waiting for them, happens without you. What doesn't change is the safety model. Agent steps stay sandboxed with no GitHub access (ADR-0013), a Task step writes to cdeck only, and only an Issue step's comment is written to GitHub (ADR-0010, narrowed by ADR-0036), only you open Pull requests, unless the Project lets a Merge step merge the one for the combined branch (ADR-0020, ADR-0042), and the Plan limits cap the volume (ADR-0017).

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
| Review the combined branch against the spec: the two-axis `code-review` skill, run by an orchestrator Agent that judges each finding and briefs one fixer | Agent, read-only, `ask:` | Yes |
| Fix what the review marked fix, from its brief, where no child was Cancelled, and commit | Agent, `ask:` | Yes |
| Review the fixed branch again, once, the same way | Agent, read-only, `ask:` | Yes |
| Run the repository's full test suite once on the branch (after the fix, where there was one), and report | Agent | Yes |
| Merge the Pull request, where nothing was left out, the last review was clean and the suite passed, if the Project lets Runs merge | Merge | Yes |
| Tell you it's ready | Notify | Yes |

Triage is its own Workflow, `triage.yaml`. Triage only describes a Task: a small one gets its `small` Track's Workflow, as your Project's rules say, and only a Task the rules send here begins this one.

## The files

Two files, both in `~/.config/cdeck/workflows/`, and three skills in `~/.claude/skills/`: [`breakdown-grill`](skills/breakdown-grill/SKILL.md), [`breakdown-spec`](skills/breakdown-spec/SKILL.md) and [`breakdown-tickets`](skills/breakdown-tickets/SKILL.md), automation-adapted copies of the `mattpocock-skills` ones (MIT, see [`skills/LICENSE`](skills/LICENSE)). They are read-only: the grill step returns the glossary terms and ADRs it would write in `decisions` rather than writing them, and the spec lists them for the Child Tasks that introduce them. Each Child Run keeps `/implement`. `implement.yaml` is what each Child Run carries out on its Child Task: one `/implement` Agent step whose prompt tells it to commit its work (a Child Run that commits nothing Fails with `nothing_committed`), and a Notify. It has no Delegate step. Both files are `version: 2` with the shape they had as version 1: the Guards and the Repeat step are not used, because the review, its fix and its recheck are ids that your own copies and tests may name, and a Repeat would run a second fix where the file stops after the recheck. `breakdown.yaml` is the parent, shown here shortened (the file has the full prompts and outputs):

```yaml
version: 2
name: breakdown
projects: [cdeck]
trigger: { label: agent }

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
    message: "{{ task.title }}: spec ready. Post it and plan the work?"
    answers: [go, no]

  - id: spec-decided
    type: condition
    value: spec-gate.answer
    cases:
      go:
        - { id: post-spec, type: task, note: "{{ spec.spec }}" }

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
          message: "{{ task.title }}: the Child Tasks are listed above. Create and run them?"
          answers: [go, no]

        - id: plan-decided
          type: condition
          value: plan-gate.answer
          cases:
            go:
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
              - id: review
                type: agent
                skill: mattpocock-skills:code-review
                changes_files: false
                model: opus
                limits: { minutes: 30, usd: 5 }
                prompt: |
                  Review the combined branch with the code-review skill and judge each finding:
                  fix, reject or defer. `brief` covers only what is marked fix.
                  {{ spec.spec }}
                  {{ wait.summaries }}
                  ## Conflicts an Agent resolved
                  Each line below is a Child Task whose branch conflicted as it was merged, with the
                  files an Agent resolved or changed for it. With no line, there was no Conflict.
                  Look closely at those files: the work of every Child Task that changed them must
                  still be there, and work together.
                  {{ combine.resolved }}
                output: &review-output { ... verdict: [clean, fix, needs_info, escalate], required: [verdict, brief, judgement, standards, spec, questions, reason] ... }
                ask: { when: { verdict: [needs_info] }, questions: questions }
                assess: { when: { verdict: [escalate] }, kind: kind, reason: reason }
              - id: told
                type: condition
                value: wait.outcome
                cases:
                  some_cancelled:
                    - { id: suite-left-out, type: agent, prompt: &suite-prompt "Run the full test suite once ..." }
                    - id: tell-left-out
                      type: notify
                      message: "... these Child Tasks were cancelled and are not in it:\n{{ combine.left_out }} ..."
                otherwise:
                  # Each path runs the full test suite once, with the same prompt.
                  - id: reviewed
                    type: condition
                    value: review.verdict
                    cases:
                      clean:
                        - { id: suite, type: agent, prompt: *suite-prompt }
                        - id: tested
                          type: condition
                          value: suite.outcome
                          cases:
                            passed:
                              - id: merge
                                type: merge
                              - id: tell-merged
                                type: notify
                                message: "... If the Project lets Runs merge without you, the Pull request was merged ..."
                          otherwise:
                            - { id: tell-tests, type: notify, message: "... Nothing was merged." }
                      fix:
                        - id: fix
                          type: agent
                          grants: [python, node, tests]
                          limits: { minutes: 60, usd: 10 }
                          prompt: |
                            Fix every item of the brief on the branch you are on, and commit. Do not push.
                            Run only the tests your change affects, never the full suite.
                            {{ review.brief }}
                          output: { ... outcome: [fixed, partial, needs_info], required: [outcome, summary, questions] ... }
                          ask: { when: { outcome: [needs_info] }, questions: questions }
                        - id: recheck
                          type: agent
                          skill: mattpocock-skills:code-review
                          changes_files: false
                          model: opus
                          prompt: |
                            Review the combined branch again with code-review, confirm each item
                            of the brief was fixed, and judge what it finds ...
                            {{ review.brief }}
                            {{ fix.summary }}
                          output: *review-output
                          ask: { when: { verdict: [needs_info] }, questions: questions }
                          assess: { when: { verdict: [escalate] }, kind: kind, reason: reason }
                        - { id: suite-fixed, type: agent, prompt: *suite-prompt }
                        - id: rechecked
                          type: condition
                          value: recheck.verdict
                          cases:
                            clean:
                              - id: fixed-tested
                                type: condition
                                value: suite-fixed.outcome
                                cases:
                                  passed:
                                    - { id: merge-fixed, type: merge }
                                    - { id: tell-fixed-merged, type: notify, message: "... Fix: {{ fix.outcome }}. {{ fix.summary }} ..." }
                                otherwise:
                                  - { id: tell-fixed-tests, type: notify, message: "... Nothing was merged ..." }
                          otherwise:
                            - { id: tell-fixed-left, type: notify, message: "... {{ recheck.brief }} ... Nothing was merged ..." }
                    otherwise:
                      - { id: suite-unreviewed, type: agent, prompt: *suite-prompt }
                      - { id: tell-done, type: notify, message: "... Nothing was merged." }
            no: []
          otherwise: []
      no: []
    otherwise: []
```

A list of entries, as `combine.combined` and `combine.left_out` are, is written one `#<issue number> <title>` to a line for a Sub-issue and one `T-<number> <title>` for a Child Task. In `combine.resolved` the files follow on the same line, and with no Conflict it is empty, which the review's prompt explains. Templates have no filters or `if`, so the Notify message that names the left-out Child Tasks sits behind a Condition on the Join's `outcome`: only a Cancelled child is left out, and `some_cancelled` is how the Join says so. A template may name only Steps certain to have run, and a Condition has no `end`: after its branch the Run goes on with what follows it. So the full test suite step is written out once on each path, with its own id, the file sharing its prompt and output through YAML anchors (`&suite-prompt`, `*suite-prompt`), and the messages that read `fix` and `recheck` sit inside the `fix` branch. Likewise the plan Gate's message can't count the list. At a Gate that a Delegate step names in `approved_by`, cdeck itself shows the child Workflow (`implement`) and the list as it will be written, so the message needn't. `wait.summaries` is the Join's `summaries` (see the [spec](spec.md#joining-adr-0024)).

## What is built, and what is not

All of the stages above are built: one `go` at the plan Gate creates the Child Tasks, runs each in its own Worktree, one child at a time, and waits for them. A Parent Run waiting on its children is At a Join. A Combine step ([ADR-0029](../adr/0029-a-combine-step-merges-the-child-runs-branches-onto-the-parent-tasks-branch.md)) then merges the Completed children's branches onto the Parent Task's branch, in the Parent Task's Worktree, which it makes if the Task has none. A Cancelled child is left out and listed in `combine.left_out`, and the Notify message names those Child Tasks. Where a merge meets a Conflict, an Agent with no Grants [resolves it](spec.md#letting-an-agent-resolve-conflicts-adr-0038) and the Run waits At a Gate for your `go`; `no` puts the branch back and fails the step. A copy of the file you made before it had `resolve: {}` fails at a Conflict, as cdeck never changes your copies: add that line to the Combine step to opt in. The review then reads that one combined branch read-only against the spec you approved at the spec Gate. It is the orchestrator of [ADR-0045](../adr/0045-workflow-reviews-are-an-orchestrator-that-runs-the-two-axis-review-and-briefs-one-fixer.md), as in the `trivial` Workflow: a fresh Agent on Opus, limited to 30 minutes and 5 USD, runs the `code-review` skill (a Standards reviewer on Sonnet and a Spec reviewer on Opus), reads the code behind every finding and marks it fix, reject or defer, each with a reason. Its `verdict` is `clean` if nothing is marked fix and `fix` otherwise, and `brief` is the agent brief for one fixer, covering only what is marked fix. `judgement` lists every finding with its mark, and `standards` and `spec` are the skill's two reports. It may return `needs_info`, which makes the Run Asking, or `escalate` to `human`, as before. The Child Runs are told not to run `code-review` (`implement.yaml` has no review of its own), so review is paid for once. Where every child Completed and the review said `fix`, a `fix` step fixes the brief in one go on that branch, in the Parent Task's Worktree, and commits ([ADR-0046](../adr/0046-the-breakdown-fixes-review-findings-in-one-parent-step.md), amended by ADR-0045). No Gate comes before it: your `go` at the plan Gate covers it. It may ask you in cdeck (`needs_info`), and a `partial` fix is reported, not failed. A read-only `recheck`, the same orchestrator, then reviews the fixed branch once: it confirms each item of the brief and judges what is new, with what the fix reported. A recheck that still says `fix` fixes nothing more. Where a child was Cancelled nothing is fixed, so the Run never rebuilds a Cancelled child's work. On every path the full test suite is run once on the branch, after the fix where there was one (the Child Runs run only the tests their change affects), failures being reported and not repaired, and then, where nothing was left out, the last review was clean and the suite passed, a [Merge step](spec.md#merging-adr-0042) merges the one Pull request for the whole Breakdown if the Project's **Let Runs merge without you** is on. Otherwise it is Skipped, and you open and merge the Pull request yourself. Where the recheck still says `fix` or the suite did not pass, the Notify message gives the fix's outcome and summary, what is left (the recheck's `brief`) and the suite's result, and every Notify message lists the findings judged, with the rejected and deferred ones and why, nothing is merged, and you finish in a Session on the Parent Task. A `fix` step that fails (its limits, the checks after a step that changes files) fails the Run, which you can Retry, as any Failed step. `implement.yaml` has no Merge step, so the Child Runs never merge: their work reaches the default branch through the Parent Run's Pull request. The Combine step needs Parallel Sessions on, as a file-changing step does, so a Breakdown needs them even where only its parent's steps would run.

Each is its own decision, for later:

- A plan Gate answer that reruns decompose with your note.
- Running children side by side, which needs lifting ADR-0012's cap of one Agent step.
- Fixing again after the recheck, or fixing one finding per step.

## Decisions on the open questions

- **The spec stays a Note only.** It lives as a Note on the Task and in the parent Run's `spec` output, not as a file on any branch. The Parent Task has no branch until the Combine step gives it one, and each Child Task body stands alone, so a Child Run never needs the spec.
- **Any number of blockers per item.** An item names the earlier items it builds on, one index or a list. The Task step makes them all blockers, and a Child Run starts from the work of all of them: its branch starts at the first one's and the others are merged in (see [Delegating](spec.md#delegating-adr-0024)). A conflict between two of them is resolved by an Agent, in a step cdeck adds ("Merging blockers"), because the Delegate step has `resolve: {}` and no Gate follows (ADR-0049); where it can't, or the files are protected, that Child Run Fails with `blockers_conflict` and you resolve it in a Session on its Task and Retry. A copy of the file you made before it had `resolve: {}` on the Delegate step fails there: add that line to opt in.
- **The Join waits on an Asking child.** The child's own Notification is how you are asked. Only a Failed child holds the Join, and any Cancelled child counts toward `some_cancelled`.
