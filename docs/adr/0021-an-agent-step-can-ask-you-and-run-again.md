# An Agent step can ask you, and runs again with your Answer

An Agent step may declare in its file entry when its output means it is asking, and which field holds the questions, such as `ask: { when: { outcome: [needs_info] }, questions: comment }`. The Run is then Asking until you answer in cdeck. Your Answer runs the same Step again as a new Attempt, in a new conversation given the original prompt and every earlier round of questions and Answers. The new output replaces the old, so the Steps after it are written once. There is no limit on rounds, as each one waits for you.

You answer with your own text, or with one press on "Go with recommended". You may instead carry on without answering: the Step then succeeds with its output as it stands, and the file decides what happens, such as posting the questions to the Issue. To drop the Run you Cancel it. cdeck itself writes nothing to GitHub when a Step asks.

This changes ADR-0016, which ended a Run for any question and rejected continuing a step with the answer. That still holds for questions meant for someone else, and a Gate is unchanged. Most questions turned out to be a few that only you answer, and sending those through the Issue left Resuming the step's conversation as the way to reply, outside the Workflow. ADR-0019 left answering out because nothing needed it.

## Considered Options

- **A Gate and a second Agent step in the file**: works already, but allows only the rounds written out, and the Steps after the second Agent step have to be copied.
- **Loops or jumps in the file format, with a Gate**: more general, but turns the file into a programming language for one need.
- **Resuming the step's conversation**: keeps what the Agent had read and is likely cheaper, but needs new adapter support and the same permissions repeated, and a read-only step's temporary start directory is gone by then. It can be adopted later without changing the file format.

## Consequences

- A Step has an Attempt for each Answer, each with its own limits and cost, and each looks through the code afresh.
- A step that may change files finds in its Worktree whatever the asking Attempt left there.
- The Run keeps its approved copy of the Issue while Asking, and warns if the Issue changed, as at a Gate.
- A failure beats a question: a step that also trips `fails_on` or a check fails.
- An Asking Run holds its Task as a Gate does, and waits indefinitely.
- "Go with recommended" relies on the prompt telling the Agent to recommend an answer; cdeck can't check that it did.
