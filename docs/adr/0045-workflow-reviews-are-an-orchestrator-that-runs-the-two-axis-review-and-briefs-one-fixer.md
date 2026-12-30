# Workflow reviews are an orchestrator that runs the two-axis review and briefs one fixer

Status: accepted. Amends ADR-0046, a decision numbered after it only because ADR-0046 was renumbered from 0044 when 0044 turned out to be taken twice. Amended by [ADR-0070](0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md): what blocks, and how each finding ends. The addenda below say what the shipped `small`, `trivial` and `breakdown` do now.

In an interactive Session the orchestrator runs the code review (Standards and Spec, two reviewers), judges every finding itself, and sends the ones worth fixing as one agent brief to a single fixer. A Workflow's review step only reported gaps (ADR-0046), so every finding reached the fixer unjudged, and the Standards axis was never run. The `trivial` Workflow now has the same shape, and its `small` and Breakdown counterparts reuse the prompt and the output.

**One review step that is the orchestrator.** `review` is a read-only Agent step that uses the skill `mattpocock-skills:code-review` as it is. Its prompt answers what the skill would ask a person (the merge-base as the fixed point, the Task's text as the spec with no look in an issue tracker, Standards on Sonnet and Spec on Opus, and that only `needs_info` reaches anyone). After the skill reports, the same Agent reads the code behind every finding and marks it `fix`, `reject` or `defer` with a reason. Its output holds the `verdict`, the `brief` for one fixer, the `judgement`, the two reports apart and the `questions`. It never sets the Track: a finding does not make a Task bigger.

**One fixer, from the brief alone.** Where the verdict is `fix`, a `fix` step that changes files gets only `brief`, commits without pushing and runs the tests its change affects. One `recheck`, the same orchestrator also given the brief and the fixer's summary, follows; the full test suite runs once after it (after the review where it was clean). The Merge step is on a path only where the last review was `clean` and the suite passed. Every path ends in a Notify step that lists the rejected and deferred findings with their reasons.

**Asking.** `needs_info` makes the Run Asking with the questions, each with a recommended answer; carrying on without an answer leaves the verdict `needs_info`, so nothing is fixed or merged and a Notify says the review is waiting on your decisions, with the questions. **Go with recommended** is an Answer: the step runs again with it and ends `clean` or `fix`.

No engine change was needed: the existing Steps, `ask:` and the Merge step's rule about newer Steps that change files cover it.

## Considered Options

- **Separate reviewer steps, each on its own model**: Workflows have no Steps in parallel within a Run, and the skill already runs the two reviewers on their models.
- **A separate judging step**: a second Agent would re-read the code the first had open; the reviewer that has the findings in context judges them.
- **A Gate before the fix**: the Track is one you trust an Agent with, and a Gate would stop every Run that found a smell.
- **A tailored copy of the skill**: it would drift from the skill the interactive Sessions use, which is the behaviour this copies.

## Addendum (T-1171)

The review of the shipped `small` and `trivial` is **one plain pass**, without the skill `mattpocock-skills:code-review` and its two reviewers. Review plus fix cost 4 to 5 times as much as implementing, and the experiments of the ladder (T-920) settled on one plain pass on Sonnet at Thinking level `high` for a small change. It returns its findings as a list (ADR-0075), each judged by the bar of ADR-0070, and from Pass 2 on the same Agent settles its own list and reads only what the fix changed. It is not marked by `judgement`, `standards` and `spec` outputs any more. `breakdown` keeps the two-axis review (below).

## Addendum (T-1172)

The combined review of `breakdown` is still the orchestrator, now in the loop that ends. In Pass 1 it follows a plain review on Sonnet, runs the two-axis skill, and judges the findings of all three reports into one list (ADR-0075). From Pass 2 on it runs no skill and settles that list, as in `small`. It no longer returns `judgement`, `standards` and `spec`.
