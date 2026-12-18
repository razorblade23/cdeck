/**
 * The refusals of a move, a new Task or a Session opening that the page asks you about, and the
 * answers it then sends the same request again with. The server refuses in turn: open Child Tasks
 * (`children_open`), then a full Now (`wip_limit_reached`), then Queued Runs the move to Done would
 * start or Cancel (`queued_runs`). Each answer is kept as the next is asked, so that the last
 * request carries all of them.
 */
import type { ChildrenOpen, NowTask, OpenChild } from './api'
import { queuedRunsRefusal, type QueuedRun } from './queuedRuns.ts'
import type { Swap } from './sessionRequest'

/** What a refused request is sent again with: one answer, added to those given before it. */
export type Answer = Swap | { finish_children: 'wontfix' } | { runs_answered: number[] }

/** A question to ask you about a refusal, and what answering it does: send the request again. */
export type Question =
  | { kind: 'swap'; nowTasks: NowTask[]; answer: (swap: Swap) => void }
  | { kind: 'children'; refusal: ChildrenOpen; answer: () => void }
  | { kind: 'runs'; runs: QueuedRun[]; act: string; answer: () => void }

type Refused = { status?: number; reason?: string; data?: Record<string, unknown> }

function refusedFor(error: unknown, reason: string): Refused | null {
  const refused = error as Refused | null
  return refused?.status === 409 && refused.reason === reason ? refused : null
}

/** The Now Tasks carried by a WIP refusal (409 `wip_limit_reached`), or null for any other error. */
export function wipRefusal(error: unknown): NowTask[] | null {
  const refused = refusedFor(error, 'wip_limit_reached')
  return refused && ((refused.data?.now_tasks as NowTask[] | undefined) ?? [])
}

/**
 * The Parent Task refused for having open Child Tasks (409 `children_open`), with those, or null
 * for any other error. The page asks, then repeats the request with `finish_children: 'wontfix'`.
 */
export function childrenOpenRefusal(error: unknown): ChildrenOpen | null {
  const refused = refusedFor(error, 'children_open')
  if (!refused) return null
  return {
    taskId: refused.data?.task_id as number,
    title: (refused.data?.task_title as string | undefined) ?? '',
    children: (refused.data?.children as OpenChild[] | undefined) ?? [],
  }
}

/**
 * The act a move to Done is asked about as, by what it does to the Runs: Cancelling one comes only
 * of `wontfix`, on the Task or on the Child Tasks finished with it.
 */
export function moveAct(runs: QueuedRun[]): string {
  return runs.some((r) => r.effect === 'cancel') ? 'Finish as wontfix' : 'Move to Done'
}

/**
 * The question `error` asks, if it is a refusal with one, or null. Answering it calls `retry` with
 * the answer; a repeated refusal for Queued Runs asks again, and its answer replaces the last.
 */
export function refusalQuestion(error: unknown, retry: (more: Answer) => void): Question | null {
  const children = childrenOpenRefusal(error)
  if (children) {
    return {
      kind: 'children',
      refusal: children,
      answer: () => retry({ finish_children: 'wontfix' }),
    }
  }
  const nowTasks = wipRefusal(error)
  if (nowTasks) return { kind: 'swap', nowTasks, answer: (swap) => retry(swap) }
  const runs = queuedRunsRefusal(error)
  if (runs) {
    return {
      kind: 'runs',
      runs,
      act: moveAct(runs),
      answer: () => retry({ runs_answered: runs.map((r) => r.id) }),
    }
  }
  return null
}

/** Whether `error` is a refusal the page asks about, and so no error to show. */
export function isAskedRefusal(error: unknown): boolean {
  return refusalQuestion(error, () => {}) !== null
}
