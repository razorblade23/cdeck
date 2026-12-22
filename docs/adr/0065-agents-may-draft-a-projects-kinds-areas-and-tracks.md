# Agents may draft a Project's Kinds, Areas and Tracks, which only you save

Status: accepted, built (T-949). Extends [ADR-0060](0060-agents-may-submit-workflow-drafts-that-only-you-save.md).

An Agent can propose a Workflow (ADR-0060) but not the rules that send Tasks to it. Those are the Project's Kinds, Areas and Tracks ([ADR-0061](0061-triage-assesses-and-a-projects-tracks-route.md), [ADR-0064](0064-each-project-has-its-own-kinds.md)), which only you may save, since a Track decides what runs without you. So an Agent that set up Workflows for a Project had to leave you a list of settings to type in.

An Agent in a Session may now submit a **Draft of its Project's lists** with `cdeck project draft`, giving a reason. cdeck keeps it apart from the Project: routing, Triage and the Cards go on using the saved lists. You get a Notification, and Edit project offers the Draft. **Open draft** loads it into the form as unsaved changes, with a summary of what it changes and which waiting Tasks it would send elsewhere. Only your **Save**, the usual one with its usual checks, makes it the Project's.

- **One Draft per Project, holding all three lists.** They are checked against each other, and a new Kind is of no use without the Track that names it. A new Draft replaces the old one.
- **Whole lists, not changes.** The order of the Tracks decides which one wins, so a change means nothing without the list it is made in. A list the Agent leaves out is kept as it is.
- **An invalid list is refused at once**, with the reason a save gives, while the Agent is there to fix it. Two things don't refuse a Draft but show as blocking its save, as you or time may settle them: a Track whose Workflow isn't there yet, which may itself be a Draft, and a dropped Kind or Area that a Task still has.
- **Only for the Project of the Agent's Session.** An Agent outside a Session works in no Project, so it is refused.
- **Stale means that the lists changed**, not the Project: a new colour or merge method doesn't matter to it.

## Considered Options

- **A Draft per list**: three to open and save in the right order, each invalid without the others.
- **Single changes** ("add this Track above that one"): they would have to be merged into lists that have moved on, and you would approve an outcome nobody had looked at.
- **One bundle with the Workflow Drafts it needs**: a save across files and the database that can fail halfway. The missing Workflow is named as blocking instead.
- **The Agent saves, and you undo**: a Track could send work past its Gates before you saw it.

## Consequences

- The summary routes the waiting Tasks by the Draft's rules, so you see what a reordering does before you save it.
- The Triage Workflow's pick, and every other Project setting, stays yours alone and can't be drafted.
- As in ADR-0060, the author of a request is a record and no security boundary.
