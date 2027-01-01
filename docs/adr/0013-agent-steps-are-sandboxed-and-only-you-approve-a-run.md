# Agent steps are sandboxed, and only you approve a Run

Amended by [ADR-0042](0042-cdeck-merges-a-pull-request-by-your-press-or-a-merge-step.md) (built): where the Project allows it, a Run's Approval also covers its Merge step, so its code can be merged before you review it.

Amended by ADR-0036 for Triggers: a Trigger's Approval is a Label you add in cdeck, not a label GitHub shows your `gh` login added, and the Run gets the title and body as cdeck held them when you added the Label, never Comments or Notes written or edited after. The Run is not begun if the Issue's title or body then differ. The rest holds.

Amended by [ADR-0062](0062-dispatching-the-next-column-is-one-approval-for-many-runs.md): one confirmation of **▷ Run Next** is your Dispatch of each Task it lists.

Amended by ADR-0041: an Agent step may also read, and never write, the files you uploaded for its Run's own Task.

Amended by [ADR-0035](0035-agent-steps-run-in-parallel-and-conflicts-are-shown-not-prevented.md#amendment-the-branch-check-looks-for-lost-work): a step fails for another branch or a tag only where work could be lost, or where its own commits landed on another branch.

A Run reads Issue text that strangers may have written, with nobody watching, so cdeck assumes that text can fully steer the Agent. An instruction to the Agent never counts as a barrier, and a Dispatched Run is held to the same rules as a triggered one.

Only your Approval lets a Run begin: your Dispatch, or, for a Trigger, a label that GitHub shows your `gh` login added and that cdeck didn't add itself. The Run gets the Issue's title, body and visible Comments, each Comment with its author and invisible HTML comments removed. It is refused if any of that text was edited between your label and cdeck reading it, and keeps that copy once begun.

An Agent step is contained by Claude Code's built-in sandbox for shell commands and its own permission rules for everything else, and fails if the sandbox can't start or doesn't work. The sandbox is the boundary for shell commands: every command runs inside it, with no list of allowed ones. A step has what its Workflow file grants over a restrictive default, and neither the repository nor your Claude Code settings widen that. It does load the repository's `CLAUDE.md` and rules, as instructions. It has only the tools cdeck names for it.

It gets the Issue's text from cdeck, no GitHub access, no credentials beyond the Claude login, and no network or web access unless granted. Its file tools read nothing outside its directory apart from what Claude Code needs. Its commands can't read your home, temporary or runtime directories beyond that directory, its repository's `.git`, its own temporary space and what is granted, though system files stay readable. A step that may not change files writes only to temporary space of its own. No step writes `.claude/`, `.codex/`, `.agents/` or `.mcp.json` at the top of its directory, and cdeck fails a step that changed one deeper down. It leaves out what sits in a folder that git ignored under the rules in force when the step began, such as `.venv/` or `node_modules/`, also where the step added ignore-rules files of its own, which leave out nothing themselves. It never leaves out a folder named `.claude`, `.codex` or `.agents`, nor one that held tracked configuration at the start. cdeck also fails a step after which a branch or tag other than the Task's branch has changed. A time and a spend limit always apply.

The branch and tag check can't tell the step's changes from others, so when a step fails on it alone, you may accept the changes: the step then counts as succeeded and the Run carries on without running it again. cdeck shows what changed and restores nothing. When you retry a step, you may raise its time and spend limits for that attempt.

A file may widen network domains, read-only paths, web tools, Unix sockets and the limits. With Unix sockets granted, your runtime and temporary directories stay hidden. It can't turn the sandbox off or run a command outside it, bypass permissions, add MCP servers, hand a step credentials or remove the time or spend limit.

A read path may not be, be inside or contain a place known to hold credentials, cdeck's own files or a runtime directory, and there is no override. cdeck refuses known credential locations only: you remain responsible for any other secret under a path you grant, such as a `.env` file or a token in a marketplace's git URL.

## Considered Options

- **Trusting text you read first**, with instructions to the Agent: nothing to build, but an allowed check command already runs arbitrary code, and the text can change after you read it.
- **A container, VM or sandbox runtime around the whole Agent**: stronger, and what Anthropic advises for fully unattended runs, but it needs your toolchains and Claude login inside and much more to build.
- **Running without the sandbox where it can't start**: works on more machines, but the rules left are not a security boundary.
- **Only the commands a Workflow file lists**: Claude Code matches their text, an allowed command still runs any code, and every Workflow would need a careful list.
- **No Unix sockets at all**: repositories whose checks need them, cdeck's among them, couldn't be checked.
- **Judging the deeper-down check by the ignore rules after the step**: a step could hide a planted folder by adding it to `.gitignore`. Where an ignore-rules file was changed or removed, the check looks at everything. Where files were only added, it leaves out a folder only if the pattern that decides it comes from a file that was there as the step began, which decided it then too. Looking at everything there as well was rejected: tools write a `.gitignore` into the cache folders they make, which then failed every step that installed dependencies. Every `.gitignore` counts, even one git ignores itself, unless its folder is ignored by the rules of the folders above it.
- **A fixed list of folders to skip** (`.venv`, `node_modules`): breaks for every toolchain not on it.
- **Leaving `CLAUDE.md` out**: no step could steer a later one through it, but skills that write code need the repository's conventions.
- **A read-only GitHub token for the step**: skills could read the Issue themselves, but a credential would sit within the step's reach. To be reconsidered if the skills can't work from handed-over text.
- **Approval by any collaborator's label, or any label**: issue templates and bots label strangers' Issues.

## Consequences

- The sandbox covers only shell commands, and the Agent's process as a whole isn't isolated.
- Any command can run any code inside the sandbox, and a granted domain can be used to send data out.
- Commands can read system files, installed plugins and skills, shell snapshots, your global git configuration and any mounted directory cdeck doesn't hide. File tools can read earlier conversations held in the step's directory, your own Sessions among them.
- Granting Unix sockets turns the socket filter off, so a command can reach any socket on a path it can read.
- A step that may change files can write most of the repository's shared `.git`. Git configuration and hooks are protected; branches, tags, the main checkout's `HEAD` and index, and `info/attributes` aren't. The branch and tag check finds damage after it is done, misses the rest (ADR-0035 names what), and can't by itself tell the step's changes from ones made meanwhile by you or another Task.
- A step that may change files can edit `CLAUDE.md` and `AGENTS.md` and so steer later steps. It can also create or replace nested agent configuration (`.claude/`, `.codex/`, `.agents/`, `.mcp.json`) while it runs. A Codex Session trusts its directory and bypasses hook review, so a planted `.codex/hooks.json` or `.codex/config.toml` would run unsandboxed in the next one, which is why `.codex/` and `.agents/` are protected like `.claude/`.
- A step can change configuration inside a folder that was already ignored when it began, as a dependency install does in `.venv/` or `node_modules/`. Agents don't load configuration from there, so the check doesn't look. A repository that ignores its own agent configuration (`.claude/` in its `.gitignore`) is still checked, and the check looks at everything where the step changed or removed an ignore-rules file. Where it only added some, a folder that no pattern matches itself, such as one ignored only by its own `.gitignore`, is looked in.
- While a step's command runs, your own writes to the repository's git configuration fail. A step ended by force leaves a lock file and empty files behind, which cdeck has to remove, so it ends steps gently first.
- Claude Code reports success for steps whose commands were all denied or couldn't run, so cdeck judges a step's outcome itself.
- A turn limit doesn't cover subagents.
- A Workflow whose checks need toolchains in your home directory names paths specific to your machine, and each step starts with empty package caches.
- Code a Run wrote or committed deserves the review a stranger's pull request would get, and cdeck says so where the Run ends.
- A Workflow may post a comment the Agent wrote without your seeing it, which could mislead or leak what the step could read. A Gate in the file is how you review it. Such a comment notifies nobody by `@` mention.
- Issue steps use only labels written in the file, so the Agent can't choose a label that approves another Run. Labels anything else adds through your login still count as yours.
- Hidden text other than HTML comments can still reach the Agent.
- Resuming a step's conversation puts it under your usual Session permissions, so cdeck asks you to confirm first.
- Containment was tried on Claude Code 2.1.333 and Linux, in a [throwaway prototype](https://github.com/razorblade23/cdeck/tree/prototype/containment-216/prototypes/containment-216). The branch, tag and nested configuration checks, resuming a conversation and granted web tools weren't tried.
- An Agent step given certain Grants can reach cdeck's own API, which has no login. Through it the step could write Workflow files, Dispatch, answer Gates and open Terminals, which is a shell outside the sandbox. This exists today; the write endpoints (ADR-0022) add self-widening of Grants. cdeck will **not** refuse such Grants. The widening confirmation is no defence, as a request to the API can confirm itself.
  - With no domain Grant and no web tools: not reachable (documented, and observed by the containment prototype).
  - `domains` naming `localhost` or `127.0.0.1`: reachable by shell commands (from docs and source, not run).
  - `domains` naming the machine's tailnet IP with `tailscale serve` on: probably reachable (inferred).
  - `web_tools: true`: WebFetch may read, though not write, through the tailnet HTTPS name (inferred).
  - A bare `*` domain: untested.
