# The database is in WAL mode, and a commit doesn't wait for the disk

Status: accepted, built (T-1232).

Taking a Task on took 30 seconds or more while Runs were active. Measured in a throwaway cdeck with ten active Runs and another program writing to the same disk: a `COMMIT` held the write lock for up to 25 seconds, as SQLite's default rollback journal makes each commit wait for the disk several times. Others failed with "database is locked" after their 15 seconds, reads too, and requests behind them waited for one of the pool's 15 connections.

**A database in a file is in WAL mode with `synchronous=NORMAL`.** A commit then waits for no disk, and readers and the writer don't block each other. In the same measurement a Take on while Runs ran or ended went from up to 26 seconds, or an error, to under 1.2 seconds.

**A power cut or a crash of the machine can undo the latest commits.** The database is not damaged, and a crash of cdeck alone loses nothing. This was chosen over WAL with `synchronous=FULL`, which waits for the disk once per commit and still held the lock for up to 24 seconds.

**The pool has no limit on the connections it opens.** A request holds its connection while it waits for the write lock, or for tmux or git after a read, so a limit makes others wait behind it. The number of requests carried out at once bounds it.

## Consequences

- SQLite keeps `-wal` and `-shm` files beside the database. No Grant may read them, as none may read the database. Anyone who copies the database by hand must stop cdeck first, and take them along if they are there.
- A backup is turned back to the rollback journal, so that it is one file.
- WAL mode needs the database on a disk of the machine, not on a network filesystem.
- Agent steps still run git and walk the checkout while they hold the write lock. Moving that out is left to a change of its own.
