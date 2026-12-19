# Merging steps live behind one front in a `branch_merging` package

Status: accepted.

The Combine step (ADR-0029, ADR-0038) and a Child Run's step that merges its blockers (ADR-0049) were nine flat modules in `workflows/`. Inside, they were layered well, each docstring saying what it may import. Outside, they were shallow. `runs.py` called five of them at about ten points of a Run's life (carry out, Attempt end, Cancel, fail, the stop sweep, Accept, the Gate's Answer, carrying on without answering, ref checks) and had to know their order. `blockers_steps` reused the Combine step's private `_begin` and `_merge_children` through public aliases. `cancelling`, `retry_plan`, `merge_fixes`, `run_lookup` and the Run page router read their records directly.

So they move into one package, `cdeck.workflows.branch_merging`, whose `__init__` is the front: the only thing outside code imports. The files move rather than being rewritten (`record`, `branch`, `resolutions`, `conflicts`, `gate`, `steps`, `blockers`, `resolving`, `policy`) and keep their internal import ladder. A static test, in the style of `test_agent_imports.py` (ADR-0009), fails if any module outside the package imports past the front.

`runs.py` keeps an explicit call at each point of the Run's life, but each call is a single front verb (`carry_out`, `attempt_ended`, `before_cancel`/`cancelled`, `failing`, `put_back_awaiting`, `gate_answered`, ...). There is no hook registry for step kinds: that would change every step kind and is a decision of its own. What differs between the two steps is a `Policy`, a frozen value with two instances, `COMBINE` and `BLOCKERS`, picked by `Step.type`. It says what is merged, whether an Agent may resolve a Conflict at all, the Agent's definition, the merge as Attempts record it (which carries whether the Agent may ask and whether a Gate follows), the Conflict's failure reason, what the Agent is told, how the step finishes and which other failures fail it. A plain Combine step with no `resolve` comes in behind the same `carry_out` but keeps its own all-at-once merge, which fails with nothing changed and nothing to put back.

`combining.py`, which reads the output of a succeeded Combine step for Pull request text, the Merge step and rendering, stays outside the package: that output is a published shape, not the steps' working record. The working records (`Step.combining`, `Attempt.merging`) keep their stored JSON unchanged and still have one owner, now private to the package. The Merge step's fix rounds reach `Attempt.merging` through the front.

The move changed no behaviour.

## Considered options

- One file in place of nine: rejected. The internal layering was sound, and a 2,700-line module hides it.
- A front module beside the nine files with no package: rejected, because nothing would stop outside code from importing past it.
- Moving the plain Combine step onto the one-at-a-time path: rejected, because it would add put-backs where nothing moves today.

## As built for the Merge step

The Merge step (ADR-0042, ADR-0048) follows the same pattern. Its three flat modules moved into `workflows/merge_step/`, with no change in behaviour: `merge_kind` is `merge_step.kind` (the Step kind `MERGE`, ADR-0056), `merge_steps` is `merge_step.deciding` (what a look at the checks comes to) and `merge_fixes` is `merge_step.fixing` (a round of fixing failed checks), and the owed finish, once `Runs._finish_merged_tasks`, is `merge_step.finishing`. The old modules are gone.

`merge_step/__init__.py` is the only front: `MERGE`, `finish_owed` (the owed finish), `agent_definition`, `stored_output`, the outcome types (`Skipped`, `Failed`, `Merged`, `Waiting`, `Fix`, `Stopped`) and the few names tests need (`SKIP_TEXT`, `accepted_head`, `failed_checks_message`, `stands`, `carry_on`). Code outside imports only from it, tests included. `tests/test_merge_step_imports.py` fails if any module outside the package, or any test, imports a part. The one reach past the front is `conftest.py`'s monkeypatch of `deciding.NO_CHECK_AFTER`, and `test_merge_fixes_direct.py`'s of `fixing.read_excerpts`: both are string targets, not imports.

The front imports only `deciding` and `finishing`, so `run_lookup`, which `kind` and `fixing` build on through `run_context`, can import it. `MERGE`, `stands` and `carry_on` are found when first asked for, by a module `__getattr__`. `board/merging.py` stays where it is, and the Merge-only Step columns (`checks_wait_started_at`, `checks_looked_at`, `checks_seen`, `finish_owed`) stay, with no migration.
