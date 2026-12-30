# Unattended work is limited by the Plan, not by dollars

Status: accepted. Amended by [ADR-0081](0081-a-step-can-fall-back-to-another-agent-when-a-plan-limit-is-reached.md): a step with a `fallback` goes on with a second Agent.

Beyond ADR-0013's per-step time and spend limits, cdeck adds no spend cap across Runs, no daily or weekly dollar budget. A step's cost is a list-price estimate that doesn't match what a Plan charges, so a dollar cap would be a second, less accurate guard next to the Plan limits, which are the real cap. The volume is already bounded by Approval and the global cap of one Agent step (ADR-0012).

Each Agent step attempt records its estimated cost, token counts, duration and turns. Cost is recorded per attempt as the difference from the previous attempt's total, because a resumed conversation's total includes earlier calls. A Run shows the sum over its attempts and each attempt's figure beside the limits it ran under. Cost is always labelled an estimate. At the start and end of each attempt cdeck also records the 5-hour and weekly Plan limit readings. The inspector shows the change, never as the attempt's own use, since your Sessions draw on the same limits.

One optional setting, off by default and global, holds an Agent step from starting while either Plan limit is above a threshold you choose, such as 80%, so unattended work leaves headroom for your own Sessions. The step is Queued, shows the reason and the reset time, and starts by itself once the reading drops. A hold never stops a step already running, and it sends no Notification.

A step that is stopped by a Plan limit mid-run is its own outcome, Stopped by Plan limit, and not a plain failure or a success. It fails the Run like any failed Step. The Run shows the reset time and sends the usual failure Notification. cdeck never waits for the window and resumes by itself: nothing documents that a conversation resumes cleanly after a limit, and a weekly reset can be days away. After the reset you Retry as usual, with limits you may raise.

Recognition rests on thin ground. The headless `result` event and exit code for a limit hit are undocumented, and one report has a hit coming back as ordinary output with exit 0. So the supervisor keeps every attempt's raw stream and exit code, and counts an attempt as stopped by a Plan limit on either a rejected `rate_limit_event` or the limit message in its output, even with exit 0. The first natural hit is used to confirm this. A hit is not provoked on purpose, because that would spend your Plan.

## Considered Options

- **A daily or weekly spend cap**: a number that is easy to explain, but built on an estimate that isn't what the Plan charges, and the Plan limit already stops work.
- **Waiting and resuming by itself after a limit**: needs no hands, but resuming after a limit is undocumented and a long wait would hold the Task's one unfinished Run.
- **Treating a limit hit as an ordinary failure**: simplest, but it would hide the reset time, and the exit code may say success.
- **Always holding below a fixed threshold**: protects your Sessions, but a number nobody chose would silently delay work.

## Consequences

- A held Run still blocks its Task, as any unfinished Run does, and shows in `◆ n` only if it needs you, which a hold doesn't.
- A Run that has been held a long time makes no sound. You find it in the inspector.
- Plan limit readings come from the stream's `rate_limit_event`, which cdeck doesn't parse yet and whose shape is documented only by third parties. Its reset time may be in milliseconds where the status line gives seconds.
- Confirming the detection is follow-up work after the first real limit hit.
