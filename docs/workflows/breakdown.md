# Breaking down big Issues

How a Breakdown takes one big Issue to a reviewed stack of branches, with you answering a few questions and approving at two Gates, and Agents doing the rest. [`breakdown.yaml`](breakdown.yaml), the Workflow picked for the `large` [Track](tracks.md), is the parent and [`implement.yaml`](implement.yaml) is what each Child Run carries out. Creating the Sub-issues is decided in [ADR-0023](../adr/0023-an-issue-step-may-create-sub-issues-from-a-list-you-approved.md), and the Child Runs in [ADR-0024](../adr/0024-a-run-may-begin-child-runs-that-a-gate-approved.md).

## The idea

A large Issue goes in, already routed here by [Triage](README.md#triageyaml). What comes out is a set of branches that implement it, each tied to its own sub-issue, ready for you to review and open as draft Pull requests. If the spec shows the Issue isn't large after all, the Agent escalates to another Track instead.

Your attention goes to three places only:

1. **Questions.** Any Agent step that can't decide something asks you in cdeck, with a recommended answer (ADR-0021). One press on "Go with recommended" is the usual reply.
2. **The spec Gate.** You read what will be built before anything is planned on it.
3. **The plan Gate.** You read the list of Sub-issues before any of them is created or worked on. Your `go` here is the Approval for every Child Run (ADR-0024).

Everything else, including labelling, posting, creating Issues, running the children in order and waiting for them, happens without you. What doesn't change is the safety model. Agent steps stay sandboxed with no GitHub access (ADR-0013), only Issue steps write to GitHub (ADR-0010, widened by ADR-0023), only you open Pull requests (ADR-0020), and the Plan limits cap the volume (ADR-0017).

## The stages

| Stage | Step kind | In `breakdown.yaml`? |
| --- | --- | --- |
| Spec: goal, acceptance criteria, what changes, test plan | Agent, read-only, `ask:` | Yes |
| Spec Gate, then post the spec on the Issue | Gate, Issue | Yes |
| Decompose: the spec as small, testable sub-issues with blockers | Agent, read-only | Yes |
| Plan Gate | Gate | Yes |
| Create the sub-issues | Issue with `create:` | Yes |
| Implement each sub-issue in its own Worktree | Delegate | Yes |
| Wait for all of them | Join | Yes |
| Review the whole stack against the spec | Agent, read-only | Yes |
| Tell you it's ready | Notify | Yes |

Triage is its own Workflow, `triage.yaml`. Triage routes a small Issue to the `small` Track's Workflow and only an Issue it routes to `large` begins this one.

## The files

Two files, both in `~/.config/cdeck/workflows/`. `implement.yaml` is what each Child Run carries out on its Sub-issue: one `/implement` Agent step whose prompt tells it to commit its work (a Child Run that commits nothing Fails with `nothing_committed`), and a Notify. It has no Delegate step. `breakdown.yaml` is the parent, shown here shortened (the file has the full prompts and outputs):

```yaml
version: 1
name: breakdown
projects: [cdeck]
trigger: { label: agent }

steps:
  - id: spec
    type: agent
    skill: mattpocock-skills:triage
    changes_files: false
    prompt: |
      Write a spec for the Issue: goal, acceptance criteria, the files you expect to change,
      and a test plan. Ask only what you can't decide, with a recommended answer each.
      If the Issue is not large after all, return escalate with the Track it needs.
      {{ issue }}
    output: { ... outcome: [done, needs_info, escalate], required: [outcome, spec, track, reason] ... }
    ask: { when: { outcome: [needs_info] }, questions: spec }
    track: { when: { outcome: [escalate] }, value: track, reason: reason }

  - id: spec-gate
    type: gate
    message: "{{ task.title }}: spec ready. Post it and plan the work?"
    answers: [go, no]

  - id: spec-decided
    type: condition
    value: spec-gate.answer
    cases:
      go:
        - { id: post-spec, type: issue, comment: "{{ spec.spec }}" }

        - id: decompose
          type: agent
          changes_files: false
          prompt: |
            Split the spec into sub-issues an Agent can each finish and test alone.
            Give each a title, a body with its acceptance criteria, and `blocked_by`
            (the index of one earlier item it builds on, if any).
            Each body must stand alone: its acceptance criteria and the context it needs.
            {{ spec.spec }}
          output: { ... required: [subtasks] ... }

        - id: plan-gate
          type: gate
          message: "{{ task.title }}: the Sub-issues are listed above. Create and run them?"
          answers: [go, no]

        - id: plan-decided
          type: condition
          value: plan-gate.answer
          cases:
            go:
              - id: create-subtasks
                type: issue
                create: { from: decompose.subtasks, add: [ready-for-agent], max: 8 }
              - id: build
                type: delegate
                tasks: create-subtasks
                workflow: implement
                approved_by: plan-gate
              - id: wait
                type: join
                delegate: build
              - id: review
                type: agent
                changes_files: false
                grants: [python]
                prompt: |
                  Review the stack of branches against the spec. Report gaps, not style.
                  {{ spec.spec }}
                  {{ wait.summaries }}
                output: { ... verdict: [matches, gaps, escalate], required: [verdict, findings, track, reason] ... }
                track: { when: { verdict: [escalate] }, value: track, reason: reason }
              - id: tell-done
                type: notify
                message: "{{ task.title }}: the children are {{ wait.outcome }}, review says {{ review.verdict }}. {{ review.findings }}"
            no: []
          otherwise: []
      no: []
    otherwise: []
```

Templates have no filters, so the plan Gate's message can't count the list. At a Gate that a Delegate step names in `approved_by`, cdeck itself shows the child Workflow (`implement`) and the list as it will be written, so the message needn't. `wait.summaries` is the Join's `summaries` (see the [spec](spec.md#joining-adr-0024)).

## What is built, and what is not

All of the stages above are built: one `go` at the plan Gate creates the Sub-issues, runs each in its own Worktree, one child at a time, waits for them, reviews the stack read-only against the spec and notifies you. A Parent Run waiting on its children is At a Join.

Decided but not built yet: a Combine step after the Join that merges the Completed children's branches onto the Parent Task's branch, so that you open one draft Pull request for the whole Breakdown instead of one per Sub-issue ([ADR-0029](../adr/0029-a-combine-step-merges-the-child-runs-branches-onto-the-parent-tasks-branch.md), [#395](https://github.com/razorblade23/cdeck/issues/395)). The review would then read that one branch.

Each is its own decision, for later:

- Children with several blockers. ADR-0029 merges branches, but the creating Issue step still refuses them.
- Letting an Agent resolve a conflict that fails the Combine step.
- Running children side by side, which needs lifting ADR-0012's cap of one Agent step.
- A review step allowed to fix what it finds.

## Decisions on the open questions

- **The spec stays a Comment only.** It lives as a Comment on the Issue and in the parent Run's `spec` output, not as a file on any branch. The Parent Task has no branch until a Combine step gives it one, and each Sub-issue body stands alone, so a Child Run never needs the spec.
- **One blocker per item for now.** An item names at most one earlier item it builds on. Splits that need a graph wait for merging branches, which needs its own ADR.
- **The Join waits on an Asking child.** The child's own Notification is how you are asked. Only a Failed child holds the Join, and any Cancelled child counts toward `some_cancelled`.
