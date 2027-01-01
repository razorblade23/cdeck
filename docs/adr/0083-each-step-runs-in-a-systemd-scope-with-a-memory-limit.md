# Each step runs in a systemd scope of its own, with a memory limit

Status: accepted, built (T-1209). Adds to [ADR-0015](0015-agent-steps-outlive-cdeck-and-runs-are-stored.md) and [ADR-0019](0019-agent-steps-run-through-a-supervisor-and-an-adapter.md): where a supervisor runs, and how a killed one is explained.

A supervisor had a session of its own, but stayed in the cgroup cdeck was started in. Under tmux on systemd that is one scope for cdeck and every step of every Run. Three times, a test started by one step used up the machine's memory. The kernel killed that test, and systemd, whose default for a scope is to stop all of it after such a kill, then stopped cdeck and every other step. They failed as `interrupted`, which didn't say why.

**Each supervised process tree gets a transient scope**, `cdeck-step-ID.scope`, in the user's systemd manager: one for an Attempt, and one for each run of its Verify commands. The scope has a memory limit, and no swap, as a step could otherwise go on far past the limit by filling the swap.

**The limit is a setting of cdeck's, 8 GB by default**, which was the user's decision. It can be changed or turned off in Settings, and holds for Attempts that start afterwards. With it off, a step still gets its scope, so that a kill by the kernel stays its own. An Agent can't change the setting.

**The supervisor moves itself in**, by asking systemd over D-Bus (`busctl`) for a scope with its own process id, before it starts anything. So the id cdeck stores is still the supervisor's. If the scope can't be made, the supervisor goes on where it is. `systemd-run --scope` was rejected: it keeps the id too, but runs nothing if it can't make the scope, so a failure would fail the step.

**Within the scope, the limit is on a group of what the step starts**, and the supervisor is in another beside it. In one group with them, the supervisor was itself killed now and then, a few milliseconds after the program that used the memory, while that program's memory was still being freed. The scope as a whole has the limit and 256 MB more.

**Any kill for lack of memory in the scope fails the step as `out_of_memory`**, even if the Agent itself lived. The kernel's count in the scope (`memory.events`) says so, and whether the scope's own limit was the cause or the whole machine. There are two ways to learn of it:

- The supervisor lives: it watches the count, ends the step and writes the outcome, with what the Agent had reported until then.
- The supervisor was killed: it writes nothing. The scope has `OOMPolicy=stop`, so systemd ends the rest of it and keeps `oom-kill` as its result until asked. cdeck reads that, then resets the scope. With `continue`, systemd would keep no reason. With `kill`, the supervisor would die each time, and what it knows with it.

cdeck never retries such a step by itself, as with `interrupted`: it would most likely run out again.

## Consequences

- Without a usable systemd user manager (another init, a container, macOS, no user bus), steps start as before, with no limit. Settings says so.
- systemd before 253 doesn't take `OOMPolicy` for a scope. The limit holds there, but a step whose supervisor is the process killed still fails as `interrupted`.
- Cancel, the time limit and a normal end now also end processes that left the Agent's process group, as the whole scope is emptied.
- The limits of several steps can add up to more than the machine has. cdeck doesn't hold steps back by free memory. The kernel then kills a process of some step, or another program of yours, but no longer cdeck along with a step.
- A limit for each Workflow, Step or Project, and limits for Sessions, are left out.
