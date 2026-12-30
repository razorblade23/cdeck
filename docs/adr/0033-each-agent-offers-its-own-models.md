# Each Agent offers its own models

Status: accepted. Amends ADR-0030. Amended by [ADR-0078](0078-a-step-can-keep-its-own-model-whatever-is-chosen-at-dispatch.md): a step can be marked to keep its own model.

When ADR-0030 added Codex, only Claude Code offered models, and the Default model was one global setting that in practice held a Claude alias. So a Codex Agent step ran with its own `model:` and nothing else, and Start and Dispatch offered no Codex model. Now each Agent offers its own models and has its own Default model, and one Agent's model never applies to another.

- **Codex's list is asked of Codex**, with `model/list` on `codex app-server`, the channel cdeck already uses for `skills/list`. Only visible models are listed. The list depends on the plan and the Codex version, so it is cached for a few minutes, never kept. A Codex that is missing, logged out or failing gives an empty list, and its pickers offer only Default. Claude Code keeps its fixed aliases.
- **Each Agent has a Default model**, chosen on Settings. The old single setting became Claude Code's. With an Agent's Default model unset, the Agent's own model is used.
- **Codex steps take models as Claude Code steps do**: the model chosen at Dispatch, then the step's own `model:`, then Codex's Default model, then Codex's own.
- **A Dispatch choice belongs to one Agent.** The picker offers the Agents the Workflow's Agent steps use, and the model chosen applies only to that Agent's steps. Runs dispatched before this held Claude models.
- **At Start the picker follows the chosen Agent**, and changing the Agent resets the model to Default.

A model is checked against its Agent's list only when you choose it, at Start, at Dispatch or on Settings, and refused as `unknown_model` if it isn't there. Codex offers no way to check an id short of sending a prompt, so a stored model passes through as it is: a carried-over Dispatch model or a Codex step's `model:` that Codex no longer offers fails its Attempt with Codex's own error. A Workflow file's Codex `model:` is not checked when the file is, because that would make the same file valid one day and invalid the next. The exception is a Default model that is no longer listed: Settings marks it as no longer offered, and a launch treats it as unset.

## Considered Options

- **A fixed list of Codex models in cdeck**, like Claude's aliases: no call to Codex, but Codex's slugs change with each release and with the plan, so the list would soon offer models you can't use.
- **One Default model for all Agents**: one setting, but no value means anything to both Agents.
- **One Dispatch model for each Agent the Workflow uses**: complete for mixed Workflows, but two pickers for a case no Workflow has yet.

## Consequences

- An Agent's list can be empty for a while. Its pickers then offer only Default, and nothing stored is lost.
- A bad Codex id costs a launch and a failed Attempt, not a prompt's worth of tokens.
- Reasoning effort is not chosen in cdeck for either Agent yet. Condensing a Handoff note keeps its own model setting for each Agent.
- A `-m`, `--model` or `-c model=…` in `CDECK_CODEX_ARGS` gives way to a launch's model, as `--model` in Claude Code's arguments does.

## Addendum: the Thinking level of a step (T-1156)

An Agent step may name `thinking:`, its Thinking level: `low`, `medium`, `high`, `xhigh` or `max`, for both Agents. Left out, the Agent's own default applies, as before. Claude Code gets it as `--effort`, Codex as `model_reasoning_effort`.

The file is checked against those five words only, never against what a model takes, for the reason a Codex `model:` is not checked: what a model takes changes with each release. Where a model lacks a level, Claude Code runs the next lower one by itself. Codex refuses, and the Attempt fails with Codex's own words. cdeck adds no handling of its own. Codex's further levels (`ultra`, `persistent`) can't be named, as Claude Code has no counterpart.

The level belongs to the step, not to the model: a model chosen at Dispatch keeps it, and a Verify round uses its step's. Model steps and the `resolve`, `fix_checks` and `verify` blocks don't take it. The Attempt records it, and the Run page shows it beside the model.

This replaces the first sentence of the Consequences point on reasoning effort above, for Agent steps. Start and Dispatch still offer no choice of it, and condensing a Handoff note keeps its own model setting.
