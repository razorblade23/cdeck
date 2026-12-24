# Workflows made of several files

A Workflow stays one file. cdeck does not load prompts from files of their own, and has no Steps shared between Workflows.

## Why this is out of scope

Workflows do repeat each other: `fix`, `suite` and `describe` Steps are often copied from one file to the next. But those Steps depend on their Project, on its directories, tools and rules, so a shared one would fit few Workflows beyond that Project's own. ADR-0014 already accepts that copies drift apart, and partly wants it.

Against that small gain, sharing would add to a system that is already complex:

- **One edit would change several Workflows.** The check for widened Grants and the summary of a Draft (ADR-0060) look at one file. They would have to cover every Workflow that uses the shared part.
- **The editor would need a second kind of file**, and a way to show who uses it.
- **Renaming or deleting a shared part could break Workflows** that nobody was looking at.
- **A file could no longer be read alone.** Today it holds everything its Runs will do.

A step's `skill:` already shares instructions between Workflows. For the rest, an Agent can make the same change in several files and submit a Draft of each.

## Prior requests

- T-900: "Workflows made of several files: prompt files and shared steps"
