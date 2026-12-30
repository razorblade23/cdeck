# What you say during a Run reaches every later step that judges or fixes

Status: accepted (T-1150), not built. Amends [ADR-0070](0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md) and [ADR-0071](0071-a-changes-goal-is-part-of-the-text-it-is-judged-against-and-only-you-change-it.md). It is part of the review ladder (T-920), whose spec will say how it is built.

ADR-0071 lets only you change a Goal once code is written, and says that your latest word wins. But only the step that asked is given your Answer. Most Answers survive all the same, as they come before the brief or the spec and end up in it. In 364 past Runs, 5 of 57 came later, and no later step was given them. Two of those were in Child Runs, about an acceptance criterion that couldn't be met there or was out of date: you said to go on, and the review of the combined branch was never told. With an unmet point of the spec now blocking, it would block what you had already let go.

**A value a prompt names.** `{{ your_words }}` holds, in the order of time, everything you said in this Run: each question with your Answer, each note at a Gate and each Steering message, delivered or not, as the Carry-over Note gathers them. The step's own rounds are left out, as its prompt has them already. With nothing said it reads "(nothing)". No model shortens it. Over a fixed limit cdeck cuts the longest questions, never what you wrote.

**Who gets it.** In the shipped Workflows: the step that implements, every review, the step that marks another Agent's findings, the Page check and the fix. The suite and the Pull request's description do without. Where cdeck writes the prompt itself, for an Agent that resolves a Conflict or fixes failed checks, it adds your words there.

**Between a Parent Run and its Child Runs.**

- Up: the combined review and its fix also get what you said in each Child Run, under its Child Task. There your later word wins over the spec too, the one exception to ADR-0071's rule that they go by the spec alone.
- Down: a Child Run gets the note you wrote at the Gate that approved the Child Tasks, as they were written before it. It gets nothing else, as the spec and the Child Tasks hold the rest.

**What a review does with it.** Where your words clearly allow what a finding complains of, the finding is rejected, with your words as the reason. "Go with recommended" counts as fully as your own text. Silence allows nothing. One exception: if the finding is lost data, a security hole or a secret, and the question you answered didn't mention it, the review asks you again and names the consequence.

## Considered Options

- **cdeck adds it to every Agent step's prompt**: it would reach Workflow copies nobody has updated, but puts text into a prompt that its file doesn't show, and into steps that have no use for it.
- **`{{ history }}`**, which has the Answers: it is up to 60,000 characters of every step's output, cuts long values, and would show a review what the other Agents thought of their own work.
- **Only your own text, without the questions**: 46 of the 57 Answers were "Go with recommended", which says nothing alone.
- **Everything the Parent Run was told goes down to its Child Runs**: a grilling is long, and its decisions are in the spec.

## Consequences

- A Workflow copy without the value works as before, and its review still doesn't know what you said.
- An Agent can word a question so that your agreement excuses a fault. The question is in the text beside your Answer, so the review can see what you were told.
- A note at the Gate for a review that still blocks reaches an Agent that later fixes failed checks. It decides nothing about a finding: the Answer and your marks do ([ADR-0075](0075-a-reviews-findings-are-a-list-in-its-output-that-cdeck-reads-and-never-keeps.md)).
- What you said in an earlier Run is not in the value. A Follow-on Run has it in the Carry-over Note, as part of the Task's text.
