# Step kinds answer with a Progress that the core settles

Status: accepted.

After ADR-0054 and ADR-0055 the code of most Step kinds lives in modules of its own (`branch_merging`, `delegating`, `merge_steps`, `merge_fixes`, `verifying`), but `runs.py` still decides when each is called, by branching on `Step.type` at every point of a Run's life: beginning a Step, the look, the Step a Queued Run waits to start an Attempt of, an Attempt's end, Retry and Accept. `occupancy` branches on it too. Adding or changing a kind meant finding each of those places, and to read what a Merge step does you had to follow it through six methods.

So each kind implements one `StepKind` Protocol, and `runs.py` looks the kind up in a closed registry keyed by `Step.type`. A test checks the registry against every kind in `schema.json`, and the Blockers step, which cdeck writes itself. `Step.type` and the Workflow file's `type:` keep their names: the code says "kind", as the glossary does.

A kind does not set its Step's or its Run's state. Its synchronous hooks (`begin`, `resume`, `accept`, `attempt_ended`) return a `Progress`: `Done(output)`, `Failed(reason, message)`, `Skipped(reason)`, `AtGate`, `Asking(questions)`, `AtJoin`, `CarryOutAtLook(limits)`, `LaunchAttempt(number, limits)` or `Running`. The core applies it with `settle(step, progress)` on the Run context. A kind's `look` writes to git or GitHub between two transactions, so it cannot return its answer: it keeps the ADR-0054 transaction (`begin_look`, the outside work, `relock`) and ends with `settle` itself, then `commit`. `succeed` and `fail` become two forms of `settle`. "Succeed the Step, then begin the next" therefore exists once, whichever path reaches it.

A `retry` hook defaults to the generic reset of the Step and its Run, then `resume`. The Blockers step overrides it, because its Retry leaves the failed Step as it is and makes the merges anew in a Step of its own (ADR-0049).

Attempts stay in the core: launching, supervising, reading the outcome, the near-limit Notification, falling back from a local Backend and running Verify commands. A kind asks for an Attempt with `LaunchAttempt` and hears its end in `attempt_ended`. Verify rounds are the Agent kind's, decided in its `attempt_ended`. Each kind also owns its facts: whether it changes files (for `occupancy`), whether it runs Attempts and whether it is carried out at the look. The tuples other modules query, such as `ATTEMPT_STEP_TYPES`, are derived from the registry.

A kind is exported from where its code already lives. `workflows/step_kinds/` holds the Protocol, `Progress`, the registry and the small kinds (Notify, Condition, Gate, Issue, Task, Agent, Model). The Combine and Blockers kinds are exported by the `branch_merging` front, the Delegate and Join kinds by `delegating`, and the Merge kind sits next to `merge_steps`. A static test fails if `runs.py`, `occupancy.py` or `routers/runs.py` compares a Step's kind to a literal.

The checks of a Workflow file in `files.py` are not behind the seam: they run when the file is read, mostly across Steps, and follow the schema. Nor is the Run page's view.

## As built for the Merge kind

`settle(db, run, step, progress)` is on `RunContext`; `succeed` calls it with `Done`, and `fail`, which takes no session, does what `Failed` does itself. The registry builds its kinds on the first lookup, because `occupancy` asks it and the board imports `occupancy`, while the kinds import the board; `step_kinds` itself imports nothing heavy. Kinds not yet ported are named in `step_kinds.UNPORTED`, which a test checks against `schema.json` and the Blockers step. `Skipped(reason)` makes the Step skipped, with the reason as the user is shown it, and begins the next; the Merge kind's look settles with it.

The Issue and Task kinds are in `step_kinds/` and the Delegate and Join kinds in `delegating`. The first three are carried out at the look and are begun, and begun again by a Retry, as `CarryOutAtLook` (`LookedAtKind`); a Join step is begun and resumed as `AtJoin`, and its look is that of a Run At a Join. None of the four is Accepted. What the Issue and Task looks ask of the Runs beyond the context (`values`, `comment_on_issue`, `sync_project`) is on `AgentSteps`.

The Combine and Blockers kinds are in `branch_merging/kinds.py`, exported by the front as `COMBINE_KIND` and `BLOCKERS_KIND`; both are carried out at the look, and begun as `CarryOutAtLook`. A Combine step is Accepted, which the other looked-at kinds are not: only where its Attempt kept what it resolved (ADR-0038). Two things came with them. `check_accept` is a hook that refuses an Accept by raising before anything is changed, and an Accept is now the kind's own to change: `accept` does what it needs to the Step and its Attempt (`reopen_for_accept` is what the Merge kind does), and the core settles its Progress. The Blockers kind overrides `retry` (ADR-0049): the Step stays as it ended and the Run runs, written through `flush_run` on the context, and the merges are made anew in a Step of its own. A merging Step's `attempt_ended` answers `Running`: `conflicts` fails the Step or leaves the Run Asking through the context, because what a Conflict's Attempt gave is taken in git as well as in the records. The Gate's Answer, Cancel, failure and the stop sweep stay verbs of the front, `runs.py` calling them by what they do, not by the Step's type.

## Considered options

- One object per kind that writes its own state changes at every hook: rejected. Each kind would write the Step's and the Run's states itself, and the copies of "succeed, then begin next" would come back once per kind.
- Grouping kinds into families (instant, waiting, carried out at the look, Attempt) with a branch per family left in `runs.py`: rejected, because Combine and Merge are carried out at the look and also start Attempts, so they belong to two families.
- One module per kind under `step_kinds/`, calling into the packages that hold the logic: rejected, as it brings back the thin delegations ADR-0055's review complained of.
- Letting a kind's hook return a generic "handled" for the Blockers step's Retry: rejected in favour of a `retry` hook it overrides, which says what happens.
