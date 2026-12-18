# Coding standards

For reviewing a change. Each rule is here because a review found it broken. What ruff, oxlint, the type check and the tests enforce is left out.

A finding names the rule, the file and line, and what goes wrong for the user.

## One rule, one place

- **The interface offers only what the server accepts.** For each new button, choice or field, find the check in the backend that could refuse it. A choice that is always refused isn't shown. A choice copied from a similar control is suspect: its rules may differ.
- **A rule used twice is one function.** Who wrote a Note, why a Run waits and whether a Task can Move are each worked out in one place. A copy in another page or Agent adapter is a finding.

## Changes that happen at once

Requests, the run observer, the Session watch and Sync all write.

- **Check and change under one lock.** A limit, a claim or "is it still waiting" is read after `lock_out_other_changes`, in the same transaction as the change it allows. A commit between the two lets go of the lock.
- **Look again just before what can't be undone:** a merge, a push, a deletion, putting a branch back. After slow work, such as a push or a wait, what you read earlier is old.
- **Name the exact target.** A request to act on an Attempt, a tip or a commit carries its id, and is refused if that is no longer the current one.
- **Delete only what is provably yours.** Several cdecks can share a data directory, and a commit of the user's can be on the branch. Not knowing an owner is no proof that there is none.

## Loops and queries

- **One bad item doesn't stop the rest.** A pass over all Runs, Attempts or Projects catches and logs per item, and doesn't try a failing one again on every look.
- **Work on each look stays small.** The observers look every second: no reading a whole growing file, and no lock held during file, git or network work that could be done before it.
- **Order before taking the first.** `.first()` without `order_by` picks any row.
- **Now spans all Projects.** A board's `now` holds other Projects' Tasks: filter by Project where you mean one.
- **A fixed path segment can hide a name.** With `/backends/{name}`, a route `/backends/local-cap` makes a Backend of that name unreachable: reserve the name, or put the route elsewhere.

## Untrusted text

- **What an Agent or an Issue wrote is shown as such.** It stays out of push Notifications, except where a Notify step's message or an eligible Gate's message (ADR-0051) brings it in through references. It is then sent as plain text, one line of up to 200 characters, encrypted for the browser.

## Words and documents

- **The change leaves no document wrong.** Search `docs/`, `GLOSSARY.md`, the ADRs and comments for the behaviour that changed. An ADR the change goes against gets an addendum, and its status line is brought up to date.
- **Glossary terms hold everywhere:** in comments, test names and messages too. Check new words against the _Avoid_ lists.
- **The diff holds only the change.** A file reformatted as a whole is a finding.

## Interface

The rules are in `docs/ui-patterns.md` and `DESIGN.md`. Reviews most often find:

- a refusal shown where the user isn't looking
- a key handler on `window` that acts while another control or layer should have the key
- Enter confirming something the user hasn't read
- typed text lost when live data changes
