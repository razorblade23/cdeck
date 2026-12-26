# Gates are only for you, and answered in cdeck

Status: partly replaced by ADR-0051: a Workflow's own Gate with exactly two answers, that no Delegate step names in `approved_by`, can also be answered from its Notification. Every other Gate, and every Asking, is answered only in cdeck. The message is rendered since T-1076: see the addendum.

A Gate asks you and nobody else, and you answer it only in cdeck, on wide and phone layouts. A question for someone else, such as whoever wrote the Issue, ends the Run instead: a Workflow comments it, relabels and notifies, and once the reply arrives a new Run begins by your Dispatch or label. A reply may take weeks, an unfinished Run blocks its Task, and a Run holds only the text you approved (ADR-0013), so a paused Run couldn't take the reply in without a new Approval.

A Gate's file entry has a `message`, which may use references and is shown as plain text, and its own list of `answers`, with no default. You pick one and may add a note. Later Steps read both as `{{ <gate>.answer }}` and `{{ <gate>.note }}`, and an ordinary Condition branches on the answer. No Agent conversation is continued, and no value can be edited.

A Gate waits indefinitely, with no timeout, default answer or reminder, since any of those would act without you. cdeck sends a Notification by itself when a Run reaches one. It names the Task and leaves the message to be read in cdeck, and following it opens the Gate.

## Considered Options

- **Pausing the Run for the Issue author's reply**: one Run from question to implementation, but it needs Sync to recognise answers and a way to approve new text mid-Run.
- **Answering by Issue comment**: reachable from GitHub, but strangers can comment, cdeck comments under your own `gh` login, and a Local Task has no Issue.
- **Answering in a Terminal**: needs a live conversation, and a step's conversation can only be resumed once its Run has ended.
- **A fixed approve or reject, or a form defined by a schema**: the first can't express a third choice, and the second is far more to build than a list and a note.
- **Editing a value at the Gate**: would let you correct a comment before it is posted. It can be added to the file format later without breaking existing files.
- **Continuing an earlier step's conversation with the answer**: a second way of passing values, and without loops it still can't hold a back-and-forth.

## Consequences

- The Gate Step is Waiting, then Succeeded on any answer, "no" included, or Cancelled. It never fails.
- The first answer is final. Retry from a later Step keeps it, and Retry of a Run cancelled at a Gate asks again.
- A Task whose Gate you never answer takes no other Run until you answer or Cancel, or it reaches Done or is removed.
- The Gate warns, without blocking, when the Issue's title, body or Comments differ from the Run's copy as of the last Sync. Files changed meanwhile aren't checked.
- Text that is nearly right can only be let through or refused.

## Addendum: the message is rendered as Markdown (T-1076)

The Run page renders a Gate's message with the app's Markdown renderer instead of showing it as plain text, as Agents write plans in Markdown and you have to read them before you answer. Text read before an approval must not hide anything, so there the renderer drops and folds nothing: raw HTML shows as written, a link shows its address, and what Markdown would leave out is written as text ([where it is rendered](../markdown.md#where-it-is-rendered)). A Notification still has the message as plain text. Issue text you approve stays unrendered (ADR-0025).
