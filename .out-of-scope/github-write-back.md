# Write-back of a Task's state to its Issue

Moving or finishing a Task writes nothing to GitHub. cdeck doesn't turn a Column into labels on the Issue, doesn't close the Issue when its Task reaches Done, doesn't post the Handoff note as a Comment, and doesn't publish Local Tasks by itself.

## Why this is out of scope

The request comes from when GitHub Issues were the source of truth and the board a view on top of them. ADR-0036 turned that round: cdeck owns the work, and GitHub is an intake. It weighed write-back and rejected it.

**No field is written on both sides.** GitHub owns an Issue's title, body, Comments and open or closed state. cdeck owns everything else about a Task. So there is nothing to reconcile, and no conflict rules are needed. Write-back would bring both back.

**Labels are cdeck's own.** An Issue's labels are copied once, when it first comes onto the board. Labels sent back to GitHub would be a second copy that goes out of date.

**A Pull request already closes the Issue.** cdeck puts `Closes #N` in the description of a Linked Task's Pull request, so merging it closes the Issue on GitHub.

**A Handoff note is for you.** It says where you left off in a Session. On an Issue, everyone who can read the Issue would see it.

## What there is instead

- **Publish as Issue** creates an Issue from a Local Task, by hand and after a preview.
- A Workflow's Issue step may comment on the Issue.
- A Linked Task that is finished while its Issue is open says so on its Card and in its panel, with a link to the Issue.

The gap that stays: a Task finished without a Pull request, or as `wontfix`, leaves its Issue open until you close it on GitHub. A **Close Issue** button for this was offered during triage and turned down.

## When to look at it again

- Closing Issues by hand becomes a regular chore. The button, pressed by you and never set off by moving a Card, is then the smallest answer. It would need a change to ADR-0036, which limits what cdeck writes to GitHub.
- People who use cdeck with collaborators ask for the board's state to be visible on GitHub.

## Prior requests

- T-13 (#92): "GitHub write-back: update labels, close Issues and comment Handoff notes"
