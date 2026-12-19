# Step code reaches Runs through the RunContext and AgentSteps Protocols

Status: accepted.

Twelve workflow modules took `runs: "Runs"` and reached into its private members (`_git`, `_fail_step`, `_begin_next`, `_do_what_is_due`, ...).
Each copied by hand the transaction that a step makes when it asks git or GitHub outside the write lock: commit, ask, take the lock, forget what is due, refresh, check that the Run has not ended and the Step was not Retried, write, commit, do what is due.
"Succeed the Step, then begin the next" was written out in about thirteen places.
The Cancel and Retry races therefore had no one home and no one set of tests.

So step code is typed against two Protocols in `workflows/run_context.py`, which imports nothing from `runs`, so a step module imports them at the top and needs no lazy import to dodge a cycle. `Runs` implements both, with public methods. They are not a wrapper class.

`RunContext` is the hot set: `git`, `github`; `fail`, `begin_next`, `succeed`, `wait_at_gate`, `notify`, `check_merges_after_commit` (which like `notify` is due on commit); and the transaction: `begin_look(step)`, `relock(db, run, step, look)`, `still_unfinished(look)`, `lock(db)`, `commit(db)`.
`AgentSteps(RunContext)` is the long tail of step code that starts Agents: Sessions, Worktrees, Attempts, step adapters, validation and limits. A module that needs none of it takes `RunContext`, the rest take `AgentSteps`. It is the named seam that T-764 splits further.
`triggered_runs` is a driver that begins Runs from Trigger firings, not the code of a step, so it takes `Runs` itself and calls its public methods.

One race rule: `relock` always checks the stale look and always rolls back when the Run has ended, the Step is not running or the look is stale.
`succeed` always clears waiting, stamps `finished_at`, sets the Run running and calls `begin_next`.
`commit` is the only way a transaction that called for Notifications commits.
The context module also owns `_Look`, `_RunEnded`, `_Due` and `has_ended`.

Two exceptions are accepted. A Merge step's Merged outcome is the one write that survives a Cancel: GitHub has merged the code, so the Step records it even if the Run has ended meanwhile, and it takes `lock` and checks `has_ended` itself, not `relock`. `admission.start_waiting` has no Step look, as it starts from the Run's waiting Step, so it takes `lock`.

Moving onto the rule changed three behaviours. `merge_fixes` drops a look whose Step was Retried meanwhile. `delegating` rolls back when its Run has ended or its Step begun again. `branch_merging.branch.save` takes the caller's look and drops a save whose Step was Retried since.

The race rules are tested once, at the context. Steps are tested directly against `StepContext`, with no second implementation of the rules to drift (`docs/testing.md`).
