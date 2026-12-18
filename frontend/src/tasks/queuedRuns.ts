/**
 * Asking before an act that would start or Cancel Queued Runs (ADR-0039, ADR-0040). Removing a
 * blocker link, or giving a Task in Done `wontfix`, can free a Run Queued on the Task it blocked,
 * which then begins, or Cancel it. The server refuses such a request with `queued_runs`, naming the
 * Runs; the page asks you, then sends the same request again with them in `runs_answered`.
 */

/** A Queued Run the act would start or Cancel, on the blocked Task it is Queued on. */
export type QueuedRun = {
  id: number
  task_id: number
  task_title: string
  effect: 'start' | 'cancel'
}

/** An error from the API, as far as a refusal is read from it. */
export type Refused = { status?: number; reason?: string; data?: Record<string, unknown> }

/** The error if it is a 409 refusal for `reason`, or null for any other error. */
export function refusedFor(error: unknown, reason: string): Refused | null {
  const refused = error as Refused | null
  return refused?.status === 409 && refused.reason === reason ? refused : null
}

/** The Runs carried by a refusal for Queued Runs (409 `queued_runs`), or null for any other error. */
export function queuedRunsRefusal(error: unknown): QueuedRun[] | null {
  const refused = refusedFor(error, 'queued_runs')
  return refused && ((refused.data?.runs as QueuedRun[] | undefined) ?? [])
}

/** "a", "a and b", "a, b and c". */
function inWords(items: string[]): string {
  if (items.length < 2) return items.join('')
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`
}

/** "Run 114 on T-690" for one, "Runs 114 and 116" for several. */
function runNames(runs: QueuedRun[]): string {
  if (runs.length === 1) return `Run ${runs[0].id} on T-${runs[0].task_id}`
  return `Runs ${inWords(runs.map((r) => String(r.id)))}`
}

/** What the act does to the Runs: "start Run 114 on T-690", "Cancel Runs 114 and 116", or both. */
function effects(runs: QueuedRun[]): string {
  const parts: string[] = []
  for (const [effect, verb] of [
    ['cancel', 'Cancel'],
    ['start', 'start'],
  ] as const) {
    const these = runs.filter((r) => r.effect === effect)
    if (these.length > 0) parts.push(`${verb} ${runNames(these)}`)
  }
  return parts.join(' and ')
}

/** The act's button: the act, as "Remove", and what it does to the Runs. */
export function actWithRuns(act: string, runs: QueuedRun[]): string {
  return `${act} and ${effects(runs)}`
}

/** The dialog's heading, the question: "Start Run 114 on T-690?". */
export function runsQuestion(runs: QueuedRun[]): string {
  const said = effects(runs)
  return `${said.charAt(0).toUpperCase()}${said.slice(1)}?`
}

/**
 * Sends a request, and while it is refused for Queued Runs asks you about them, then sends it again
 * with those you agreed to as `runs_answered`. The Runs can have grown in between: you are asked
 * again, with the new list. Gives the answer, or `done: false` if you kept things as they are, in
 * which case nothing more was sent. Any other refusal is passed on.
 */
export async function askingAboutRuns<T>(
  send: (runsAnswered: number[] | undefined) => Promise<T>,
  ask: (runs: QueuedRun[]) => Promise<boolean>,
): Promise<{ done: true; value: T } | { done: false }> {
  let answered: number[] | undefined
  for (;;) {
    try {
      return { done: true, value: await send(answered) }
    } catch (error) {
      const runs = queuedRunsRefusal(error)
      if (runs === null) throw error
      if (!(await ask(runs))) return { done: false }
      answered = runs.map((r) => r.id)
    }
  }
}

/** The heading when deleting a Task would: `Delete "Title"? It would start Run 114 on T-690`. */
export function deleteQuestion(title: string, runs: QueuedRun[]): string {
  return `Delete "${title}"? It would ${effects(runs)}`
}
