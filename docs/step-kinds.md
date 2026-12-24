# Step kinds

How a Run reaches the code of a Step, for the one who adds or changes a Step kind.
The design is [ADR-0056](adr/0056-step-kinds-answer-with-a-progress-that-the-core-settles.md); this is the short form.

## The seam

`Runs` does not branch on `Step.type`.
It looks the Step's kind up in the closed registry (`backend/src/cdeck/workflows/step_kinds/registry.py`, `kind_for`, which raises `KeyError` for a type that is none) and asks it.
A kind implements the `StepKind` Protocol (`step_kinds/kind.py`; `KindBase` has the defaults, `LookedAtKind` the ones for a Step cdeck carries out itself at the look):

- `begin`, `resume`, `accept` and `attempt_ended` answer with a `Progress` (`step_kinds/progress.py`): `Done`, `Failed`, `AtGate`, `Asking`, `AtJoin`, `CarryOutAtLook`, `LaunchAttempt`, `Running` or `Skipped`.
  The core applies it with `settle`; a kind never sets the state of its Step or its Run itself.
- `look` carries the Step out when the Run is looked at, with no transaction open, and ends with `settle` itself.
- `verified`, `verify_failure`, `verify_round_launched` and `keep_for_accept` say what a Step's [Verify commands](workflows/spec.md#verify-commands) come to, where it isn't an Agent step's: how far the Step comes when they pass, the reason it fails for when they don't, and what it notes as a round begins or keeps for an Accept. `KindBase` has an Agent step's. The Merge kind overrides them for the commit of a Resolution (ADR-0068).
- The rounds of resolving a Conflict with the default branch are not the Merge step's alone: they are in `branch_merging` (`begin_round`, `carry_round`, `resolution_taken`, `resolution_verified`, `leave_rounds` and so on, through its front), which neither pushes nor merges. `merge_step` decides when a round begins and whether its result may be merged.
- `retry` is the generic reset of the Step and its Run followed by `resume`; a kind overrides it only when its Retry differs (the Merge kind settles `Done` at once when the Task's merge is recorded).
- Facts the rest of the code asks (`changes_files`, `runs_attempts`, `merges_task`, `works_with_agent`, `has_tools`, `warns_near_limit`, `waits_at_gate`, `carried_out_at_look`) are attributes of the kind; the registry derives the lists (`attempt_types()` and the like) from them.

A kind reaches `Runs` only through `RunContext` and `AgentSteps` (`run_context.py`, [ADR-0054](adr/0054-step-code-reaches-runs-through-a-runcontext-protocol.md)), and imports nothing from `runs`.
`backend/tests/test_step_kind_boundary.py` fails if `runs.py`, `occupancy.py` or the Runs router compares a Step's type to a kind's name.

A Step that answers `Failed` fails its Run too, except an Agent step with `pull_request:` ([ADR-0067](adr/0067-a-step-may-write-the-pull-requests-description.md)): the core leaves its Run running, and the next look begins the next Step.
So a failed Step is not always where its Run ended: `retry_plan.ended_step` says which one is.

## Adding a Step kind

1. One module with the kind, a subclass of `KindBase` (or of `LookedAtKind`, `AttemptKind` or `RoundsKind`) and an instance of it.
2. One line in `kinds()` in `step_kinds/registry.py`.
   The [type check](testing.md#type-check) then compares the kind with `StepKind`.
   A `LookedAtKind` without `look`, or a `RoundsKind` without `look` or `attempt_ended`, can't be built: its module raises `TypeError` as it is imported.
   The type check reports it too where the module is one it covers, as those in `step_kinds/` are.
   `KindBase` raises `NotImplementedError` for `look`, `resume`, `accept` and `attempt_ended`, so neither says the rest, and the kind's tests must: a missing `resume` or `accept`, a missing `look` or `attempt_ended` in a kind built on `KindBase` directly, or a missing `attempt_ended` in a `LookedAtKind` that has Attempts.
3. The `const` of its `type:` and its definition in `workflows/schema.json`.
   A test checks the registry against every kind in the schema.
4. The checks of a Workflow file in `workflows/files.py`, where the kind has rules across Steps; these are not behind the seam.
5. The tuples written out in `workflows/models.py` (`ATTEMPT_STEP_TYPES`, `AGENT_STEP_TYPES`), if the kind runs Attempts or works with an Agent with tools.
   `models.py` cannot import the registry; a test checks the tuples against the kinds' facts.
6. Tests: the kind through `StepContext` ([Testing](testing.md#testing-a-step-directly)), and a Run through it over HTTP.
7. A sentence for the kind in `workflows/step_sentences.py`, which the check of unsaved text returns for each Step (`sentences`, by Step id; a test covers every kind in the schema).
   It is made from the Step's own fields, and is the kind's general sentence where they are missing.
8. If the kind's fields name another Step, `workflows/step_reads.py` gives the check its `reads` and `used_by` (tests cover each shipped reference file as exact inverses).
9. [Workflow spec](workflows/spec.md) for what the user writes.

## What each kind says about itself

Every kind's definition in `workflows/schema.json` (served at `/api/workflow-schema`) carries three keys: `description` (what it does), `x-use-when` (the "use it when..." line) and `examples` (one valid Step of the kind).
Each definition also carries `x-group`, the group the editor lists the kind under: Work (Agent, Model), Decide (Condition, Gate), Record (Task, Issue, Notify), Child Tasks (Delegate, Join, Combine) or Ship (Merge).
A kind says its group as `group` in its class (`GROUPS` in `step_kinds/kind.py`); `KindBase` has no default, so a kind without one fails, and a test checks every kind in the schema is served with its group.
The text lives only there; read the schema rather than a copy of it here.
A new kind needs all three: `backend/tests/test_workflow_schema_kinds.py` fails without them, and checks that each example is valid in a minimal file (a kind whose example names earlier Steps gets them from `BEFORE` in that test).

## Patterns

A Pattern is a few Steps that go together, already wired to one another (see the Glossary). `GET /api/workflow-patterns` lists the four cdeck ships, defined in `workflows/patterns.py`: Ask me first, Agent then my review, Split into Child Tasks and Merge when clean.
Each has:

- `id`, `name` and `sentence` (what it is, in one line);
- `steps`: the Steps as they would stand in a file, with the ids the Pattern uses, leaving out the required fields in `empty`;
- `wired`: fields that name another Step of the Pattern, each `{step, field, to, suffix}`. The field holds `to` followed by `suffix`, as `steps` already show. They are the Condition `value` of Ask me first (`ask.answer`), the Join `delegate` and the Combine `join`. Whoever adds a Pattern to a file gives the Steps ids the file doesn't use and rewrites these fields to them;
- `empty`: the required fields left out, each `{step, field}`, a dotted `field` such as `create.from` being a path into the Step. The file is not valid until they are filled in.

`backend/tests/test_workflow_patterns.py` fills each Pattern's empty fields and checks it in a minimal file.
