# Step code reaches Runs through a RunContext Protocol

Status: accepted.

Twelve workflow modules took `runs: "Runs"` and reached into its private members (`_git`, `_fail_step`, `_begin_next`, `_do_what_is_due`, ...).
Each copied by hand the transaction that a step makes when it asks git or GitHub outside the write lock: commit, ask, take the lock, forget what is due, refresh, check that the Run has not ended and the Step was not Retried, write, commit, do what is due.
"Succeed the Step, then begin the next" was written out in about thirteen places.
The Cancel and Retry races therefore had no one home and no one set of tests.

So step code is typed against `RunContext`, a Protocol in `workflows/run_context.py` that imports nothing from `runs`, and `Runs` implements it.
It is not a wrapper class and not merely public methods on `Runs`, so a step module takes the Protocol, not `Runs`, and needs no lazy import to dodge a cycle.

It offers the hot set only: `git`, `github`; `fail`, `begin_next`, `succeed`, `wait_at_gate`, `notify`; and the transaction: `begin_look(step)`, `relock(db, run, step, look)`, `still_unfinished(look)`, `lock(db)`, `commit(db)`.
The rarer members stay private on `Runs` until a later change names them (`_launch`, ...). Those that start Agents and handle Sessions, Worktrees and adapters (`session_host`, `has_adapter`, `session_holds`, `make_worktree`, `attempts_of`, `running_attempt`, `start_attempt`, `wait_while_asking`), and the limits and the rest of the long tail that step code asks (`launch`, `waiting_step`, `check_merges`, ...), are a second Protocol, `AgentSteps(RunContext, Protocol)`, so that the hot set stays small; `Runs` implements both with public one-line methods beside the private ones. A step module whose code needs any of them takes `ctx: AgentSteps`, the rest take `ctx: RunContext`. `AgentSteps` is the named seam that T-764 splits further.

One race rule: `relock` always checks the stale look and always rolls back when the Run has ended, the Step is not running or the look is stale.
`succeed` always clears waiting, stamps `finished_at`, sets the Run running and calls `begin_next`.
`commit` is the only way a transaction that called for Notifications commits.
The context module also owns `_Look`, `_RunEnded` and `_Due`.

The race rules are tested once, at the context (`tests/test_run_context.py`).
A step is tested directly with `StepContext` (`tests/step_context.py`): the real rules over a real SQLite database and the fake git and GitHub, recording how the step settled and never beginning the next one.
There is no in-memory adapter: a second implementation of the rules would be a second place for them to drift.

A Merge step's merge is the one write that survives `relock` returning False: GitHub has merged the code, so the Step records it even if the Run has been Cancelled meanwhile.
That step takes `lock` and checks `has_ended` itself.

The other step modules move onto the Protocol one family at a time.

Addendum (T-797): the Protocol keeps the hot set. The long tail that step code needs for Agents, Attempts, Sessions, Worktrees, validation and limits is a second Protocol, `AgentSteps(RunContext)`, in the same module; a module that needs none of it takes `RunContext`.
`Runs` implements both, with a public alias beside each private original (`validation_context`, `read_workflow`, `launch`, `after_output`, `note_head`, `branch_head`, `findings`, `snapshot`, `busy_tasks`, `adapter_module_path`).
`delegating` now follows the one race rule: it takes `relock`, so a Run ended meanwhile, or a Step begun again, rolls the transaction back.
`RunContext` gains `check_merges_after_commit(task_id)`, which like `notify` is due on commit: git is asked about the Task's blockers once the transaction has committed.
