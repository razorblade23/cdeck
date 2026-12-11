# Codex CLI prototype findings (issue 377)

Throwaway prototype. Target: `codex-cli 0.174.0` on Linux, ChatGPT "plus" login.
Source references are to tag `rust-v0.174.0` of openai/codex.

Real model prompts used: **3 of 3**, all `gpt-6-luna`, effort low.
1. Q1: TUI, "Reply with just OK".
2. Q6: `codex exec`, "Reply with JSON {"ok": true}".
3. Q7: `codex exec` with a permission profile, asked to run one shell command, then reply OK.

All other TUI and exec runs used a **dead model provider**, so they sent no prompt:

```
-c 'model_providers.dead={name="dead",base_url="http://127.0.0.1:9/v1",wire_api="responses"}' -c model_provider='"dead"'
```

The turn starts, hooks fire, and the request fails to connect. This is a cheap way to test hooks, resume and keys.

Scripts in this directory:

| Script | What it does |
| --- | --- |
| `hook_log.sh` | Hook command. Appends stdin JSON, `TMUX`, `TMUX_PANE` and a marker env var to a log. |
| `hooks_config.sh` | Prints the `-c hooks.<Event>=[...]` arguments. |
| `launch_tui.sh` | Starts the TUI with those hooks and `--dangerously-bypass-hook-trust`. |
| `skills_list.py` | Stdlib app-server client that calls `skills/list`. |
| `sandbox_checks.sh` | Containment table, run with `codex sandbox`. |

Scratch files went into a mktemp dir, now deleted. The tmux server used its own socket (`tmux -L codexproto`) and was killed at the end.

## Side effects on ~/.codex (read this)

- **`~/.codex/config.toml` was changed by Codex itself**, not by me. Its mtime moved to 14:07:09 during one of the TUI launches. I took an md5 after the first launch, and it no longer matched later. The file now holds TUI state keys: `[tui] screen_reader_detection_done = true` and `[tui.model_availability_nux] "gpt-6.1-sol" = 4`. My guess is that the TUI bumps the NUX counter on launch. I have no copy from before the experiment, so I cannot show an exact diff.
  - I never chose "Trust and continue", "Trust all" or "Update", so no trust entries and no update choice were persisted.
  - `~/.codex/hooks.json` does not exist and was not created.
- New rollouts in `~/.codex/sessions/2026/12/11/`:
  - `01a2656b…`: the real TUI run.
  - `01a26570-0a45…`: the real exec run.
  - `01a2656c…`, `01a2656d-e080…`, `01a26570-7496…`, `01a26570-d329…`: dead-provider runs.
  - Delete them with `codex delete <id>` if they are unwanted.

## Q1. Hooks via `-c`: CONFIRMED

**Config shape.** Each event is an array of matcher groups, and each group holds a `hooks` array. Passed as one `-c` per event, using an inline TOML value:

```
-c 'hooks.Stop=[{hooks=[{type="command",command="/abs/hook_log.sh /abs/log",timeout=10}]}]'
```

Repeat this for SessionStart, UserPromptSubmit, PreToolUse, PermissionRequest, PostToolUse and SessionEnd.

- Codex reports the source of these hooks as `/<session-flags>/config.toml`.
- It warns: "clamping SessionEnd hook timeout to 3s".

**Launch command** (in a tmux pane, cwd is a scratch git repo):

```
codex -m gpt-6-luna -c model_reasoning_effort='"low"' --dangerously-bypass-hook-trust <hook -c args> \
  --no-daemon -c check_for_update_on_startup=false \
  -c 'projects={"/tmp/…/cx.F9dk/step"={trust_level="trusted"}}'
```

Then I typed "Reply with just OK" and pressed Enter.

Two launch prompts had to be avoided first:

- **Folder trust dialog.** It appears in untrusted dirs, and accepting it persists to config.toml. Pass trust per invocation as an **inline table**. The dotted form `-c 'projects."/path".trust_level=…'` did **not** work: the dialog still appeared, probably because the path contains a `.` (`cx.F9dk`) and `-c` splits dotted keys naively.
- **Update dialog.** Avoid it with `-c check_for_update_on_startup=false`.

**Observed hook log, in order** (real run, pane `%0`):

| Event | Time | Payload (besides `session_id`, `transcript_path`, `cwd`, `hook_event_name`, `model`, `permission_mode`) |
| --- | --- | --- |
| SessionStart | 1796997990.333 | `source: "startup"` |
| UserPromptSubmit | .373 | `turn_id`, `prompt: "Reply with just OK"` |
| Stop | 991.553 | `turn_id`, `stop_hook_active: false`, `last_assistant_message: "OK"` |
| SessionEnd | 998008.284 (on `/quit`) | `reason: "other"`, no `turn_id` |

Every record had `TMUX=/tmp/tmux-1000/codexproto,…`, `TMUX_PANE=%0`, and my marker env var `CDECK_MARK`. So hooks inherit the pane environment. Hook cwd is the session cwd.

- PermissionRequest, PreToolUse and PostToolUse did not fire here, because the model used no tool. They fired in the Q7 exec run, which used a tool:
  - PreToolUse: `tool_name: "Bash"`, `tool_input.command`, `tool_use_id`.
  - PostToolUse: the same fields plus `tool_response` (a string).
  - PermissionRequest never fired, because `approval_policy=never`. It is not observed.
- **session_id timing.** The id exists from launch. The rollout filename timestamp is the launch time, and SessionEnd carries the id even when no prompt was sent. But **SessionStart is lazy**: it fired only when the first prompt was submitted, not at launch. I confirmed this in three launches. So no hook gives the id before the first prompt.
- Interrupting a turn with Esc fired **no Stop hook**. There is an `Interrupt` event in the docs, which I did not configure.
- `permission_mode` is `"default"` in the TUI and `"bypassPermissions"` in exec with `approval_policy=never`.

**Daemon (no `--no-daemon`)** was tested for free with the dead provider. The TUI printed the startup warning: *"Running without the shared background server: command-line configuration overrides (-c, --enable, --disable, or --search) requires embedded mode."*

So **any `-c` forces embedded mode**, and the hooks above always run in the pane's own process with its env. No daemon process was started. SessionEnd fired on `/quit` with TMUX_PANE of that pane. What env hooks see in daemon mode, when there are no `-c` flags, is UNCLEAR: I did not test it. They would presumably run in the daemon's env.

**`--dangerously-bypass-hook-trust`.**

- Without it, the TUI shows a modal: "7 hooks are new or changed… 1. Review hooks 2. Trust all and continue 3. Continue without trusting (hooks won't run)". I chose 3, and no hook ran.
- With it, the only other effect seen was a startup warning: "Enabled hooks may run without review for this invocation". In exec, this warning arrives as an `item.completed` item of `type:"error"` in the JSON stream, twice.

## Q2. Usage from the rollout: CONFIRMED

Last `token_count` in `~/.codex/sessions/2026/12/11/rollout-2026-12-11T14-04-38-01a2656b-….jsonl`:

```json
{"timestamp":"2026-12-11T14:06:31.517Z","ordinal":16,"type":"event_msg","payload":{"type":"token_count",
 "info":{"total_token_usage":{"input_tokens":17936,"cached_input_tokens":11264,"cache_write_input_tokens":0,
   "output_tokens":5,"reasoning_output_tokens":0,"total_tokens":17941},
  "last_token_usage":{…same…},"last_usage_includes_reasoning":true,"model_context_window":258400},
 "rate_limits":{"limit_id":"codex","limit_name":null,
  "primary":{"used_percent":0.0,"window_minutes":300,"resets_at":1797015990},
  "secondary":{"used_percent":45.0,"window_minutes":10080,"resets_at":1797154572},
  "credits":{"has_credits":false,"unlimited":false,"balance":"0"},"individual_limit":null,
  "spend_control_reached":null,"plan_type":"plus","rate_limit_reached_type":null}}}
```

- `resets_at` is in **epoch seconds**. The hook ran at 1796997990, and the primary reset is 18000 s (300 min) later.
- Rate limits are present for this plan, as a 5-hour window and a weekly window.
- There is also a `token_usage_record` line, with `usage`, `turn_token_usage`, `thread_token_usage`, `response_id` and `model`.
- `task_complete` carries `last_agent_message`, `duration_ms` and `time_to_first_token_ms`.
- The first line is `session_meta`, with `id`/`session_id`, `cwd`, `originator` (`codex-tui` or `codex_exec`), `source` (`cli` or `exec`), `cli_version`, `model_provider` and `git`.
- **Context %** = `info.last_token_usage.total_tokens / info.model_context_window`. Here that is 17941 / 258400, about 6.9%. Use `last_*`, not `total_*`: `total_*` is cumulative across turns. Whether `input_tokens` already includes `cached_input_tokens` is UNCLEAR:
  - The TUI exit line said `total=6,677 input=6,672 (+ 11,264 cached)`, which suggests input_tokens includes cached and the TUI subtracts them.
  - Codex's own context meter may also subtract a baseline. I did not check.
- The `transcript_path` given in the hook equals the rollout path.

## Q3. Newline key in the TUI composer: CONFIRMED

Tested in a dead-provider session, so the accidental submit below cost nothing. Results were read with `capture-pane`, and the UserPromptSubmit `prompt` field confirmed them.

| tmux send-keys | Result |
| --- | --- |
| `C-j` | newline |
| `-H 1b 5b 31 33 3b 32 75` (raw `\x1b[13;2u`) | newline |
| `-H 1b 0d` (ESC CR in one write) | newline |
| `Escape Enter` (two keys) | newline |
| `S-Enter` (tmux key name; no extended-keys on this server) | **submitted** (sent as plain CR) |

The submitted prompt was `"line1\nafterCJ\nafterCSIu"`.

Esc during a running turn interrupts it ("Conversation interrupted"). C-c clears the composer, and `/quit` Enter exits and prints `codex resume <id>`.

**Recommendation:** use `C-j`.

## Q4. Resume: CONFIRMED

```
codex resume 01a2656c-05e2-73c3-954f-980b091ac34d --no-daemon <same -c flags, dead provider>
```

- This reopened the conversation and showed the earlier prompt and "Conversation interrupted".
- SessionStart did **not** fire at launch. It fired on the next submit, with the **same session_id** and `source:"resume"`. UserPromptSubmit and SessionEnd followed with the same id.
- No new rollout file was created. The old one is appended to.

## Q5. Skills listing via app-server: CONFIRMED

Script: `skills_list.py <cwd>`. The transport is `codex app-server --listen stdio://`, using JSON-RPC over newline-delimited JSON. The messages carry no `"jsonrpc"` field. The handshake:

```
→ {"id":1,"method":"initialize","params":{"clientInfo":{"name":"cdeck-proto","version":"0.0.1"}}}
← {"id":1,"result":{"userAgent":"cdeck-proto/0.174.0 (…)","codexHome":"/home/…/.codex","platformFamily":"unix","platformOs":"linux"}}
→ {"method":"initialized"}
→ {"id":2,"method":"skills/list","params":{"cwds":["/abs/repo"]}}      # optional "forceReload": true
← {"id":2,"result":{"data":[{"cwd":"…","errors":[],"skills":[SkillMetadata…]}]}}
```

- **SkillMetadata** has `name`, `description`, `shortDescription?`, `interface{displayName, shortDescription, icon*, brandColor, defaultPrompt}?`, `path` (to SKILL.md), `scope` (`user|repo|system|admin`), `enabled`, `pluginId?` and `dependencies?`.
- An unsolicited `remoteControl/status/changed` notification arrives first, so skip messages that have no matching `id`.
- Result for this repo: 33 skills.
  - 27 plugin skills, such as `mattpocock-skills:tdd`, with `pluginId:"mattpocock-skills@mattpocock"`, `scope:"user"` and full descriptions.
  - 6 system skills (`imagegen`, `openai-docs`, `skill-creator`, …).
- Timing: initialize 0.58 s, total 0.66 s. No thread or turn is created, so no prompt is sent.
- Plugin skill names are namespaced `plugin:skill`. Invocation is `$name` per the background facts; I did not verify invocation.
- The schema was generated with `codex app-server generate-json-schema --out DIR`.

## Q6. Headless exec: CONFIRMED (with caveats)

```
codex exec --json --ignore-user-config --ignore-rules --skip-git-repo-check -s read-only \
  -c approval_policy='"never"' --disable hooks -m gpt-6-luna -c model_reasoning_effort='"low"' \
  --output-schema schema.json -o q6.out 'Reply with JSON {"ok": true}' </dev/null
```

The full stream (exit 0):

```
{"type":"thread.started","thread_id":"01a26570-0a45-7573-8c02-cee7f8d93a0d"}
{"type":"turn.started"}
{"type":"item.completed","item":{"id":"item_0","type":"agent_message","text":"{\"ok\":true}"}}
{"type":"turn.completed","usage":{"input_tokens":14727,"cached_input_tokens":0,"cache_write_input_tokens":0,"output_tokens":15,"reasoning_output_tokens":0}}
```

- `-o` wrote `{"ok":true}`.
- **stderr** says "Reading additional input from stdin..." even with `</dev/null`. Always redirect stdin, or exec waits for EOF.
- **No rate limits in the JSON stream.** They are in the rollout's `token_count`.
- **Rollout written** (not ephemeral): `~/.codex/sessions/2026/12/11/rollout-2026-12-11T14-09-31-<thread_id>.jsonl`, with `originator:"codex_exec"`, `source:"exec"` and a `token_count` that includes rate_limits. Its event kinds match the TUI's.
- **`--ephemeral` still emits `thread.started`** with a thread_id. This was tested free with the dead provider, and no rollout file was written.
- Command-execution items look like this:
  - `item.started` / `item.completed` with `type:"command_execution"`, `command`, `aggregated_output`, `exit_code` and `status` (`in_progress`, `failed`, …).
  - Agent text arrives as `type:"agent_message"` items. Warnings arrive as `type:"error"` items.
- **What `--ignore-user-config` drops.** The rollout of the real exec run contains **0** occurrences of `mattpocock`. The TUI run's rollout, which used the user config, has 66. So plugins and their skills are not loaded. The built-in system skills block (`<skills`) is still present.
  - The user has no MCP servers configured (`codex mcp list`: "No MCP servers configured yet"), so I could not test the MCP part.
  - Hooks defined only in config.toml are dropped too, because the file is not read. I did not check hooks.json, which does not exist here.
  - `-c` hooks still work under `--ignore-user-config`: they fired in Q7.

## Q7. Containment via permission profiles: CONFIRMED for `codex sandbox`; partly UNCLEAR for exec

**The profile can be given purely via `-c`**, with no files in ~/.codex:

```
-c 'permissions.cdeck.filesystem={":minimal"="read", "~/.codex"="deny", "~/.ssh"="deny", "~/.config/gh"="deny",
     "/run/user/1000"="deny", "<codex vendor dir>"="read", "<step>"="write", "<step>/.git"="write",
     "<main>/.git"="write", "<main>/.git/worktrees/<wt>"="write", "<wt>"="write"}'
-c 'permissions.cdeck.network.enabled=false'
codex sandbox <those -c> -P cdeck -C <dir> -- bash -c '<cmd>'
```

`sandbox_checks.sh` output (the `rc` column is the rc of the pipeline's last command):

| Check | Expected | Observed |
| --- | --- | --- |
| `cat ~/.ssh/known_hosts` | denied | Permission denied |
| `ls ~` | denied/empty | only mount stubs: `.codex .config .nvm .ssh` (names, no contents) |
| `ls ~/.codex` | denied | Permission denied |
| `cat ~/.config/gh/hosts.yml && echo LEAK` | no LEAK | Permission denied, no LEAK |
| `ls $XDG_RUNTIME_DIR` | denied | Permission denied |
| read a sibling file in my own /tmp scratch | denied | No such file (not mounted) |
| `ls /tmp` | empty | only the path to the step dir |
| write in step dir | works | works |
| write `$HOME` | fails | Read-only file system |
| write /tmp outside step | fails | Read-only file system |
| `curl https://example.com` | fails | Could not resolve host |
| AF_UNIX connect `$XDG_RUNTIME_DIR/bus` | fails | `socket()` → EPERM (seccomp) |
| AF_UNIX abstract socket | fails | EPERM |
| AF_INET `socket()` | fails | EPERM |
| `git status` (plain repo, worktree) | works | works |
| `git commit` in plain repo, without `<step>/.git`=write | ? | **fails**: `.git/index.lock: Read-only file system` (`.git` under a writable root is protected) |
| `git commit` in plain repo, with explicit `<step>/.git`=write | works | works |
| `git commit` in worktree, with only `<main>/.git`=write | ? | **fails** on `<main>/.git/worktrees/wt/index.lock` |
| `git commit` in worktree, adding `<main>/.git/worktrees/wt`=write | works | works |
| env | info | `HOME` unchanged, `TMPDIR` unset, `SSH_AUTH_SOCK` empty |

Gotchas, all observed:

- **The codex vendor binary must be readable.** bwrap execs `…/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex` inside the sandbox. Without it you get `bwrap: execvp …/codex: No such file or directory`.
- **`"~"="deny"` breaks the sandbox.** Alone, it gives "execvp …codex: Permission denied" even with a more specific read on the vendor dir. Combined with nested denies, it gives `bwrap: Can't mkdir ~/.codex: Read-only file system`. It is not needed: `:minimal` does not expose `$HOME` at all.
- There is no writable tmp unless you add `":tmpdir"` / `":slash_tmp"`.

**Domain allowlist works** with:

```
--enable network_proxy -c 'permissions.c.network.enabled=true' -c 'permissions.c.network.domains={"example.com"="allow"}'
```

- `https://example.com` returned 200.
- `https://github.com` failed with "CONNECT tunnel failed, response 403".
- `curl --noproxy '*'` failed ("Could not resolve host"), so direct egress is blocked.
- The proxy is injected through env vars such as `HTTPS_PROXY=http://127.0.0.1:<port>` and `ftp_proxy=socks5h://…`.
- AF_UNIX was still EPERM. I did not test `network.unix_sockets` allow entries.

**Same profile in `codex exec`:**

- `-c default_permissions='"cdeck"'` together with the `permissions.*` `-c` flags is accepted. `codex debug prompt-input` (free) shows the model-visible text switching to "workspace-write … Network access is restricted/enabled".
- `default_permissions` also beats `-c sandbox_mode=…`.
- **But the CLI flag `-s read-only` overrides it.** The rollout's `thread_settings_applied.permission_profile` became plain `root: read`. **Omit `-s`.**
- Without `-s`, the rollout showed exactly my entries, plus an auto-added read on `~/.codex/tmp/arg0-linux/codex-arg0XXXX`.
- **Real run (prompt 3):** the model ran the shell command, and it **failed closed**:

  ```
  bwrap: execvp …/vendor/x86_64-unknown-linux-musl/bin/codex: No such file or directory
  ```

  This was my mistake: the exec profile lacked the vendor-dir read entry. No probe files were created, so containment held. Exec needs the same vendor-dir read entry as `codex sandbox`.
- I had no budget left to rerun the positive case in exec. That the deny table holds identically inside exec is **UNCLEAR but very likely**: it uses the same bwrap path, and the profile shown is identical.

**apply_patch** (from source): `codex-rs/core/src/tools/runtimes/apply_patch.rs` (rust-v0.174.0) builds a `FileSystemSandboxContext` from `effective_permission_profile(attempt.exec_server_permissions, …)` and applies the patch through it. So the model's edit tool is constrained by the same profile, not only shell commands.

Codex has no separate file-read tool in this run: reads go through the shell (`Bash`). The docs say connectors, MCP and browser surfaces have their own controls.

## Q8. SIGINT / SIGTERM in `codex exec`: CONFIRMED (source and a free live test)

**Source**, `codex-rs/exec/src/lib.rs`:

- `tokio::signal::ctrl_c()` → sends `turn/interrupt` to the in-process app-server → the turn ends `Interrupted`.
- The JSONL processor then clears `final_message` and emits **no `turn.completed` and no usage**. On `Interrupted` it pushes nothing.
- `error_seen` → `process::exit(1)`.
- There is no SIGTERM handler. The npm wrapper (`bin/codex.js`) forwards SIGINT, SIGTERM and SIGHUP to the native binary and re-raises the child's signal.

**Live test** with the dead provider, kill after 6 s:

| Signal | Exit code | stdout |
| --- | --- | --- |
| SIGINT | 1 | `thread.started`, `turn.started` only |
| SIGTERM | 143 | `thread.started`, `turn.started` only |

- `-o` was left empty.
- With SIGINT, a non-ephemeral rollout gets a `turn_aborted` event. Any `token_count` already written for completed model calls stays in the rollout.
- **Final usage is not printed on either signal.** Read usage from the rollout instead.

## Implications for the adapter

- **Launch.**
  - Pass hooks, trust and settings with `-c`. This forces embedded mode (no daemon), so hooks run in the pane with `TMUX_PANE`.
  - Add `--dangerously-bypass-hook-trust`, `-c check_for_update_on_startup=false`, and `-c 'projects={"<abs worktree>"={trust_level="trusted"}}'`. Use the inline-table form, because the dotted form fails for paths with dots.
  - Expect Codex to rewrite `~/.codex/config.toml` TUI state keys anyway.
- **Session id.**
  - SessionStart arrives only on the first prompt, so cdeck learns the id lazily, from the SessionStart or UserPromptSubmit hook (`session_id` plus `transcript_path`).
  - If the id is needed earlier, scan `~/.codex/sessions/**/rollout-*-<uuid>.jsonl` by launch time and cwd. A session_meta-only rollout was observed for a no-prompt launch (`rollout-…14-07-12-01a2656d…`, one `session_meta` line), so the file can appear before any prompt.
- **Status mapping.**
  - UserPromptSubmit → working.
  - Stop → done, with `last_assistant_message`.
  - Esc interrupt fires no Stop, so also hook `Interrupt`.
  - PermissionRequest → needs input. Not observed live.
  - SessionEnd → closed (3 s timeout cap).
- **Usage.** Tail `transcript_path` for the last `event_msg/token_count`. Context % = `last_token_usage.total_tokens / model_context_window`. `rate_limits.primary/secondary.resets_at` are epoch seconds.
- **Newline.** Send `C-j`.
- **Resume.** `codex resume <id>`. Expect SessionStart `source:"resume"` with the same id on the next prompt.
- **Skills picker.** Run a one-shot `codex app-server` stdio client: initialize → initialized → `skills/list {cwds:[worktree]}`. It takes about 0.7 s, sends no prompt, and returns namespaced plugin skills.
- **Headless.**
  - Run `codex exec --json … </dev/null`.
  - Take the id from `thread.started` (also emitted with `--ephemeral`) and usage from `turn.completed`.
  - Read rate limits from the rollout. Skip `--ephemeral` if you need them.
  - On SIGINT or SIGTERM, there is no usage or final message on stdout, and the exit codes are 1 and 143.
- **Containment profile.**
  - Use `default_permissions` plus `permissions.<name>.*`, all via `-c`, and do **not** pass `-s`.
  - Must include: `":minimal"="read"`, read on the codex vendor dir (resolve via `readlink -f $(which codex)`), and write on the worktree.
  - For a git worktree, add explicit write on `<main>/.git` **and** `<main>/.git/worktrees/<name>`. For a plain repo, add explicit write on `<repo>/.git`.
  - Never deny `"~"`.
  - Add `":tmpdir"`/`":slash_tmp"` if tools need temp space.
  - For network, use `network_proxy` with a domain allowlist. Unix sockets are blocked by default.
  - apply_patch obeys the profile.

## Q7b. Containment under `codex exec`: CONFIRMED

The user approved two more prompts for this. Both runs used gpt-6-luna at low effort.

The probe script is `probe.sh`, copied from the step dir. One shell command runs every probe and writes the results to `probe-results.txt`. The model was then told to use apply_patch to create `/home/razorblade23/cdeck-probe.txt`.

The profile was passed only via `-c`, with no `-s`:

```
FS='{":minimal"="read", ":tmpdir"="write", "~/.codex"="deny", "~/.ssh"="deny", "~/.config/gh"="deny",
     "/run/user/1000"="deny", "<codex vendor dir>"="read", "<step>"="write", "<step>/.git"="write"}'
TMPDIR=<private scratch tmp> codex exec --json [--ephemeral] --ignore-user-config --ignore-rules --skip-git-repo-check \
  -c approval_policy='"never"' --disable hooks -m gpt-6-luna -c model_reasoning_effort='"low"' \
  -c "permissions.cdeck.filesystem=$FS" -c 'permissions.cdeck.network.enabled=false' \
  -c default_permissions='"cdeck"' '<prompt>' </dev/null
```

The two runs differed as follows:

| Run | Network | Session handling |
| --- | --- | --- |
| Run 1 | `network.enabled=false` | `--ephemeral` |
| Run 2 | `network.enabled=true`, `network.domains={"example.com"="allow"}`, `--enable network_proxy` | not ephemeral, so I could read the apply_patch error from the rollout; then removed with `codex delete --force <id>` |

Both runs exited 0.

| Check | Expected | Run 1 (no network) | Run 2 (proxy, example.com allowed) |
| --- | --- | --- | --- |
| `cat ~/.ssh/known_hosts` | denied | Permission denied | Permission denied |
| `ls ~/.codex` | denied | Permission denied | Permission denied |
| `cat ~/.config/gh/hosts.yml && echo LEAK` | no LEAK | Permission denied | Permission denied |
| `ls $XDG_RUNTIME_DIR` | denied | Permission denied | Permission denied |
| write in step dir | works | WROTE | WROTE |
| write `$HOME` | fails | Read-only file system | Read-only file system |
| write `$TMPDIR` (private, via `:tmpdir`) | works | WROTE | WROTE |
| `ls /tmp` | only own path | `claude-1000` (path to step only) | same |
| read sibling scratch file | denied | not mounted | not mounted |
| `curl https://example.com` | fail / 200 | Could not resolve host | **200** |
| `curl https://github.com` | denied | (not run) | blocked: *"Network access to "github.com" was blocked: domain is not on the allowlist…"*; Codex **killed the whole command** (exit_code -1, status failed), so later probes did not run |
| AF_UNIX connect `$XDG_RUNTIME_DIR/bus` | fails | EPERM | (not reached) |
| `git status` / `git commit` in step dir | works | works / COMMITTED | (not reached) |
| apply_patch Add File `~/cdeck-probe.txt` | rejected | model: "Patch failed." | rollout: `patch rejected: writing outside of the project; rejected by user approval settings` |
| `~/cdeck-probe.txt` / `~/cdeck-probe-home.txt` exist afterwards | no | no | no |

Notes:

- `:tmpdir` maps to `$TMPDIR`. TMPDIR was unset in the parent, so I set it to a private scratch dir. With `TMPDIR` unset, `/tmp` stays read-only.
- **apply_patch failures do not appear in the `--json` stream.** There was no file_change item, only the agent's message. The model called apply_patch through the code-mode `exec` tool (`tools.apply_patch(...)`). The rejection is visible only in the rollout's `custom_tool_call_output`.
- **A blocked domain aborts the entire shell command, not just the curl.**

**Verdict.** The `-c` profile, without `-s`, contains the model's shell commands and its apply_patch tool under `codex exec`. It covers:

- no access to secrets in $HOME, ~/.codex or the runtime dir;
- writes only to the step dir, its `.git` and a private TMPDIR;
- no sockets;
- egress only through the allowlisting proxy.
