# Small read-only jobs may run on a local Backend, as a Model step

Status: accepted.

To save Plan use on small, frequent, low-stakes jobs, a Step may run on a model in Ollama on the dev server instead of on Claude. That is triage first; one-line activity summaries and overlap hints come later. It is never used for specs, breakdown, implementation or review. The experiment in [`docs/research/local-triage.md`](../research/local-triage.md) decided the shape. `gemma4:e4b`, called directly with no tools, set the reference Track on 80% of 15 fresh Issues and never sent an Issue to `trivial` when it needed more. The same models through Claude Code were 7 times slower or timed out, and were no more accurate.

## The Model step

A new kind of Step sends one prompt to a model and gets back one structured answer, with no tools and no agent loop. It has `prompt`, a required `output` schema, `backend`, `model`, a time limit, `fails_on`, `ask:` and `track:`. It has no `skill`, `changes_files`, Grants, or spend and turn limits, which belong to an agent with tools. On a local Backend it is one call to Ollama's chat API, with the schema passed as `format`, so its output always matches the schema. On Claude it is Claude Code headless with no tools and the same prompt. An Agent step stays Claude Code, with its sandbox and tools, and never runs on a local Backend.

## Backends

A Backend is named in cdeck's settings with its address, model and context size. A Model step names only the Backend, so a Workflow file, which the web may write (ADR-0022), never carries an address. Leaving `backend` out means Claude. A Workflow that names a Backend not in the settings is invalid. It never runs on Claude without a word.

## Fallback

A local Attempt that fails is followed once by an Attempt on Claude, with the same prompt and a note saying why the local one failed. A failure is the Backend not answering, the time limit, or output that fails the schema. A prompt that is too long counts too: cdeck estimates the prompt at about 3 characters per token against the Backend's context, because Ollama trims an overlong prompt without saying so. The fallback Attempt uses the model chosen at Dispatch, else the Step's `model:`, else `haiku`. The model chosen at Dispatch applies only to Claude Attempts. Retry starts again on the Step's own Backend.

## Limits

Local Attempts don't count towards the Plan threshold (ADR-0017) or the Agent step limit and ceiling (ADR-0012). They have a global cap of their own, 1 by default, because this machine's CPU is the bottleneck. They also have a default time limit of 30 minutes. Each Attempt records its Backend and model. A local Attempt shows its cost as none, not unknown, and records no Plan readings. It has no conversation, so it can't be Steered or Resumed.

## Approval

A Track chosen by a local Backend does not pass the Run's Approval on (an exception to ADR-0026). Nor does one chosen by the Claude fallback Attempt after a local Attempt failed: the Step was meant to run locally, and its fallback only proposes, the same as a local Backend does. The Task gets its Track and the reason, and you Dispatch the Track's Workflow yourself. A small model's misroute therefore never starts implementation unread.

## Considered Options

- **Claude Code against Ollama's Anthropic API**: keeps the skills, sandbox and tools. But Claude Code's ~20k-token prompt takes minutes per turn on this CPU, `gpt-oss:20b` timed out on every Issue, and gemma was no more accurate with tools than without.
- **A local Backend as an option of the Agent step**: no new kind of Step, but "Agent step" would stop meaning an agent with tools.
- **Backend addresses in Workflow files**: simpler, but the web may write those files, and it could send Issue text to any address.
- **Falling back to Claude's full `/triage` skill**: a better second opinion, but one Step would then have two prompts. A Workflow can add a Claude Agent step if it wants one.
- **Letting a local Track pass Approval on**, as Claude's does: fully unattended, but a 4B model would be deciding when implementation starts.

## Consequences

- Triage on a local Backend sees only the Issue text, so it cannot spot duplicates or work that is already built. (ADR-0032 adds local context to the prompt, which helps with duplicates.)
- The cap is global, unlike the Agent step limit, which is per Project (#365): local Attempts in every Project share this machine's CPU. One machine runs one local model at a time, and a second Backend on another machine would want its own cap.
- Ollama's CPU use can slow your Sessions' builds and tests. `docs/setup.md` recommends running it at `Nice=10`.
- The reference `triage.yaml` stays on Claude. `triage-local.yaml` holds the local variant and its prompt, and a Project picks one or the other.
- Approval passing on from a local Track can be reconsidered once its record earns trust. That would amend this ADR.
