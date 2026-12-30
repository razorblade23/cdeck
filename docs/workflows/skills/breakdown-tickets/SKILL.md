---
name: breakdown-tickets
description: Break a spec into tracer-bullet tickets with blocking edges, for cdeck's breakdown Workflow. No interview, no publishing: returns the list of Child Tasks.
---

Adapted from `to-tickets` in [mattpocock-skills](https://github.com/mattpocock/skills) (MIT, see `LICENSE` beside the skills in cdeck's `docs/workflows/skills/`).

Break the spec below into a set of **tickets**: tracer-bullet vertical slices, each declaring the ticket that **blocks** it. You are READ-ONLY and run unattended inside a cdeck Workflow: you return the tickets as `subtasks`, the user approves them at a plan Gate, and the Workflow creates them as Child Tasks. Do NOT quiz the user; the Gate is the quiz.

## Process

### 1. Explore the codebase

If you have not already explored the codebase, do so to understand the current state of the code. Ticket titles and descriptions should use the project's domain glossary vocabulary, and respect ADRs in the area you're touching.

Look for opportunities to prefactor the code to make the implementation easier. "Make the change easy, then make the easy change."

### 2. Draft vertical slices

Break the work into **tracer bullet** tickets.

<vertical-slice-rules>

- Each slice cuts a narrow but COMPLETE path through every layer (schema, API, UI, tests): vertical, NOT a horizontal slice of one layer
- A completed slice is demoable or verifiable on its own
- Each slice is sized to fit in a single fresh context window
- Any prefactoring should be done first

</vertical-slice-rules>

Give each ticket its **blocking edges**: `blocked_by`, a list of the indexes (from 0) of the earlier tickets that must complete before it can start, if any. A ticket may have several blockers; list only those it truly cannot start without, and no more, so that what can be built side by side is. A ticket with no blocker can start immediately.

**Wide refactors are the exception to vertical slicing.** A **wide refactor** is one mechanical change (rename a column, retype a shared symbol) whose **blast radius** fans across the whole codebase, so a single edit breaks thousands of call sites at once and no vertical slice can land green. Don't force it into a tracer bullet; sequence it as **expand–contract**. First expand: add the new form beside the old so nothing breaks. Then migrate the call sites over in batches sized by blast radius (per package, per directory), each batch its own ticket blocked by the expand, keeping CI green batch to batch because the old form still exists. Finally contract: delete the old form once no caller remains. Each batch is blocked by the expand, and the contract ticket by every batch.

### 3. Write the bodies

Each body stands alone, because the Agent that works on it sees only its own Task. Use this template, without the Parent and Blocked by sections (the Workflow links them):

<issue-template>

Goal of the whole: the spec's Goal, on this one line.

## What to build

The end-to-end behaviour this ticket makes work, from the user's perspective, not layer-by-layer implementation.

## Acceptance criteria

- [ ] Criterion 1
- [ ] Criterion 2

## Out of scope

What this ticket leaves alone, such as what another ticket builds.

</issue-template>

The `Goal of the whole:` line is the spec's `Goal`, so that the Agent knows what its part serves. A ticket's `Out of scope` binds only the Run on that ticket: the combined work is judged against the spec.

Avoid specific file paths or code snippets: they go stale fast.

Each glossary term and ADR in the spec's "Glossary and ADRs" section goes into the body of the ticket that introduces it, so that ticket writes it.

Make the tickets as small as the work allows, however many that takes: each a thin vertical slice an Agent can finish and test alone, with a small blast radius. Return them with outcome `done`. Only when you genuinely cannot choose the granularity or the blocking edges, return outcome `needs_info` with numbered questions in `questions`, each with a recommended answer worded so "yes" accepts it.
