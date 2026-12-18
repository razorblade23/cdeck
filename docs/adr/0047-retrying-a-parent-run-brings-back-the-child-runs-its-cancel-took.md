# Retrying a Parent Run brings back the Child Runs its Cancel took

Status: accepted. Amends ADR-0024.

## Context

Cancelling a Parent Run cancels its unfinished Child Runs (ADR-0024). So a Parent retried alone would pass its Join with nothing: every child is Cancelled, and the Join counts them so. And a child retried alone becomes an orphan: its Parent's Join has gone by, and a child stacked on it would wait for a blocker that nothing is waiting for.

## Decision

Children cancelled with their Parent get `cancelled_by` `parent_cancelled`, so that a Retry of the Parent can tell them from those you or cdeck cancelled for another reason.

One Retry of the Parent Run, cancelled At its Join, approves the Parent's text and the text of every returning child, all or nothing. `POST /api/runs/{id}/retry` takes `children`, the approved text by the id of each child's Task. Under the write lock the set that returns is worked out again, and the Retry is refused with `issue_changed` if `children` isn't exactly that set or any text differs from what was approved. Everything is restored in one transaction, so that a look at the Join never sees part of it. The Parent goes back At its Join; each child carries on from the Step where it ended, as a Retry of it would, and one that ended with no Step goes back to Queued.

Children that can't return, or that build on one that doesn't, stay Cancelled, and the Join counts them as Cancelled. Child Runs are never retried apart from an unfinished Parent: a Cancelled one is refused as before, and a Failed one only while its Parent is unfinished.

## Why

It keeps the per-Task Approval (ADR-0013): every text that comes back is text you were shown and approved, and nothing begins on text that changed. It keeps the all-or-nothing behaviour of Delegate, which begins every Child Run or none. And it never leaves an orphan, or a Run Queued for a blocker that won't Complete.

## Considered Options

- **Retrying a Parent alone, leaving its children Cancelled**: the Join would pass with nothing, which isn't what a Retry of a Delegation means.
- **Retrying each child on its own**: each would be an Approval of its own, and a child could come back without its Parent waiting for it.
- **Bringing every Cancelled child back whatever stopped it**: it would undo a child you Cancelled yourself, and would restore Runs on Tasks in Done.
