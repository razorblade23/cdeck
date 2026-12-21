# Workflow files live only at user level

cdeck loads Workflow files only from your own configuration directory, and never from a Project's repository. A file says what its Agent steps may reach (network domains, paths, Unix sockets), so one kept in a repository could be widened by a file-changing Agent step or a merged branch, which ADR-0013 rules out. Each file names the Projects it applies to.

## Considered Options

- **Files in each repository**: versioned and shared with the code, and what a reader would expect, but whatever can change the repository can then change what a Run may do.
- **Repository files that may not widen anything**: safe only with a second, user-level file for grants, and a Run's behaviour would still follow whatever the repository holds.

## Consequences

- Workflows aren't versioned with the code they work on.
- Paths specific to your machine can sit in a Workflow file, next to the Steps that use them.

## Addendum: A Workflow that depends on a repository names one Project

Verify commands name one repository's directories and tools, so a file that names several Projects can't have them for repositories that differ, and changing it for one changes it for the others.

A Workflow that depends on a repository belongs to one Project: a file whose `projects:` names only that Project. Files stay flat in the Workflows directory, never in a repository, so the decision above holds. Shared files stay valid, for Workflows that depend on no repository, such as Triage. A file is copied to one Project with `project` on duplicate.

Copies may drift apart. That is accepted, and partly wanted: each Project needs its Workflows handled differently.

### Options turned down

- **A Checks list on Edit project, with Workflows kept global** (`commands: project`): splits a Workflow over two places, and leaves Grants shared.
- **Workflow files in the repository**: an Agent step or a merged branch could widen its own Grants.
- **A folder per Project** in the Workflows directory: tidier names, but the file name identifies a Workflow, so Tracks, Drafts and the API would all have to change. Can come later.
