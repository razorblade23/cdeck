# Working beside other Agents

Several Agents work on this repository at once, each in its own worktree, and the user's own cdeck runs on the same machine. Read this before you run cdeck by hand, add a migration or an ADR, or merge a branch.

## The user's own cdeck

Port 8420, `~/.local/share/cdeck`, `~/.config/cdeck`, `backend/cdeck.db` in the main checkout and the user's tmux server are live. Leave them, and other Agents' branches and worktrees, as they are.

- **See a page or call the API:** `sh scripts/preview.sh 'COMMANDS'` runs a throwaway cdeck with sample data on a free port, and stops it. The head of the script lists what your commands get. Extend its sample data there if a state is missing, rather than writing a script of your own.
- **Start cdeck another way** only if the preview can't do it. First set `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME`, `TMUX_TMPDIR`, `CDECK_DATABASE_URL`, `CDECK_PORT`, `CDECK_BACKUP_ENABLED=false` and `CDECK_SYNC_TIMER_ENABLED=false`. Start `backend/.venv/bin/cdeck` itself: with `uv run cdeck`, `$!` is uv's pid, and stopping it can leave the server running.
- **Run the real `claude` in a throwaway cdeck** only with a tmux server you started first, without `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CONFIG_HOME` and with `DISABLE_AUTOUPDATER=1`, as a Session gets its environment from that server. With `XDG_DATA_HOME` moved, Claude Code installs itself there and points the user's `~/.local/bin/claude` at the copy, which breaks their `claude` once you delete the directory. Check `readlink ~/.local/bin/claude` before and after.
- **Stop a process** by the pid you saved when you started it. A pid found by searching `ps` or `ss` for a port number has already been another program's.
- **`cdeck` on the `PATH`** is the user's live one. Use it for `cdeck task` only.
- **GitHub:** tests and trials use the fakes in `backend/tests/`.

## API types

After a change to a request or response model, regenerate `schema.d.ts` from your own worktree, and build the frontend, even if your Task has no frontend part:

```sh
sh scripts/preview.sh 'cd frontend && API_URL=$URL npm run gen:api'
```

If it conflicts in a merge, regenerate it instead of resolving it. A request field with a default other than `None` is required in the generated types; for an optional one use `| None = None`.

## Migrations and ADRs

- Take the next free number. Put a new migration's number in `LATEST_MIGRATION` in `backend/tests/test_numbering.py`.
- If that line conflicts when you merge, another branch took your number: rename your file, and change its `revision`, its `down_revision` and `LATEST_MIGRATION`. An ADR whose number was taken is renumbered too, with every mention of it.
- Add a column to `task` with a plain `op.add_column`. `op.batch_alter_table("task")` rebuilds the table and drops its AUTOINCREMENT, so that numbers of deleted Tasks are used again. If a rebuild can't be avoided, pass `table_kwargs={"sqlite_autoincrement": True}` and keep the sequence.
- The database doesn't enforce foreign keys. What deletes a Task must delete your new rows too ([how](../testing.md#a-new-table-with-task-or-run-ids)).

## Keeping merges small

- Put new behaviour in a module or component of its own, with a small hook where it is called. `backend/src/cdeck/workflows/runs.py`, `frontend/src/index.css` and `docs/workflows/spec.md` are the files branches conflict in most.
- Change only the lines your Task needs. The frontend has no formatter: match the file (single quotes, no semicolons), and don't run prettier.
- In a merge, keep what both sides do, then run the tests of the files that conflicted.
