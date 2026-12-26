# Agent steps may read their Task's files

Status: accepted, all built. Amends ADR-0013.

You can attach files to a Task as you make it: a screenshot, a PDF, a log. cdeck keeps them in its data directory and names each one's path in the Task's body. An Agent step gets that body, but its sandbox hides the data directory, and no Grant may name a path in it. The step would be told of a file that it can't open.

**An Agent step may read the files kept for its Run's own Task.** They are in one directory per Task, which holds only what you uploaded for it, from the **+** form or from its Terminal. cdeck works the directory out from the Run's Task at each launch, and opens it only if it exists. What the body says has no part in it, so text that a stranger wrote can't open anything.

**It is cdeck's own doing, and no Grant.** The request carries the directory apart from `grants`. The policy on read paths is unchanged: a Workflow file that names any path in cdeck's data directory, this one included, is still refused.

**No step may write there**, not even one that changes files.

**A file is never an instruction.** An attached `CLAUDE.md` is something to read if asked to, not something to follow. For Claude Code the directory is therefore one of the settings' `permissions.additionalDirectories`, not given by `--add-dir`: with the variable that makes a step load its own repository's `CLAUDE.md`, one in a directory added by `--add-dir` is loaded too. Codex looks for its `AGENTS.md` in the step's own repository, not in what its profile lets it read.

## Considered Options

- **Copying the files into the step's private directory**: no new path to open, but up to 30 MB each at every Attempt, and the paths in the body would be wrong.
- **Opening the paths named in the body**: needs no directory per Task, but the body may hold text that strangers wrote.
- **Letting a Grant name the directory**: each Task has its own, so no file could name it, and the policy would get an exception.
- **Only `allowRead` for Claude Code's sandbox**: covers shell commands, but not the Read tool, which images and PDFs need. An `allow` rule for Read doesn't help either, as reads outside the working directories are blocked whatever it says.

## Consequences

- A step can read everything ever uploaded for its Task and not yet removed, also what you sent to its Terminal before. Images pasted into a Session are kept elsewhere, and stay out of reach.
- An uploaded file can steer the Agent as any text it reads can. The barriers of ADR-0013 hold all the same.
- A step with a domain Grant could send the files out.
- A Child Run gets the files of its own Task, not those of the Parent Task, even if the Child Task's body names them.
- Model steps have no tools, so they see only the path in the body.
- Tried on Claude Code 2.1.351 with a stand-in for its API: the Read tool opened a text file and an image, Write and Edit were refused, another Task's file was refused, and an attached `CLAUDE.md` was not loaded. Claude Code's shell commands, and Codex as a whole, have not been tried: their sandbox doesn't start inside another one, where this was built. Their access rests on the same settings as that of the step's directory and of Grants.

## Addendum: files from Edit and from Notes

Files also come from a Task's **Edit** form and from the forms for a Note, into the same directory. Those from **Edit** have their paths added to the body, but a Note's file is named in that Note, not in the body. What a step may read is unchanged.
