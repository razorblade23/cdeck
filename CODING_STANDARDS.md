# Coding standards

For writing and reviewing a change. The review rules are here because a review found each of them broken. What ruff, oxlint, the type check and the tests enforce is left out.

A finding names the rule, the file and line, and what goes wrong for the user.

## Before a change is done

- **The build is clean.** `make lint` and the frontend's type check (`npm run typecheck` in `frontend/`) pass with no warnings or errors, and so do the tests the change affects. The full backend suite runs once per branch, before the Pull request (see [docs/testing.md](docs/testing.md)). A warning is fixed when it appears, not later.
- **A warning is fixed, not hidden.** Look for its cause first. A new `noqa`, an `oxlint-disable` or a skipped test needs a comment saying why, and the reason can't be "to make it pass".
- **Fix it, or give it a Task: the 2x rule.** For a warning, an error or a broken rule found along the way, estimate how long the fix takes. If that is less than twice the work left on the change, fix it now. If not, make a cdeck Task for it (`cdeck task`; see [docs/task-command.md](docs/task-command.md)) that says what is wrong, how to reproduce it, what it affects, and the estimate. "It's only a warning", "later" and "out of scope" are not estimates.
- **A fix comes with a test that failed before it.** For a bug, write the test first and watch it fail for the reason the bug gives. For new behaviour, a test shows it works. A test written only after the code, never seen failing, may test nothing.
- **A main flow or a page has its browser test.** A change that adds or alters one updates its [browser test](docs/testing.md#browser-tests), and a bug in the interface gets its failing test there when only a browser can show it.
- **Check the change against this file** and the documents it points to, then say it is done. Each finding is fixed, or has its Task under the 2x rule.

## Secrets

- **No secret is committed:** no key, token, password or `.env` file, not in tests or examples either. Sensitive settings come from the environment or the data directory, and their files are in `.gitignore`.
- **Look at the diff for them** before a commit and in every review.
- **What setup needs is written down.** A new tool, account, access or setting is in [docs/setup.md](docs/setup.md), with where to get it and the versions it needs.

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

- **What an Agent or an Issue wrote is shown as such.** It stays out of push Notifications, except where a Notify step's message or an eligible Gate's message (ADR-0051) brings it in through references, and for the reason an Agent gives for a Draft (ADR-0060, ADR-0065). It is then sent as plain text, one line of up to 200 characters, encrypted for the browser.

## Words and documents

- **The change leaves no document wrong.** Search `docs/`, `GLOSSARY.md`, the ADRs and comments for the behaviour that changed. An ADR the change goes against gets an addendum, and its status line is brought up to date.
- **Glossary terms hold everywhere:** in comments, test names and messages too. Check new words against the _Avoid_ lists.
- **Link, don't copy.** A fact is written in one document and linked from the others. Documents are grouped by topic, as `docs/README.md` indexes them, not by the Task or skill that wrote them.
- **One good example beats several.** An example in a document or comment is real, complete and runnable, with no placeholders, and says why as well as what.
- **Code blocks name their language**, and headings use `#`.
- **The diff holds only the change.** A file reformatted as a whole is a finding.

## Interface

The rules are in `docs/ui-patterns.md` and `DESIGN.md`. Reviews most often find:

- a refusal shown where the user isn't looking
- a key handler on `window` that acts while another control or layer should have the key
- Enter confirming something the user hasn't read
- typed text lost when live data changes
