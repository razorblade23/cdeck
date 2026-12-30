# A change's Goal is part of the text it is judged against, and only you change it

Status: accepted (T-1096), not built. Amends [ADR-0070](0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md): work nobody asked for blocks. Amended by [ADR-0076](0076-what-you-say-during-a-run-reaches-every-later-step-that-judges-or-fixes.md): how your words reach the later steps, and that the combined review goes by them over the spec. It is part of the review ladder (T-920), whose spec will say how it is built.

A review needs to know what a change is for, so that it neither asks for more than that nor lets the change grow. Most of this was already written: every finished agent brief in our past Runs, and nearly every spec, said what was out of scope, and reviews rejected findings by it. But nothing said who may change it. In the `small` Workflow the fixer saw neither the Task nor its limits, and the reviewer never saw what you had answered the implementer. A Child Task had no limits of its own.

**Where it is.** The **Goal**, one or two sentences on what is different for whom afterwards, and **Out of scope** are two named parts of the text we already write:

| Change | The text |
| --- | --- |
| Trivial | the Task's own text, with no step added. With no "Out of scope", the limit is what it asks for |
| Small | the agent brief, with the Goal in place of its summary line |
| Breakdown | the spec, with the Goal at its top |
| Child Task | its body, with its own "Out of scope" and one line with the spec's Goal |

**Who writes and approves it.** The Agent that writes the brief or the spec. Your "go" at its Gate approves it. In a Workflow with no such Gate you approved only the Task's text, so the brief may make that clearer or narrower, never wider: anything more is a question or an Escalate. An Agent that can't tell what a Task is for asks, and doesn't make up a Goal.

**When it is frozen.** Before the first line of code: at the Gate, or when the brief is finished. From then on only you change it, by an Answer, a note at a Gate or a Steering message. The text is not rewritten. Every later step that judges or fixes is given it whole, with what you said since, and your latest word wins.

**What it is for.**

- It limits new scope only. A finding that asks for more than the Goal is rejected, and the Goal is never widened to take it in. Wrong behaviour that meets the bar of ADR-0070 blocks, whatever the Goal says.
- A change that does what "Out of scope" names, or adds something a user would notice that neither the Goal nor the criteria ask for, has a blocking finding. The fix is to remove it. Helpers, tests and documents that serve the Goal are fine.
- The fixer fixes only what the review listed. Where a fix would go beyond the Goal, it answers "disputed" or asks.
- A Child Task's limits bind only its own Run. The combined review judges against the spec alone, which wins over a Child Task's text.

## Considered Options

- **A record of its own in cdeck, or required fields that code checks**: code could see only that the text is there, and it was there without a check. A second copy could drift from the brief.
- **Frozen when the Pull request opens**, as Kiro Crew does: that limits the fixes, not the first implementation.
- **A Gate on every Goal**: of 118 times you said "go" at such a Gate, one carried a note.
- **A short summary for the fixer**: one more version that could differ from the text.

## Consequences

- The freeze is prompt text for the Agents. What cdeck guarantees is that a Run keeps the Task's text, the brief and the spec as they were.
- This goes in without having to beat today's review on the replay set, unlike the other parts of the ladder: it adds no step, and as our fixes stayed small, a replay could show little gain. Later experiments use these rules, and wrong blocks or missed defects reopen them. Unasked work is the one to watch, as it is a new reason to block.
