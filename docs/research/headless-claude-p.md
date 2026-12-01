# How headless `claude -p` behaves as a workflow step

Research for #202 (part of the map in #201). Claude Code **2.1.333**, Linux, signed in with a claude.ai subscription, checked 2026-12-01.

Every claim is marked:

- **[E]** seen in an experiment on 2.1.333 (see [Method](#method)). Model-dependent ones used Haiku and are single observations.
- **[D]** stated by an official source, linked or named. Not reproduced here.
- **[I]** inferred from the sources and experiments. Not observed.
- **[U]** unknown.

Sources are cited as short names, listed under [Sources](#sources).

## 1. What a caller can rely on

**The exit code and `subtype` are each insufficient on their own.**

| Case | Exit | `subtype` | `is_error` | Other | |
| - | - | - | - | - | - |
| Normal end | 0 | `success` | false | `terminal_reason: completed` | [E] |
| Claude asked a question and stopped | 0 | `success` | false | question is in `result` | [E] |
| Tool calls were denied | 0 | `success` | false | listed in `permission_denials` | [E] |
| Unknown `/skill` | 0 | `success` | false | prompt treated as plain text | [E] |
| Background subagent work unfinished at exit | 0 | `success` | false | work abandoned | [E] |
| Not logged in | 1 | **`success`** | true | `terminal_reason: api_error` | [E] |
| Unknown model | 1 | **`success`** | true | `api_error_status: 404` | [E] |
| `--max-turns` reached | 1 | `error_max_turns` | true | `errors[]`, no `result` text | [E] |
| `--max-budget-usd` reached | 1 | `error_max_budget_usd` | true | `errors[]`, no `result` text | [E] |
| Schema never satisfied | 1 | `error_max_structured_output_retries` | true | `errors[]` names the failing path | [E] |
| SIGINT | **0** | `error_during_execution` | true | `terminal_reason: aborted_tools` | [E] |
| SIGTERM | 143 | no result printed | | | [E] [D headless] |
| Invalid schema, `--session-id` in use, `--resume` of unknown id | 1 | no result; message on stderr | | | [E] |

So a step succeeded only if the exit code is 0, a `result` object parsed, `subtype` is `success`, `is_error` is false and, for a structured step, `structured_output` is present. Even then it may have asked a question, had tools denied or abandoned background work. [I]

## 2. Structured output

- `--output-format` is `text` (default), `json` (one result object) or `stream-json` (one JSON object per line; the examples add `--verbose`). [D headless]
- `--json-schema <inline JSON>`: the validated object is in `structured_output`, and `result` holds the same as a JSON string. In `text` mode the JSON is printed alone. [E]
- The result object also carries `session_id`, `num_turns`, `stop_reason`, `terminal_reason`, `permission_denials`, `total_cost_usd`, `usage`, `modelUsage`, `duration_ms`, `duration_api_ms`, `api_error_status`, `subagent_stats` and, for a claude.ai login, `credential_expires_at`. [E] Types: [D sdk-ts].
- Claude returns the object through an added `StructuredOutput` tool. A mismatch is sent back to it to retry. `MAX_STRUCTURED_OUTPUT_RETRIES` is the number of attempts (default 5); after that the run fails as above. [D structured, env] With `=1` and an unsatisfiable schema the run failed that way. [E]
- A prompt telling Claude to answer in prose and call no tool still ended with valid `structured_output`. [E]
- `success` does not guarantee `structured_output`: a refusal or API error can end a run without it. [D structured, headless]
- Invalid JSON or an invalid schema fails at startup, exit 1, stderr only. [E] The validator is JSON Schema draft-07, and `format` is accepted but not enforced. [D structured]
- It adds at least one turn (`num_turns` was 2 or 3 for one-line answers). [E]
- When background work wakes Claude for another turn, each turn emits its own result with its own `structured_output`. `stream-json` showed two (`result_index` 0 and 1, the second with `origin.kind: task-notification`). [E] `json` prints only the last. [D headless]

## 3. Skills

### Invocation

- `/skill-name args` at the **start** of the prompt expands the skill, including one with `disable-model-invocation: true`. [E] [D headless, skills]
- A plugin skill answers to `/plugin:skill` and, when nothing else has the name, to bare `/skill`. [E] [D skills] The installed list shows `mattpocock-skills:triage` and `mattpocock-skills:implement`, with no other `triage` or `implement`. [E]
- Only the first skill in a `-p` prompt is expanded; the rest of the line is its arguments. [D skills]
- Written after other text, `/name` runs nothing directly: it permits Claude to call the skill, which Claude may or may not do. [D skills] In one run it did, **with empty arguments**. [E]
- An unknown `/name` is not an error: Claude got the text as a prompt and the run exited 0. [E] A caller can check `skills` in the `system/init` event of `stream-json` beforehand or on the first line. [E]
- Skills are missing under `--safe-mode` (empty `skills` list [E]) and, for user-enabled plugins, under `--setting-sources project` (the plugin did not load [E]). Under `--bare`, `/name` still resolves per `claude --help`, but plugins need `--plugin-dir` and auth needs an API key. [D headless]

### When a skill asks a question

- `AskUserQuestion` was not among the tools of a plain `-p` run. [E] It is offered only when the run has a permission host (`--permission-prompt-tool` or an SDK callback). [D hooks, headless]
- A skill that says "ask the user, then wait" ends the turn with the question as the reply: exit 0, `success`, nothing else marks it. [E]
- With `--json-schema`, the same skill put the question into the schema's `needs_human_input` / `questions` fields. [E] (One run; the schema invited it.)
- `--resume <session_id>` with the answer as the prompt continued the skill: it did the follow-up write. [E] The resumed call needs its own `--json-schema`, permission and settings flags. [D sessions for modes; I for the rest]
- A host that must intercept a real `AskUserQuestion` call can have a `PreToolUse` hook return `defer`: the result carries `stop_reason: tool_deferred` and `deferred_tool_use`, and a later resume supplies the answer. Needs a permission host and a single tool call in that turn. [D hooks] [U: not tried]

### `/triage` headless

From its `SKILL.md` (mattpocock-skills 1.3.1); the behaviour is [I], as it was not run.

- User-invoked only, so the prompt must start with `/triage`, with the request after it (`/triage #42`).
- Its steps are conversational: gather context, **recommend and "wait for direction"**, verify the claim, grill in rounds if needed, then apply. A faithful headless run therefore ends after the recommendation with no label or comment applied, unless the prompt gives the direction in advance or the conversation is resumed.
- Its "quick state override" (told to move an issue to a state) acts without grilling, but asks whether to write an agent brief before `ready-for-agent`, and says to confirm what it is about to do.
- Writes it may make: `gh issue edit` / `comment` / `close` (comments carry an AI disclaimer), `.out-of-scope/` files, and through grilling `GLOSSARY.md` and ADRs. `gh` is not in the read-only command set, so even reading an issue needs an allow rule or an approving mode. [D permissions]
- "Verify the claim" runs reproduction steps and tests, so it needs shell permission too.
- Its role is `needs-info`, mapped in `docs/agents/triage-labels.md`. #201 sketches `needs-human-info`, which neither the skill nor that file knows.

### `/implement` headless

Also read, not run. [I]

- User-invoked only. It fetches a ticket reference, and asks if the reference is ambiguous.
- Calls the `tdd` skill "at pre-agreed seams". `tdd` says to write down the seams and **confirm them with the user** before any test. With nobody there, Claude may stop and ask, or proceed. An agent brief that names the seams may avoid this. [U]
- Runs type checks and tests, then calls the `code-review` skill, then commits to the current branch. It does not push or open a PR. Commits and test commands need shell permission.
- `code-review` asks for a fixed point if none is given, and starts two sub-agents "in the foreground".
- The session lists both a built-in `code-review` and `mattpocock-skills:code-review`. [E] Which one a model call to `code-review` reaches is [U].
- The run loads the repo's `CLAUDE.md` and `.claude/agents/`, so cdeck's own delegation instructions apply to it. [D headless]

## 4. Permissions

- Modes: `manual` (alias `default`), `acceptEdits`, `plan`, `auto`, `dontAsk`, `bypassPermissions`. [E help] With none set, `-p` starts in manual mode (since 2.1.302). [D permission-modes] The init event said `default`. [E]
- Nobody can answer a prompt, so **a call that would prompt is denied and the run goes on**. [E] Claude is told, and says so in its reply; the call appears in `permission_denials`. [E] Exit stays 0. [E]
- An allow rule (`--allowedTools`, `permissions.allow`), a `PermissionRequest` or `PreToolUse` hook, or a permission host can approve. [D headless, hooks]
- `--permission-prompts none` also denies instead of consulting a host, removes tools that need a person and cancels unanswered MCP elicitations. [D headless] Without a host, denial happens anyway. [I]

| Seen in manual mode | `acceptEdits` | `dontAsk` + `--allowedTools` |
| - | - | - |
| Write and `python3` both denied [E] | Write inside the working directory allowed, `python3` denied, Write outside it denied [E] | the listed calls ran [E] |

- Every mode runs reads in the working directory and a fixed read-only command set (`ls`, `cat`, `grep`, `find`, read-only `git`, ...). [D permissions]
- `acceptEdits` also approves `mkdir`, `touch`, `rm`, `rmdir`, `mv`, `cp`, `sed` inside the working directories. [D permission-modes]
- Protected paths (`.git`, `.claude` except its `worktrees/`, `.vscode`, `.husky`, shell rc files, `.mcp.json`, files passed to `--settings`, and more) are not approved by `acceptEdits` and are denied in `dontAsk`. [D permission-modes] A `.vscode/` write was denied under `acceptEdits` even with `--allowedTools Write`. [E]
- `auto`: a classifier decides. It needs a recent model (Haiku 5.5, Sonnet 4.6, Opus 4.6 or later on the Anthropic API). It ignores a bare `Bash` allow rule. After 3 blocks in a row or 20 in a session, a `-p` run does not stop; the blocked action just does not run. [D permission-modes, headless] The flag was accepted headless. [E] Classifier behaviour was not tested. [U]
- `bypassPermissions` / `--dangerously-skip-permissions` is documented for isolated containers or VMs only, and refuses to run as root. Ask rules, deny rules and critical-path `rm` still apply. [D permission-modes] Not tried.
- `-p` never shows the workspace trust dialog. A project's hooks, `env`, `.mcp.json` servers and skill `allowed-tools` are used even in an untrusted folder, but its `permissions.allow` rules are not (a warning on stderr). [D permissions] A skill's `allowed-tools` grants tools without prompting for that turn. [D skills]

## 5. Hooks, subagents and background work

### Hooks passed with `--settings`

- They run in `-p`. Seen: `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PostToolBatch`, `SubagentStart`, `SubagentStop`, `Stop` (with `background_tasks`), `SessionEnd` (reason `other`). [E]
- `PermissionRequest` fires even though nobody can answer. [E]
- On interruption there is no `Stop`; `SessionEnd` fires. [E]
- A background task finishing produces a second `UserPromptSubmit` and `Stop`. [E]
- A `statusLine` command in the same settings **did not run**. [E]
- `--bare` disables even hooks passed this way. [D headless] `claude --help` says `--safe-mode` disables hooks apart from managed ones; whether that covers `--settings` hooks was not tried. [U]
- Async hooks still running at exit are killed. [D hooks]
- `Notification` and `StopFailure` were not triggered. [U]

### Subagents and background work

- `-p` loads user, project and plugin subagents unless `--bare`/`--safe-mode`. [D headless] A project subagent's frontmatter hooks and inline MCP servers need real folder trust. [D permissions, sub-agents]
- A subagent runs in the background by default; in `-p` Claude may wait for it on its own judgment. [D sub-agents]
- The process **stays open** for background work. Claude then takes another turn per outcome. A background shell command and a background subagent were both awaited, with two results emitted. [E]
- Limits: idle waiting on subagents, workflows and monitors is capped at 10 minutes (`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`, `0` = no cap). A background shell command from the main conversation holds the run open until it ends or hits its time limit (10 minutes by default in a text-prompt `-p` run, up to 2 hours). Commands started by a background subagent are stopped when the run exits. `--max-budget-usd` stops background work. [D headless, tools]
- A run whose subagent left a command running ended exit 0, `success`, with `subagent_stats.completed: 0` and a reply saying the work was unfinished (ceiling set to 5 s). [E]
- MCP tasks and auto-backgrounded MCP calls are not awaited. [D headless]
- `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` removed `run_in_background`; the command ran in the foreground. [E] [D env]
- No flag in `claude --help` limits total run time. [E] A caller that wants a wall-clock limit has to enforce it. [I]

## 6. Conversations

- `session_id` is in every result. `--session-id <uuid>` chooses it in advance; using it again fails with `Session ID ... is already in use`. [E]
- `-p --resume <id>` continues under the same id. [E] It also worked from another directory; the transcript stayed under the original one. [E] [D headless] Tools then act in the new directory. [I]
- `--fork-session` gives a new id and keeps the history. [E]
- `--no-session-persistence` makes the id unresumable. [E]
- **Interactive** `claude --resume <id>` can open a `-p` conversation, though the session picker and `claude --continue` leave such sessions out. [D sessions] Not tried here. [U] cdeck's launcher already resumes by id.
- An interactive resume restores the saved permission mode with exceptions; a `-p` resume starts in whatever a new `-p` run would. [D sessions]
- Two processes resuming one id at once write one transcript and can lose messages. [D sessions] A run is not locked against this. [I]
- After SIGINT or SIGTERM the conversation resumed. [E] What Claude then believed about the interrupted command varied ("rejected" after SIGINT, "exit 137" after SIGTERM). [E] The unfinished turn is left as is unless `CLAUDE_CODE_RESUME_INTERRUPTED_TURN=1`. [D headless]
- Transcripts are swept after `cleanupPeriodDays`, 30 by default. [D hooks]

## 7. Cost, tokens and Plan limits

### Reported

- `total_cost_usd` and `modelUsage` (per model: tokens, cache, cost) include subagents; `usage` covers only the main loop. [D sdk-cost]
- Cost is a client-side list-price estimate, not billing. [D sdk-cost] On a subscription it is not what is charged. [D costs]
- On `--resume` the totals **include the conversation's earlier calls** [E] [D headless], so per-step cost is the difference. A forked session's total included them too. [E]
- `--max-budget-usd` is checked after each response, so spend can overshoot: a $0.0001 cap spent about $0.0011. [E] [D agent-loop] The SDK counts only the current call against the cap, not restored totals. [D sdk-cost] Not checked for the CLI flag. [U]
- A trivial run in default mode with this machine's plugins wrote about 21k tokens of cache (~$0.005 on Haiku); with `--safe-mode --tools ""` about $0.001. [E] (Cache state affects this.)
- `stream-json` emitted a `rate_limit_event` in a subscription run, with `status`, `resetsAt`, `rateLimitType`, overage fields and `unifiedWindows.five_hour` / `.seven_day`, each with `utilization` (0 to 1) and `resetsAt`. [E] The SDK type documents `status`, `resetsAt` and `utilization` but not `unifiedWindows`, so that shape may change. [D sdk-ts] `json` output has none of this. [E]
- As the status line does not run headless, cdeck's current source of Context use and Plan limits gets nothing from these runs. [I]

### What headless runs count against

- Signed in with a plan, `claude -p` and the Agent SDK **draw from the plan's usage limits**, the same as interactive use. [D help-sdk] A change announced for June 2026 (a separate Agent SDK credit) is paused. [D help-sdk]
- Max, Ultra and Team plans include monthly API credits that cover `claude -p` only when run with an API key from a linked Console organization. [D help-credits]
- In `-p`, `ANTHROPIC_API_KEY` is used whenever set, ahead of the subscription login; so an inherited variable changes who is billed. [D authentication]
- `--bare` cannot use the subscription login. [E] [D headless] The docs say it will become the `-p` default in a future release. [D headless]
- Advertised plan limits "assume ordinary, individual usage of Claude Code and the Agent SDK". [D legal]

### At a limit

- Session and weekly limits block requests until reset. [D errors]
- By default requests are retried up to 10 times for transient failures. `CLAUDE_CODE_RETRY_WATCHDOG=1` is meant for unattended runs: it keeps retrying 429/529 and can wait for a plan limit to reset, bounded by `CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS` (no cap by default). [D errors]
- `stream-json` shows `system/api_retry` events while retrying. [D headless]
- The exact result of a headless run that hits a plan limit was not produced. [U]

## 8. Failures, timeouts and interruption

- Exit codes and results: see the table in section 1.
- SIGTERM: exit 143, no result, the running Bash process tree is killed, `SessionEnd` hooks run. [D headless] [E]
- SIGINT: ends the turn and prints a result with cost so far, but **exits 0**; the tool's child process was gone afterwards. [E] The docs advise SIGINT before stopping a run to end the turn properly. [D headless]
- cdeck's `run_claude` ends a call with SIGTERM, then SIGKILL to the process group, so a step ended that way reports no cost. [I, from `program.py`]
- A crashed process emits `error_during_execution` with possibly zeroed totals. [D sdk-cost]
- A claude.ai login expires (`credential_expires_at`; text mode warns on stderr from 10 days before). An expired one fails unattended runs. [D authentication, changelog]
- Piped stdin is capped at 10 MB. [D headless]

## 9. Flags for two kinds of step

Facts and trade-offs only. Nothing here is a decision.

### A step that must return structured JSON

| Flag | Gives | Costs |
| - | - | - |
| `-p --output-format json --json-schema` | one object, validated `structured_output` | no progress or Plan limit data while running |
| `--output-format stream-json --verbose` | progress, init check of skills and mode, `rate_limit_event`, `permission_denials` as they happen | caller parses lines and must take the **last** `result` |
| `--session-id <uuid>` | resumable, id known even if the run dies | id must be fresh |
| `--max-turns`, `--max-budget-usd` | bounded run | failure leaves no partial structured output; budget overshoots; `--max-turns` is documented but absent from `--help` |
| `--permission-mode dontAsk --allowedTools ...` | exact, predictable allowlist (e.g. `Bash(gh issue view *)`) | a missing rule silently degrades the answer; check `permission_denials` |
| `--safe-mode --tools ""` | cheap, isolated, as cdeck's condenser does | **no skills**, no `CLAUDE.md`, no hooks, no codebase access |
| `--bare` | no host customisation | API key only |
| `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` | one turn, one result, nothing abandoned | long commands stop at their timeout |

A step that runs `/triage` needs skills loaded (so neither `--safe-mode` nor `--setting-sources project` as things are installed here), and a schema with a "needs a person" field is how a question was surfaced as data.

### A step that edits code unattended

| Option | Gives | Costs |
| - | - | - |
| `acceptEdits` + `--allowedTools` for tests, `git`, `gh` | file edits flow; shell limited to the list | list is per repo; a missed command is denied and the run may still report success |
| `dontAsk` + allowlist | tightest; edits need a rule too | same, more rules |
| `auto` | little to configure | classifier judgement, supported models only, extra calls, silent non-execution after repeated blocks |
| `bypassPermissions` | nothing denied bar the few safeguards | no protection; documented for containers or VMs only |
| Bash sandbox (settings) | OS-level limit on what commands reach | extra setup; not examined here [U] |
| `--output-format stream-json --verbose` | live log for a run inspector | volume, parsing |
| External wall-clock limit, SIGINT then SIGTERM | ends hung runs and still gets cost | caller code; SIGINT exits 0 |
| `CLAUDE_CODE_RETRY_WATCHDOG=1` | survives a plan limit | may wait hours unless capped |

Protected paths (including most of `.claude/`) stay closed in `acceptEdits` and `dontAsk`. Working in a git worktree under `.claude/worktrees/` is excepted. [D permission-modes] Success cannot be read from the result alone: check the repo (commits, tests). [I]

## 10. cdeck notes

- ADR-0005: cdeck's session hook records only inside a cdeck Session pane (`TMUX`, `TMUX_PANE` and the Task session name). A headless run outside one records no Session state, though a hook given an exchange destination would still save the exchange (ADR-0006). [I, from `session_hook.py`, `reporting.py`]
- ADR-0006: the condenser already runs `claude -p --safe-mode --no-session-persistence --tools ""`. It reads plain text and treats a non-zero exit as failure, which matches section 1.
- ADR-0009: `Launcher` covers only Sessions in tmux. Calls without a live Session (`Condenser`, `SkillLister`) are separate interfaces.
- The skill lister speaks the undocumented `stream-json` control protocol (`initialize`). The documented `system/init` event also lists skills, but only in a run with a prompt.
- #93 / #201: nothing found stops a headless run being resumed later as an interactive Session by id (documented, not tried).

## Open unknowns

1. How `/triage` and `/implement` actually behave headless (inferred from their text only): whether `/implement` stops at the TDD seam question, and which `code-review` it reaches.
2. The result of hitting a plan limit mid-run, with and without the retry watchdog.
3. Interactive resume of a headless conversation, in practice.
4. `defer` and `--permission-prompt-tool` round trips.
5. `auto` mode's decisions on an editing run; the Bash sandbox.
6. Whether `--max-budget-usd` on a resumed CLI run counts earlier spend.
7. SIGINT between tool calls or during a model response (only tested during a Bash command).

## Method

- Throwaway directory outside the repository; child processes started with a cleaned environment (no variables from a parent Claude Code session); stdin closed; Haiku; `--max-budget-usd` on model calls that could reach it. Total spend was well under $1.
- User settings on this machine only enable one plugin; runs used `--setting-sources project` where user plugins would have interfered.
- Probe skills: a project skill that asks a question, and a one-skill plugin loaded with `--plugin-dir`. Hooks: a `--settings` file logging event names.
- `/triage` and `/implement` were not run. `--dangerously-skip-permissions` was not used.
- `CHANGELOG` and docs pages were read as published on 2026-12-01 and may describe later behaviour for anything not marked [E].

## Sources

- **help**: `claude --help` on 2.1.333
- **headless**: <https://code.claude.com/docs/en/headless>
- **structured**: <https://code.claude.com/docs/en/agent-sdk/structured-outputs>
- **agent-loop**: <https://code.claude.com/docs/en/agent-sdk/agent-loop>
- **sdk-ts**: <https://code.claude.com/docs/en/agent-sdk/typescript>
- **sdk-cost**: <https://code.claude.com/docs/en/agent-sdk/cost-tracking>
- **skills**: <https://code.claude.com/docs/en/skills>
- **permissions**: <https://code.claude.com/docs/en/permissions>
- **permission-modes**: <https://code.claude.com/docs/en/permission-modes>
- **hooks**: <https://code.claude.com/docs/en/hooks>
- **sub-agents**: <https://code.claude.com/docs/en/sub-agents>
- **tools**: <https://code.claude.com/docs/en/tools-reference>
- **sessions**: <https://code.claude.com/docs/en/sessions>
- **env**: <https://code.claude.com/docs/en/env-vars>
- **errors**: <https://code.claude.com/docs/en/errors>
- **costs**: <https://code.claude.com/docs/en/costs>
- **authentication**: <https://code.claude.com/docs/en/authentication>
- **legal**: <https://code.claude.com/docs/en/legal-and-compliance>
- **changelog**: <https://code.claude.com/docs/en/changelog>
- **help-sdk**: <https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan>
- **help-credits**: <https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans>
