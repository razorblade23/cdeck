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
