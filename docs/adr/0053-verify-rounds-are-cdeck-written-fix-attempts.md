# Verify rounds are cdeck-written fix Attempts on the Agent step, not re-runs of the step

Status: accepted.

Re-running an Agent step's prompt and skill (say a full `/implement`) to fix a lint error is costly and can redo the work.

So where a Verify command fails (ADR-0052), cdeck starts a new Attempt of the step in a new conversation, with a prompt cdeck writes (the Task's text, the last summary, the failing commands with the end of their output, the uncommitted files, the rules) and no skill. Its output is `fixed` or `cannot_fix` plus a summary. The step's output stays that of the Attempt that did the work.

This mirrors `fix_checks:` (ADR-0048), keeps rounds cheap and keeps the step's output contract stable.
