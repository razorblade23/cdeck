# Agent steps outlive cdeck, and Runs are stored

A running Agent step survives cdeck stopping or restarting. Each runs under a small detached supervisor that records its events and outcome on disk and enforces its time and spend limits, so cdeck only observes it, and carries the Run on once it is back up. An implement step can take an hour, and cdeck restarts whenever it is upgraded, or on every code edit in development.

A Run and its Steps are recorded in cdeck's database, with each Agent step's event log as a file in its data directory. A Run is history that has to outlive every process, so ADR-0005 keeps covering Sessions only. Both are kept until the Task is deleted.

## Considered Options

- **A step as a child of cdeck**, failed when cdeck restarts: much less to build, but paid, half-finished work is lost.
- **Run state in tmux**, as for Session state: one pattern for both, but a Run's record has to survive the end of its processes and a reboot.

## Consequences

- A reboot, or anything else that leaves a step without an outcome, fails it as interrupted.
- Stopping cdeck doesn't stop spending. Under systemd, steps need `KillMode=process`, as Sessions do.
- A supervisor started by an earlier version of cdeck may still be running after an upgrade, so what it records has to stay readable.
- Unfinished Runs carry on however long cdeck was down. A Condition, Issue or Notify step caught halfway is carried out again, so a Notification may be sent twice.
- The branch and tag check of ADR-0013 may run long after its step ended, and then sees more changes that weren't the step's.
