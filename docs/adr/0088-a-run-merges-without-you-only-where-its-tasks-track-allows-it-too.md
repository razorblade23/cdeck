# A Run merges without you only where its Task's Track allows it too

Status: accepted. Amends ADR-0042 and ADR-0061.

**Let Runs merge without you** was one switch for a whole Project (ADR-0042). It could not say that a small fix may merge by itself while a change to sign-in waits for you, which is what a Project's Tracks already tell apart.

**Each Track says whether its Runs may merge without you**, with a box that is off by default and that only you can save; a Draft only proposes it. `human` never has it. The Project's switch stays and overrides every Track. A Track kept before this has the box off, so a Project that had the switch on merges nothing until you tick Tracks. Ticking them for you would have kept unread code reaching the default branch under a setting you never chose per Track.

**The Task's Track decides, not the Workflow.** A Workflow you Dispatch by hand follows the Task's Track. An untriaged Task is on no Track, so it does not merge, not even where every Track is ticked.

**Every Task whose work the branch holds must be allowed**, at any depth: what a Combine step of any of the Task's Runs combined, and what a Child Run of it built on. Merging the Parent Task would otherwise carry a waiting Child Task's work to the default branch. Where cdeck can't tell whose work it is, the answer is no.

**An untriaged Child Task that a Run of its Parent Task made counts as the Parent Task.** A `task` Step makes Child Tasks with no Assessment, so without this a `breakdown` would never merge. You approved them at its Gate. A Child Task with an Assessment is judged by its own Track, so one that escalated to `human` holds the merge back. An untriaged Child Task you made, or one from an Issue, holds it back too.

**Nothing is stored.** The answer is worked out from the switch and the rules as they are, and a Merge step asks again just before each write to GitHub, so a box you clear, a rule you move or a condition you change is obeyed by a Run already at work. Where it says no, the step is Skipped with the reason, as with the switch off, and you Merge the Task yourself.

## What this accepts

Triage reads Issue text that strangers may have written, and its Assessment now also decides whether the Task may merge. A Gate before the Merge step is still the protection. Widening the condition of a ticked Track lets more Tasks merge without any box changing.
