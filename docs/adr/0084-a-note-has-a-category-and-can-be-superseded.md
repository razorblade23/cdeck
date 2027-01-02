# A Note has a Category and can be Superseded

Status: accepted and built (T-1133). Amends [ADR-0059](0059-a-follow-on-run-holds-the-notes-its-chain-wrote-and-no-others.md): a Follow-on Run leaves out the Notes that were Superseded in its chain. Amends [ADR-0072](0072-continue-fresh-clears-the-running-conversation-instead-of-restarting-the-session.md): the Continuation Note is known by its Category, and the fresh conversation is told of the Task's other Notes. Amended by [ADR-0089](0089-triage-reads-the-code-and-may-suggest-closing-a-task.md): there is one more Category, `triage` (see the addendum).

Specs, briefs, decisions, research and reports of finished work all ended up in the same list of Notes. Every step of a Run got all of them in full, while a Session was never told that there were any. Nothing said which of two briefs still held.

**A Note stays one thing, and gets at most one Category**: spec, brief, decision, research, report, continuation or carry-over. One without is a plain Note. Only cdeck gives the last two. The list is fixed and the same in every Project, because cdeck's prompts and Workflows go by what each one means. Category and author are separate: anyone may write a plain Note.

**A Note can be Superseded** by another Note or a Task of the same Project. Its text stays, and the mark can be taken off. If what replaced it is deleted, it is current again. An Agent can't mark your Notes, as that would hide your words from every later Agent. cdeck marks by itself only the Continuation Note before a new one, and, where a Workflow's Task step asks for it, earlier Notes of the same Category that aren't yours.

**What an Agent is given:**

- **A Session** starts with the Task's number and a line for each current Note, not their text, and reads what it needs with `cdeck task show`.
- **A step of a Run** gets every current Note in full, or those of the Categories in its `notes` setting. Your own Notes and Carry-over Notes get past every such filter, and the step is told what was left out.

Categories and marks are part of the text you approve at Dispatch. A mark made after a Run began doesn't change what it holds.

## Considered Options

- **A separate thing for each purpose**, such as a spec field on the Task: each would need its own commands, rules and place on the page, and the order in which things were said would be lost.
- **Categories set by each Project**: more flexible, but a shipped Workflow couldn't ask for the brief without knowing what the Project calls it.
- **Plain Notes only for you**: the author is recorded already, and older skills that just post a Note would be refused.
- **A filter that holds for your Notes too**: shorter prompts, but a correction you wrote would be lost without anyone noticing.
- **The full Notes in a Session's starting prompt**: some Tasks hold over 20,000 characters of them, which fills the context of Sessions that don't need them.
- **Superseded Notes at the bottom of the list**: they are folded to one line in their place instead, so the timeline keeps its order.
- **Guessing the Category of existing Notes from their text**: only Continuation and Carry-over Notes open with fixed text. Others would get wrong Categories, so they stay plain.

## Addendum: the Category `triage`

Above, the list of Categories is spec, brief, decision, research, report, continuation and carry-over. [ADR-0089](0089-triage-reads-the-code-and-may-suggest-closing-a-task.md) added `triage`: what Triage understood about a Task. Anyone may give it. cdeck writes it from a step's `assess.note`, and that new Note supersedes the earlier `triage` Notes that aren't yours.
