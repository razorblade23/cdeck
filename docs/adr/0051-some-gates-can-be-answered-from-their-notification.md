# Some Gates can be answered from their Notification

Status: accepted. Partly replaces ADR-0016.

ADR-0016 said a Gate is answered only in cdeck, and a Notification can only be followed back. A go or no Gate is often a quick call, and a browser can put buttons on a Notification (T-767). So a Gate that is *eligible* can be answered from its Notification. Every other Gate, and every Asking, is answered only in cdeck as before.

A Gate is eligible if it is the Workflow's own, offers exactly two answers, is not named in a Delegate step's `approved_by`, has no answer that overrules findings (`findings`, [ADR-0075](0075-a-reviews-findings-are-a-list-in-its-output-that-cdeck-reads-and-never-keeps.md)), and is not one cdeck wrote itself (after an Agent resolved Conflicts, or for a Track change). Its Notification shows the Gate's message, with references filled in and cut to one line, and one button for each answer.

## Reasons

- **An Approval needs its evidence.** What a Delegate step will create, or what a Track change does, is shown on the Gate sheet. A button would answer without it. The same holds for the Gates cdeck writes, and for one that overrules findings: it lists them, and you overrule only what you could see.
- **The text-change check.** A Run holds the text you approved (ADR-0013). Before answering, the Notification asks whether the Task's text changed since, and if it did, or that can't be told, it answers nothing and leads to the Gate, which warns.
- **The stale-Step guard.** The answer names the Gate's Step, and is refused if the Run waits at another now, as after a Retry or at a later Gate, so an old Notification can't answer a new Gate.
- **Browsers show at most two buttons.** A Gate with more answers, and the questions of Asking, can't be shown on one. Browsers that show none keep the old Notification.

## Consequences

- A button sends the answer as the user, with no Note. Agents still can't answer.
- The message of an eligible Gate, up to 200 characters, and its two answer names are sent in the push, encrypted for the browser.
