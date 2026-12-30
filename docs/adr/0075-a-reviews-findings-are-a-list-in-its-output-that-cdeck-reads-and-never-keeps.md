# A review's findings are a list in its output that cdeck reads and never keeps

Status: accepted (T-1129), not built. Amends [ADR-0070](0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md) and [ADR-0073](0073-a-run-is-ready-to-merge-when-it-reaches-its-merge-step-and-cdecks-checks-pass-there.md). It is part of the review ladder (T-920), whose spec will say how it is built.

A review returns its judgement of every finding as one block of text. That is enough for the fixer, who gets a brief of its own. But a finding you overrule, one that becomes a Task and one the Merge dialog names must each be picked out alone, and cdeck can't do that in a text.

**The list.** The review step returns its findings as a list in its output, in place of that text, and one key on the step tells cdeck which field it is. Each finding has:

- a number, which stays the same across Passes;
- a title, and whether it is blocking, a tidy-up or neither;
- where it is, and what is wrong: trigger, path and outcome where it is wrong behaviour;
- its state, open or one of the three dispositions, and the reason.

The model keeps the list and returns it whole in every Pass. cdeck reads it from the latest Pass and has no record of its own of a finding. A Workflow without the key works as before.

Each step that gives findings, such as a second review or a Page check, has a list of its own. cdeck shows them together under each step's name and never merges them, so one fault found twice shows twice.

**What code checks** is the form, and a list that fails it fails the Attempt:

- each number is used once;
- a blocking finding for wrong behaviour has a trigger, a path and an outcome;
- a rejected or deferred finding has a reason;
- a blocking finding is deferred only in a Run where you answered a question the review asked, as your Answer may defer it (ADR-0070);
- a `clean` verdict leaves no blocking finding open.

**You overrule at the Gate, finding by finding if you like.** An answer in the Workflow file may say what it does to the open blocking findings:

```yaml
answers:
  - { answer: wrong, findings: rejected }
  - { answer: defer, findings: deferred }
  - stop
```

The Gate lists those findings. Your answer counts for each, unless you marked one differently, and your note is kept as the reason. No model reads your note to find out what you meant. An answer without `findings` leaves them open.

**A deferred finding becomes a Task** when its Run ends: Completed, Failed or Cancelled. cdeck makes it, not a step, so a Run that stops early loses none. It goes by the Run, the step and the finding's number, so a Retry makes no second one. The Task is a Local Task in Later with `needs-triage` and no Parent Task, and its text is the finding, the reason, and the Task and Run it came from.

- A blocking one that you deferred is about the change itself, so its Task is Blocked by the Task it came from. A fault older than the change has no blocker.
- The reviewer is given the titles of the Project's open Tasks and names one that covers the finding already. cdeck checks only that this Task is there and open, and then makes none.

**Tidy-ups after a clean review.** Nobody reviews that fix, so the fixer returns the number of each tidy-up as fixed or disputed, and disputed counts as rejected. One it doesn't name shows as not fixed, which stops nothing. For a blocking finding the fixer's word changes nothing.

**What you see:**

- **Run page:** the findings, open ones first, then the deferred with their Tasks, then the rejected and the fixed, folded. What you overruled says so.
- **Merge dialog:** the counts in one line, with the Run a press away. Only the open findings and those you overruled are named.
- **Card and Desk:** nothing new.

**Merge anyway** makes no Tasks of findings still open. cdeck's Note names them as open when merged.

## Considered Options

- **A table of findings in cdeck**: it would be a second copy of what the model keeps, and could drift from it. In 35 replayed reviews the model kept its list right, and cdeck already keeps the output of every Pass.
- **Text, or Notes**: something would have to read the text to make a Task or fill the Gate, and that would be a model.
- **A model that reads your note at the Gate**, as ADR-0073 had it: a misread note could reject a real fault, and your Answer would no longer be the record.
- **One answer for all, with your note copied along**: the cheapest, but it makes Tasks of findings you called wrong.
- **A Task step that makes the Tasks**: today's `create` makes Child Tasks, and an open one keeps the merged Task from being finished. A Run that ends early would never reach the step.
- **Tasks from what "Merge anyway" merged past**: such work is often finished in a Session first, so the findings may be fixed already, and cdeck can't tell.

## Consequences

- Where you answered a question, code can't tell whether your Answer deferred that very finding. The Run page shows the finding beside your Answer.
- With "Merge anyway" a blocking finding can end without a disposition. It is the only merge where that happens.
- A finding that the model drops between two Passes is lost from the latest list. The earlier Pass still shows it, but nothing warns you.
- A Gate that rejects or defers findings has three answers in the shipped files, so it can't be answered from its Notification (ADR-0051).
- The marks at the Gate will be used rarely: in 135 past Gates you never wrote a note, and none of ten replayed review chains with memory still blocked after three Passes.
