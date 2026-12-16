# Agent steps run through a supervisor and an adapter

An Agent step is one more interface of ADR-0009, apart from launching, condensing and listing skills. A generic supervisor program does what every Agent needs: it detaches (ADR-0015), runs the command, writes its files, enforces the time limit and ends the step in stages. The Agent's adapter supplies only what is specific to it, as three pieces that import only the standard library, so the supervisor can load them by path as a Session's hook does: a builder from the request to the command, a parser from stream lines to events and usage, and a judge from the saved record to the step's technical outcome. cdeck can run the parser and judge too, on the record of an older attempt.

**The request** holds intent, not flags: the prompt, which opens with the skill's invocation, the directory, whether the step may change files, the grants of the Workflow file, the output schema, and the time, spend and turn limits. The adapter turns it into Claude Code's profile from ADR-0013 and its prototype (a private temporary directory, an explicit tool list, the sandbox, a read-only setup, `disableBundledSkills`). Only a new conversation can be asked for, under an id the adapter makes before launch, so it is known if the step dies. Retry starts a new conversation, a Gate is answered in cdeck, and only you Resume one, in a Session.

**The record** is the contract between the supervisor and cdeck, as the tmux options are for Sessions. Each attempt has a directory in cdeck's data directory holding `request.json`, `raw.jsonl` (the Agent's own stream), `status.json` (process id, start, exit code, format version), `events.jsonl`, `outcome.json` and, if one was asked for, `cancel`. cdeck writes only the request and the cancel file. `events.jsonl` is cdeck's own small vocabulary (text, tool use with a one-line summary, tool result status, permission denial, usage or limit reading, note), which the live view and inspector read, so the front end never parses the Agent's format; it can be rebuilt from the raw stream. Formats only grow, and a reader ignores fields it doesn't know. A step with no `outcome.json` and no live supervisor is Failed as interrupted.

**The outcome** is judged by the supervisor when the process ends, so an attempt that ended while cdeck was down already has one. The adapter reports facts (conversation id, last structured output, final text, turns, duration, estimated cost and tokens, permission denials, Plan limit readings) and a technical outcome: succeeded, stopped by Plan limit with its reset time, or failed for one of a closed set of reasons: error result, no structured output, unknown skill, abandoned background work, sandbox unavailable, time limit, spend limit, turn limit, interrupted. An unknown skill is read from the `init` event and ends the step at once, since Claude Code would otherwise treat `/name` as prompt text and spend on it. cdeck adds only what it alone sees: the `fails_on` answers of the Workflow file and the checks of ADR-0013. A denial alone fails nothing. Cost per attempt as a difference from the earlier total (ADR-0017) is worked out in cdeck.

**Limits.** The supervisor enforces time itself. Spend and turns are passed as Claude Code's `--max-budget-usd` and `--max-turns`, since cost is in the stream only in its final result, and a price table in cdeck would drift. A spend limit can overshoot, and the attempt shows its cost beside the limit. A step ended before any result has an unknown cost, never zero.

**Cancelling** is a `cancel` file the supervisor sees, so it works after a restart without cdeck being the parent. The supervisor sends the adapter's gentle signal (SIGINT for Claude Code, which still reports cost) to the process group, waits, then SIGTERM, then SIGKILL, and removes the lock and empty files left behind. It ends a step over its time limit the same way.

**Hooks (ADR-0011).** A step never gets cdeck's hooks or status line, which only a Session's launch builds. The profile also sets `disableAllHooks` and `--setting-sources ""`, and removes `TMUX` and `TMUX_PANE` from the environment, so no hook could find a Session to report to. So an Agent step records no Session state, no exchange and no Handoff note material, by omission and not by a check inside the hook. Events come from the stream, never from hooks. A test holds that a step's command, settings and environment carry no reporting hook.

**Plan limits.** The adapter can say what it last knew of them, with its age: from a live Session's usage record, else from the last step's final reading. A reading too old counts as unknown, which never holds a step (ADR-0017). Nothing is run to find out, as that would spend your Plan.

## Considered Options

- **A supervisor for each Agent**: no shared code to get wrong, but the detaching, limits, cancelling and files would be built again for every Agent, which ADR-0009 avoids.
- **Flags in the request**: simpler to build, but every Workflow and caller would speak Claude Code.
- **Hooks as the event source**: no stream to parse, but they don't see the whole conversation, and they are what ADR-0011 keeps out of a step.
- **A live spend estimate from tokens**: stops a step at its limit, but needs prices cdeck would have to keep up to date, for a figure ADR-0017 calls an estimate already.
- **Headless resume in the request**: could answer a step's question within a Run, but nothing needs it, and a resumed call repeats all its permissions (#213).

## Consequences

- The parser and judge must stay readable for records written by earlier versions, as a supervisor of an earlier version may run after an upgrade (ADR-0015).
- The request, record and outcome change when a second Agent arrives, as ADR-0009 says of all its interfaces.
- The sandbox, profile and `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` are the adapter's, so an Agent without them would have to say what it does instead.
- No spend is stopped at its limit, only ended after it; the Plan limits remain the real cap.
- A step killed early shows no cost, so a Run's total can be short of what was spent.

## Addendum: a personal skill (2026-12-15)

`--setting-sources ""` drops the skills in `~/.claude/skills`, so a step naming one failed as `unknown_skill`. The adapter now gives back only the one the step names: when `skill:` is a bare name and `~/.claude/skills/<name>/SKILL.md` is a file, it copies that skill's folder into a temporary plugin `cdeck-step` in the step's private directory and passes it with `--plugin-dir`. The prompt's opening `/name` becomes `/cdeck-step:name`, so the personal skill wins over a plugin's of the same name. The plugin is removed with the rest of the directory. A name that isn't one plain path component, a `plugin:skill` name and a skill with no such folder change nothing, so an unknown skill still fails as `unknown_skill`.

`--setting-sources user` was not used: it would also bring the user's other settings, such as permission rules, into a step, which the profile keeps out.

## Addendum: the supervisor owns the step's directory (2026-12-16)

The adapter used to make the step's private temporary directory in `build` and hand it back as `cleanup_directories` for the supervisor to remove at the end. A supervisor that was killed, or a `build` that failed after making it, left the directory in `/tmp` for good, until `/tmp` ran out of inodes. Now the supervisor makes it before it calls `build`, writes it to `status.json` as `temporary_directory` at once, passes it to `build(request, attempt_directory, temporary)` and removes it on every way out, before it writes `outcome.json`. The adapter only uses it, so there is no `cleanup_directories`.

Because the path is in the record, cdeck can remove what a killed supervisor left, when no supervisor is left to: when it finds the Attempt interrupted or its cancelled step stopped, before it deletes the record of a Task's Runs, and at startup for every record on disk. It removes only the path an Attempt record of its own names, if the name starts with `cdeck-step-` and the supervisor is gone, and never searches `/tmp`, as another cdeck with a data directory of its own may share it.
