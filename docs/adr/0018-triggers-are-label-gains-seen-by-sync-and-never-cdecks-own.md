# Triggers are label gains seen by Sync, and never cdeck's own

Superseded by ADR-0036 where it differs: a Trigger fires when you add its Label in cdeck, on Linked and Local Tasks. Sync compares no labels, nothing is stored of an Issue's labels or of what cdeck wrote to GitHub, and the Run holds the text as cdeck held it when you added the Label. What it says of repeats, drops, clashes and the cap still holds, with a firing in place of a gain Sync saw. Many at once is the exception: each gets its own Run, Queued in the order the Labels were added, not in Issue-number order.

Amended by ADR-0038: a Label added to a Task that is held by a blocker is not dropped. Its Run is made at once and waits in the Queue.

A Trigger names one label. It fires when a Sync finds that label on an Issue whose Task did not have it stored at the previous Sync, so detection is a comparison of state and nothing is read from GitHub's timeline. A label that was already stored is never a gain, so enabling a Trigger, adding a Workflow to a Project or restarting never runs on existing Issues. An Issue first seen already carrying the label is a gain, except in a Project's first Sync, which only sets the baseline. A gain detected late, after downtime or failed Syncs, still fires with no time window, and the Run holds the Issue text as Sync read it at detection.

A label that cdeck's own Issue step wrote is never a gain: cdeck records each label it writes, and while the record stands, a Sync that sees the label takes it into the baseline without firing. The record is dropped once a Sync sees the label on the open Issue of a Linked Task, or sees the Issue, open or closed, without it after having begun to read GitHub once the write had succeeded, so that your next adding fires. What cdeck does is never an Approval (ADR-0013), so no loop can form and Workflows cannot be chained through labels. Only a label you add, or a Dispatch, begins a Run.

Each observed gain is one occurrence, so removing and re-adding a label is how you run a Task again. A label that stays on fires nothing more. An occurrence on a Task that has an unfinished Run, is in Done or is no longer Linked is dropped, not queued, and leaves a dismissible note on the Card. Every other match gets its own Run, Queued in Issue-number order behind the cap of one Agent step and the Plan threshold, with no further cap.

A Trigger is live when its file is valid, unless it says `enabled: false`. Two enabled Workflows naming the same label on the same Project both stop firing and are reported as clashing; Dispatch still works. A triggered Run records the label, the time of detection and the text it holds.

## Considered Options

- **Reading `labeled` events from the timeline**: gives the time and the actor, so it could close the gap between labelling and detection, but costs a call per Issue and a second path from GitHub to the board. It still cannot tell cdeck's writes from yours, as both use your `gh` login.
- **Firing on every Sync while the label is present**: needs a record of what already ran, and makes a label a standing order.
- **Queueing an occurrence behind an unfinished Run**: it would fire later on text you never saw. Re-adding the label is cheap.
- **Allowing cdeck's labels to chain Workflows**: needs loop limits and lets one Run approve the next.
- **Switching a Trigger on inside cdeck**: a second place for state, when the file is already hand-edited.

## Consequences

- Between two Syncs a label added and removed again is never seen, and the text can change between your labelling and detection. Dispatch avoids both.
- Sync gains a record of labels cdeck wrote, dropped once the label is seen on the open Issue of a Linked Task or seen gone. A label cdeck wrote that is removed and added back before any Sync does not fire, as comparing stored state cannot see it.
