# A Follow-on Run holds the Notes its chain wrote, and no others

Status: accepted (T-772). Built by T-835 for the Task steps' Notes and T-836 for the Carry-over Note and T-837 for the Steering messages in it. All three slices are built.

A Run held the Task's text as it was at its Approval, and a Follow-on Run copied that held text. So a Note written during the Run never reached the Follow-on Run. In the small Workflow that is the brief, posted just before `implement` may Escalate. Your Answers were lost as well, because they live only on the Attempts of the Step that asked. As a result, the large Run asked you everything again.

A Follow-on Run now holds the Run before it's text plus the Notes that Run wrote: its Task steps' Notes and the Carry-over Note that cdeck writes as it ends. A chain therefore adds them up. trivial → small → large holds both Carry-over Notes. A Note that you, a Session or anyone else adds in the meantime is still not held.

## Considered Options

- **Reread every Note fresh when the Follow-on Run begins**: turned down. A move down passes its Approval on without a Gate, so text that no Approval covered, such as another Agent's Note, would reach a Run you never saw it in.
- **Pass the Answers to the Follow-on Run as hidden Run context**: turned down. You couldn't see or edit what the next Run was told, and a Run you Dispatch later would not get it.

## Consequences

- The instruction not to ask again lives in the Carry-over Note itself, so every Workflow gets the behaviour without changing its prompts.
- A later Dispatch reads the Task fresh, so old Carry-over Notes still apply. To drop an Answer that has gone stale, edit or delete its Note.
