# Activity lines are a direct local call, never on Claude

Status: accepted. Amends ADR-0028 in one respect. Its timing is amended below (T-646).

An Activity line sums up, in one line, what a running Agent step is doing now, such as "running tests on the marker helper". It shows on the running Step's row in the Run timeline and on the Desk's In progress item. ADR-0028 named it as a later job for a local Backend, and said such jobs run as Model steps. An Activity line doesn't. cdeck makes one Ollama `/api/chat` call of its own, with a prompt fixed in code and an output schema of `{line}`, outside any Workflow. It has no Attempt and no fallback, and it never runs on Claude. A Step is one unit of a Workflow that a Run carries out, but an Activity line is about another Step, comes many times during it, and nothing acts on it. Spending the Plan on it would defeat the reason for running it locally.

It is off until Settings names a Backend for it. It runs at most once a minute for each running Agent step, and only after new activity. It shares the global local cap with Model steps but yields to them: it starts only when a slot is free and no local Model step is Queued, it never queues, and a round that can't start is skipped. If it fails, the previous line stays and only the server log hears of it. cdeck trims the oldest log events to fit the Backend's context, so it never fails as `prompt_too_long`. Only the latest line is kept, on the Attempt, and it is shown only while that Attempt runs.

## Considered Options

- **A Model step that Workflows include**: keeps ADR-0028's rule, but every Workflow would need one. It would also bring Attempts, Retries, a row on the timeline and a Claude fallback, none of which fit a line nobody acts on.
- **A Model step that cdeck adds behind the scenes**: hides that cost, but makes Steps that no Workflow file names.
- **Falling back to Claude** when the local call fails: a line would show more often, but it would spend the Plan on something purely advisory.
- **A cap of its own**: summaries would never wait, but two models would compete for one CPU. ADR-0028's cap exists because the CPU is the bottleneck.
- **Only while someone is watching**: saves CPU during unattended Runs, but cdeck would have to track who is viewing. The throttle and the yield rule keep the cost down for now.

## Consequences

- ADR-0028's "small read-only jobs run as a Model step" now has one exception. Overlap hints already became part of Model step prompts (ADR-0032), so Activity lines are the only exception.
- Agent step activity (Agent text and tool summaries) goes to the Backend named in Settings. Like ADR-0032's context, it goes only to a Backend you configured.
- An Activity line can be up to about a minute old while the Agent is busy, and older when it goes quiet. Nothing relies on it being current.

## Amendment, 2026-12-17 (T-646)

A round that ran into the one-minute time limit was followed by the next at once, because the minute counted from when a round began, so a slow Backend was kept busy for most of a step. Now:

- The minute counts from when the previous round **ended**.
- Each round in a row that stores no line (no answer, the time limit, a status other than 200, an answer that is not `{line}`) doubles the wait: 1, 2, 4 and 8 minutes, then 10 minutes at most. One stored line sets it back to a minute. A round skipped for want of room or of new activity, and a line not kept because the Attempt ended or the setting changed, leave it as it is. Like the rest of a round's state, this is in memory only.
- The answer is limited to 100 tokens (`num_predict`) with thinking off (`think: false`), which is room enough for `{line}`. An answer cut off by the limit is a failed round. Model steps send neither.

So a line can also be older while the Backend keeps failing, up to about ten minutes more.
