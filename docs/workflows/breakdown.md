# Breaking down big Issues

How a Breakdown takes one big Issue to a reviewed stack of branches, with you answering a few questions and approving at two Gates, and Agents doing the rest. Today's [`triage.yaml`](triage.yaml) is the first part of it. The new parts are decided in [ADR-0023](../adr/0023-an-issue-step-may-create-sub-issues-from-a-list-you-approved.md) and [ADR-0024](../adr/0024-a-run-may-begin-child-runs-that-a-gate-approved.md), and are built in the phases below.

## The idea

An Issue goes in. What comes out is either a short answer (wontfix, needs a human, blocked), or a set of branches that implement it, each tied to its own sub-issue, ready for you to review and open as draft Pull requests.

Your attention goes to three places only:

1. **Questions.** Any Agent step that can't decide something asks you in cdeck, with a recommended answer (ADR-0021). One press on "Go with recommended" is the usual reply.
2. **The spec Gate.** You read what will be built before anything is planned on it.
3. **The plan Gate.** You read the list of Sub-issues before any of them is created or worked on. Your `go` here is the Approval for every Child Run (ADR-0024).

Everything else, including labelling, posting, creating Issues, running the children in order and waiting for them, happens without you. What doesn't change is the safety model. Agent steps stay sandboxed with no GitHub access (ADR-0013), only Issue steps write to GitHub (ADR-0010, widened by ADR-0023), only you open Pull requests (ADR-0020), and the Plan limits cap the volume (ADR-0017).

## The stages

| Stage | Step kind | Exists today? |
| --- | --- | --- |
| Triage: is this worth doing, and by whom? | Agent, read-only, `ask:` | Yes |
| Spec: goal, acceptance criteria, what changes, test plan | Agent, read-only, `ask:` | Yes, as a new template |
| Spec Gate, then post the spec on the Issue | Gate, Issue | Yes |
| Decompose: the spec as small, testable sub-issues with blockers | Agent, read-only | Yes |
| Plan Gate | Gate | Yes |
| Create the sub-issues | Issue with `create:` | ADR-0023 |
| Implement each sub-issue in its own Worktree | Delegate | ADR-0024 |
| Wait for all of them | Join | ADR-0024 |
| Review the whole stack against the spec | Agent, read-only | Yes |
| Tell you it's ready | Notify | Yes |

Small Issues skip the middle: triage's `ready_for_agent` still goes straight to `/implement`, as now. Only an Issue triage marks as too big for one step (a new outcome, `needs_spec`) takes the long path.

## A sketch of the files

Two files. `implement.yaml` is what each Child Run carries out on its Sub-issue: one `/implement` Agent step that commits its work, and a Notify, much like the tail of `triage.yaml`. `breakdown.yaml` is the parent:

```yaml
version: 1
name: breakdown
projects: [cdeck]
trigger: { label: agent }

steps:
  - id: triage
    type: agent
    skill: mattpocock-skills:triage
    changes_files: false
    prompt: "..."
    output: { ... outcome: [ready_for_agent, needs_spec, needs_info, ready_for_human, wontfix, blocked] ... }
    ask: { when: { outcome: [needs_info] }, questions: comment }

  - id: route
    type: condition
    value: triage.outcome
    cases:
      needs_spec:
        - id: spec
          type: agent
          changes_files: false
          prompt: |
            Write a spec for the Issue: goal, acceptance criteria, the files you expect to change,
            and a test plan. Ask only what you can't decide, with a recommended answer each.
            {{ issue }}
          output: { ... required: [outcome, spec] ... }
          ask: { when: { outcome: [needs_info] }, questions: spec }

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
                      prompt: |
                        Review the stack of branches against the spec. Report gaps, not style.
                        {{ spec.spec }}
                        {{ wait.summaries }}
                      output: { ... }
                    - id: done
                      type: notify
                      message: "{{ task.title }}: {{ wait.outcome }}, review says {{ review.verdict }}"
                  no: []
                otherwise: []
            no: []
          otherwise: []

      ready_for_agent:
        # as in triage.yaml: Gate, post the brief, /implement
      # needs_info, ready_for_human, wontfix, blocked: as in triage.yaml
    otherwise: []
```

Templates have no filters, so the plan Gate's message can't count the list. At a Gate that a Delegate step names in `approved_by`, cdeck itself shows the child Workflow (`implement`) and the list as it will be written, so the message needn't. In phase 1, before Delegate exists, name the Workflow in the message by hand. `wait.summaries` is the Join's `summaries` (see the [spec](spec.md#joining-adr-0024)).

## Building it, in order

1. **`breakdown.yaml` up to the plan Gate.** Triage, spec, post the spec, decompose, and a plan Gate that only notifies. This needs no engine changes, and it shows whether the specs and splits are good enough to automate behind. Shipped: see [`breakdown.yaml`](breakdown.yaml) and [its description](README.md#breakdownyaml).
2. **Creating Sub-issues** (ADR-0023). Now the plan Gate's `go` writes the list, and you Dispatch the children yourself.
3. **Delegate and Join** (ADR-0024), with stacked branches. Now one `go` runs everything, one child at a time. A Parent Run waiting on its children is At a Join.
4. **Later, each its own decision.** Children with several blockers, which needs merging branches. Running children side by side, which needs lifting ADR-0012's cap of one Agent step. A review step allowed to fix what it finds.

## Decisions on the open questions

- **The spec stays a Comment only.** It lives as a Comment on the Issue and in the parent Run's `spec` output, not as a file on any branch. The Parent Task has no branch, and each Sub-issue body stands alone, so a Child Run never needs the spec.
- **One blocker per item for now.** An item names at most one earlier item it builds on. Splits that need a graph wait for merging branches, which needs its own ADR.
- **The Join waits on an Asking child.** The child's own Notification is how you are asked. Only a Failed child holds the Join, and any Cancelled child counts toward `some_cancelled`.
