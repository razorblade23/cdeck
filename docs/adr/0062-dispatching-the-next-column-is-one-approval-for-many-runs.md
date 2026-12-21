# Dispatching the Next Column is one Approval for many Runs

Status: accepted, not built (T-742). Amends [ADR-0013](0013-agent-steps-are-sandboxed-and-only-you-approve-a-run.md).

You want to leave cdeck working overnight on what you queued, but every Run needs your press on its own Task. Everything after the press is already unattended: Triage sets an Assessment, its Approval carries over once to the Workflow its Track routes to (ADR-0026, ADR-0061), a Blocked Task waits in the Queue (ADR-0039), the step limits and the Plan-limit hold pace the work (ADR-0017, ADR-0035), and a Merge step can merge without you (ADR-0042). So no orchestrating Agent is added. cdeck's supervisor already watches every Run, by rule, and its context never fills. Models work only inside Steps, as before.

What is added is **▷ Run Next**, an action on the Next Column. Its confirmation lists each of the Column's Tasks with the Workflow its own `▷ Run` would begin, Triage for an untriaged one, and you may untick any. **Your confirmation is the Approval** of one Dispatch per ticked Task, for exactly the text it showed, as Run children's is for its Child Runs (ADR-0037). The Runs begin in the Column's Card order, so the Queue takes them in the order you set. It leaves out, and says why, a Task with an Unfinished Run, one that routes to `human`, a Parent Task with Child Tasks, and one whose Track is blocked. A Blocked Task is included and waits in the Queue.

Nothing records the Runs as a group: no page, no Cancel of them all. The Desk is where you see what they came to. A Gate or an Asking in any of them waits for you, as ever: nothing answers for you, not even with the recommended answer.

The action is in cdeck's pages only, never in `cdeck task` or for an Agent, because `cdeck task` runs inside Sessions and Steps.

## Considered Options

- **An orchestrating Agent, awake or waking on a schedule**: would make by judgement the choices cdeck makes by rule, fill its context or pay to rebuild it, and need the power to approve Runs that ADR-0013 keeps from Agents.
- **A standing order**, such as triaging every Task that enters Next: nothing to press, but a Task that an Agent created, by `/to-tickets` or a Breakdown, would approve its own Run.
- **A standing order only for Tasks you created**: `cdeck task create` in a Session runs as you, so cdeck can't tell yours from an Agent's.
- **A scheduled start**: rejected for the same reasons as in ADR-0039. Start now, and the limits and the Plan-limit hold spread the work.
- **Selecting Cards on the Board**: a selection mode is heavy on the phone, and unticking in the confirmation does the same.
- **The whole set as one object**: a second thing to list, Cancel and store, when the Desk already shows each Run.

## Consequences

- One press can begin as many Runs as Next holds. The step limits and the Plan limits are what hold them back.
- Each Run's Approval is its own Dispatch, so a carried-over Approval from its Triage counts once, as before.
- A Task added to Next after you confirmed is not in it.
