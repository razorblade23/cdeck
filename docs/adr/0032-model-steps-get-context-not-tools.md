# Model steps get context filled into the prompt, not tools

Status: accepted.

A Model step on a local Backend is one Ollama call with no tools (ADR-0028), so it sees only its prompt. Triage could do better with a little knowledge of the Project: which Issues are open, what changed lately. The experiment in [`docs/research/local-triage.md`](../research/local-triage.md) found that tools made `gemma4:e4b` 7 times slower and no more accurate, and `gpt-oss:20b` timed out. So cdeck gives a local model context, not tools.

Four plain references fill in local data when a Step's text is rendered: `{{ open_issues }}` (the Project's other open Issues as Sync last saw them), `{{ files }}` (`git ls-files`), `{{ commits }}` (the last 20 subjects) and `{{ glossary }}` (`GLOSSARY.md`). Each is capped, comes only from the database and the working directory, and is worked out only if the text names it. What can't be read is said in the text, never a failed Step. The details are in [the spec](../workflows/spec.md#context-for-model-steps).

## Considered Options

- **Ollama tool calling with read-only tools and a turn cap**: the model chooses what to look at. But it is the loop ADR-0028 left out, and the measured cost was speed and timeouts with no gain in accuracy.
- **Doing nothing**: the prompt stays short, but a local Triage can never notice a duplicate or an Issue that is already built.

## Consequences

- Prompts grow, so each reference has a cap. A prompt still too big for the Backend's context fails as `prompt_too_long` and falls back to Claude (ADR-0028). A Workflow should name only the references it needs: the reference `triage-local.yaml` uses `open_issues` and `commits`.
- The data is the Project's own: Issue titles and labels, file names, commit subjects and the glossary. It goes only to a Backend the user configured, or to Claude on a fallback or a Model step on Claude.
- A model's overlap hints are advisory. Nothing acts on them without you. They show in the Track reason (`Overlaps open #12, #34.`, via `track.overlaps`) when the Issue is routed, and in the Notify message of the other outcomes.
