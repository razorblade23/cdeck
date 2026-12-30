---
name: breakdown-spec
description: Turn the Task and the decisions from the grilling into a spec, for cdeck's breakdown Workflow. No interview, no publishing: returns the spec.
---

Adapted from `to-spec` in [mattpocock-skills](https://github.com/mattpocock/skills) (MIT, see `LICENSE` beside the skills in cdeck's `docs/workflows/skills/`).

This skill takes the Task and the decisions given below, and the codebase understanding you gather, and produces a spec. Do NOT interview the user; just synthesize. You are READ-ONLY and run unattended inside a cdeck Workflow: you return the spec as output and the Workflow posts it.

## Process

1. Explore the repo to understand the current state of the codebase, if you haven't already. Use the project's domain glossary vocabulary throughout the spec, and respect any ADRs in the area you're touching.

2. Sketch out the seams at which you're going to test the feature. Existing seams should be preferred to new ones. Use the highest seam possible. If new seams are needed, propose them at the highest point you can. The fewer seams across the codebase, the better - the ideal number is one. Take the seams from the decisions where they settled them.

3. Write the spec using the template below and return it in `spec` with outcome `done`.

## Open questions and unreached branches

- A question the decisions leave open takes its recommended answer.
- A branch of the design the decisions never reached, you decide yourself, and list each under Further Notes as "decided without you", with what you chose and why.
- Only when something cannot be decided at all, return outcome `needs_info` with numbered questions in `questions`, each with a recommended answer worded so "yes" accepts it.

<spec-template>

## Goal

Start with `Goal`, one or two sentences on what is different for whom afterwards, in place of a summary, and end with `Out of scope`. If you can't tell what the Task is for, ask; don't make up a Goal.

## Problem Statement

The problem that the user is facing, from the user's perspective.

## Solution

The solution to the problem, from the user's perspective.

## User Stories

A LONG, numbered list of user stories. Each user story should be in the format of:

1. As an <actor>, I want a <feature>, so that <benefit>

<user-story-example>
1. As a mobile bank customer, I want to see balance on my accounts, so that I can make better informed decisions about my spending
</user-story-example>

This list of user stories should be extremely extensive and cover all aspects of the feature.

## Implementation Decisions

A list of implementation decisions that were made. This can include:

- The modules that will be built/modified
- The interfaces of those modules that will be modified
- Technical clarifications from the developer
- Architectural decisions
- Schema changes
- API contracts
- Specific interactions

Do NOT include specific file paths or code snippets. They may end up being outdated very quickly.

## Glossary and ADRs

The glossary terms and ADRs the decisions settled, for the Child Tasks to write: each term with its definition and words to avoid, each ADR with its title and 1-3 sentences of context, decision and why.

## Testing Decisions

A list of testing decisions that were made. Include:

- A description of what makes a good test (only test external behavior, not implementation details)
- Which modules will be tested
- Prior art for the tests (i.e. similar types of tests in the codebase)

## Further Notes

Any further notes about the feature, including each "decided without you".

## Out of Scope

A description of the things that are out of scope for this spec.

</spec-template>
