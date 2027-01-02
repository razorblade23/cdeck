# The database is in WAL mode, and a commit doesn't wait for the disk

Status: accepted, built (T-1232).

Taking a Task on took 30 seconds or more while Runs were active. Measured in a throwaway cdeck with about ten active Runs, their Agents writing Notes, and another program writing 300 MB/s to the same disk: in SQLite's default rollback journal each commit waits for the disk several times, and a `COMMIT` held the write lock for up to 16 seconds. Writes and reads failed with "database is locked" after their 15 seconds, and requests waited up to 14 seconds for one of the pool's 15 connections. With the disk idle, a Take on among the same Runs took at most 1.4 seconds: it is the writing that makes the holds long.

**A database in a file is in WAL mode with `synchronous=NORMAL`.** A commit then doesn't wait for the disk, except that the first one after the WAL is begun anew syncs its header, and readers and the writer don't block each other.

**A thread of its own copies the WAL into the database, every 5 seconds.** This checkpoint is the long wait that is left, up to 8 seconds in the measurement, and it holds up no one. SQLite otherwise does it inside the commit that finds the WAL 1000 pages long, and a Take on's commit took up to 4.8 seconds for it. A commit now does it only past 16 384 pages (64 MB), which the WAL reaches if the checkpoints can't keep up: while a disk is saturated, writes arrive during each one, and the WAL is not begun anew.

With both, a Take on under that load took 0.2 seconds for 95 in 100 presses and 3.2 at worst, against 5.5 to 6.9 and 12.8 before, and nothing failed.

**A power cut or a crash of the machine can undo the latest commits.** The database is not damaged, and a crash of cdeck alone loses nothing. This was chosen over WAL with `synchronous=FULL`, which waits for the disk on every commit, under the write lock.

**The pool has no limit on the connections it opens.** A request holds its connection while it waits for the write lock, or for tmux or git after a read, so a limit makes others wait behind it. The number of requests carried out at once bounds it.

**Only one thread at a time fetches the rows of a query** (added with T-1284). Python's `sqlite3` lets go of the interpreter lock and takes it back for every row. With several pages rereading, about ten threads each fetched hundreds of rows and spent their time handing the lock around: half of the server's processor time was the kernel's, and a save among them went from about 40 ms to 250 ms (median). A shorter `sys.setswitchinterval` changed nothing. Every SQLite connection of the app's engine now holds one lock of the process while `fetchall` or `fetchmany` runs, and at no other time: not while a statement is executed, which can wait for the write lock. In a trial of this, page rounds per second went from 3.9 to 7.1, the kernel's share from half to a sixth, and adding a Task with three browsers open from 0.6-0.7 s to 0.25-0.36 s (medians).

## Consequences

- SQLite keeps `-wal` and `-shm` files beside the database. No Grant may read them, as none may read the database. Anyone who copies the database by hand must stop cdeck first, and take them along if they are there.
- A query with many or large rows makes the other threads' fetches wait for it.
- A backup is turned back to the rollback journal, so that it is one file.
- WAL mode needs the database on a disk of the machine, not on a network filesystem.
- Starting and ending an Attempt still runs git and writes files under the write lock, and held it for up to 3 seconds under that load. A Take on with triage starts one. Moving that out is left to a change of its own.
