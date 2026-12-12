# The Desk is home, and a Run has one view

Most work now runs as Workflows, and your part is mostly to Answer at Gates, answer Asking Runs and review what Runs finished. So cdeck opens on the **Desk**, not the board: one list, across all Projects, of what Needs you (Sessions Waiting on you included), what is In progress and what is To review. The board, Focus view, Terminal, Start and Resume stay as they are, one tap away, and Sessions remain the tool for planning.

A Run gets one view, its own page, which replaces the Run drawer. Everything that opened the drawer (the Card's Run line, a Notification, the Workflows page) opens it. It shows the Run as a vertical timeline: Steps as rows, Child Runs under their Delegate step, and the running step expanded with its live activity and its Steering composer. On a wide screen it is the Desk's middle pane, with a pane of evidence beside it. The evidence shown is fixed per kind of Step by cdeck, not chosen by the Workflow file.

The Desk replaces **◆ n** and the count on **Workflows**. It is home on every width, with no setting to bring the board back as home.

## Considered Options

- **Keep the board as home and improve the drawer**: least change, but leaves Gates and Asking Runs behind a header badge, which is what this sets out to fix.
- **A setting for the home page**: keeps both habits, but doubles every path docs and tests cover, for a board that is one tap away anyway.
- **Ideas join the Desk**: one list for everything, but undoes ADR-0001's separation, and puts things captured for later among decisions waiting now.
- **A graph canvas for a Run**: shows branches as drawn, but doesn't work on a phone. A vertical list does, and Child Runs fit under their Delegate step.
- **Evidence chosen per Step in the Workflow file**: flexible, but adds schema for a choice that follows from the kind of Step.

## Consequences

- `/` serves the Desk. The board moves to a path of its own.
- A Desk item for a Session opens its Terminal, so Sessions waiting on you are seen where Runs are, but the board stays where Sessions start.
- Child Runs are listed on their own only when they need you; otherwise under their Parent Run, so a Breakdown shows one item To review, not one per Sub-issue.
- Evidence that cdeck has no source for, such as CI checks, is left out until something reads it.
