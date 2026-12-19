/** The words for a Run's state, which the backend decides (`RunState` in workflows/models.py). */
import type { components } from '../api/schema'

export type RunState = components['schemas']['RunRead']['state']

// A Run state missing here, or one the backend does not have, is a type error.
const STATE_LABEL: Record<RunState, string> = {
  queued: 'Queued',
  running: 'Running',
  at_gate: 'At a Gate',
  at_join: 'At a Join',
  asking: 'Asking',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
}

/** Mirrors `UNFINISHED_RUN_STATES` in `backend/src/cdeck/workflows/models.py`. */
const UNFINISHED_RUN_STATES: RunState[] = ['queued', 'running', 'at_gate', 'at_join', 'asking']

/** A Run's state as the glossary names it. Other routers still send the state as a plain string. */
export const runStateLabel = (state: string) =>
  (STATE_LABEL as Record<string, string>)[state] ?? state

/**
 * What the Card, the header's list and the Runs tab call a Run's state: an Asking Run "Has
 * questions", which says what it needs of you, and any other as the glossary names it.
 */
export const runListLabel = (state: string) =>
  state === 'asking' ? 'Has questions' : runStateLabel(state)

/** Whether a Run is Queued, Running, At a Gate, At a Join or Asking, which is what can be Cancelled. */
export const isUnfinished = (state: string) =>
  (UNFINISHED_RUN_STATES as string[]).includes(state)
