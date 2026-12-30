# Agents may submit Workflow Drafts, which only you save

Status: accepted (T-718). Amends [ADR-0022](0022-the-web-may-write-workflow-files.md). Built (T-718); the slice that saves an opened Draft, T-880, completed it. Extended by [ADR-0065](0065-agents-may-draft-a-projects-kinds-areas-and-tracks.md) to a Project's Kinds, Areas and Tracks. Updating a copy of a shipped Workflow goes by a Draft too ([ADR-0079](0079-an-agent-updates-your-workflow-copies-by-a-guide-and-old-files-keep-working.md)).

cdeck is agent first: an Agent that works in a Project knows best what Workflow suits it, and you adjust it later. Until now an Agent could not touch Workflow files at all, because a file can widen its own Grants, MCP servers and Trigger, and ADR-0022 records that the widening confirmation is no defence against a request to the API.

An Agent may now submit a Draft through `cdeck workflow draft`: the whole text of a new file, or of a changed one, with the version of the file it was written against, the Task and Session that wrote it and a reason. cdeck keeps it outside the Workflows directory, so it is never listed as a Workflow and never runs. There is one Draft per file, and a new one replaces the old. An Agent may draft a new file, or a change to a file whose `projects:` names the Project it works in. You get a Notification, and the Draft shows on the Workflows tab. **Open draft** loads it into the editor as unsaved changes, with a summary of the Steps added, removed and changed, the Projects and Grants, MCP servers and Triggers it widens, and a warning if the file has been saved since the Draft was written. Only your **Save**, with the usual checks and confirmation, makes it a Workflow. **Discard** drops it.

## Considered Options

- **Read-only commands only**: Agents list, explain and validate, and you copy the YAML into place yourself. This was turned down because it adds a manual copy step for every Workflow an Agent builds.
- **Agents write files directly, and a file stays undispatchable until you confirm what it widens**: this was turned down. A file on disk would be half trusted, and every reader of Workflow files would have to know about that state.
- **Agents write files freely**: this was turned down. An Agent could give a later step of its own network access or a Trigger.

## Consequences

- Nothing an Agent writes runs until you have saved it, so the ADR-0022 risk is no greater than before. An Agent step whose Grants reach cdeck's API could still call the web's write endpoints directly, as it could already.
- Workflow files stay user-level ([ADR-0014](0014-workflow-files-live-only-at-user-level.md)). "Specific to a Project" means a file whose `projects:` names only that Project.
- A Draft is a whole text, not a patch, so what you save is what you see in the editor.
