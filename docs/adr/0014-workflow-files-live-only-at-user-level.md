# Workflow files live only at user level

cdeck loads Workflow files only from your own configuration directory, and never from a Project's repository. A file says what its Agent steps may reach (network domains, paths, Unix sockets), so one kept in a repository could be widened by a file-changing Agent step or a merged branch, which ADR-0013 rules out. Each file names the Projects it applies to.

## Considered Options

- **Files in each repository**: versioned and shared with the code, and what a reader would expect, but whatever can change the repository can then change what a Run may do.
- **Repository files that may not widen anything**: safe only with a second, user-level file for grants, and a Run's behaviour would still follow whatever the repository holds.

## Consequences

- Workflows aren't versioned with the code they work on.
- Paths specific to your machine can sit in a Workflow file, next to the Steps that use them.
