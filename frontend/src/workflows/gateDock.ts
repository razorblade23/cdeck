/** What the pinned dock of a Run At a Gate shows, and what its Answer sends. */
import type { components } from '../api/schema'

/** What cdeck itself shows at a Gate that a Delegate step names, besides the Gate's message. */
export type DelegationSource = {
  workflow_name: string
  items: { title: string; body: string }[]
  problem: string | null
}

export type DelegationView = {
  /** Said whatever the Gate's message says: your Answer begins these Runs. */
  heading: string
  items: { title: string; body: string }[]
  problem: string | null
}

/** What is pinned at the bottom of the Run page of a Run At a Gate. */
export type GateDock = {
  stepKey: string
  message: string
  answers: string[]
  /** What each Answer will do, as the server says; null where it says nothing of one. */
  effects: { answer: string; effect: string | null }[]
  /** The Track, the Workflow and its Gate count, where the server says. */
  about: { track: string | null; workflow: string; gateCount: number } | null
  delegations: DelegationView[]
  /** Set at the Gate cdeck adds to a Track change that needs your go. */
  trackChange: TrackChangeView | null
  /** What an Agent resolved at the Gate cdeck adds after a Combine step; null at any other. */
  resolutions: components['schemas']['ResolutionsRead'] | null
}

/** What the Gate for a Track change is told. The reason is text from an Agent. */
export type TrackChangeSource = {
  from_track: string | null
  to_track: string
  reason: string
  workflow_name: string | null
}

export type TrackChangeView = {
  change: string
  /** The Agent's reason: untrusted text, shown as such. */
  reason: string
  workflow: string
}

export function trackChangeView(source: TrackChangeSource): TrackChangeView {
  return {
    change: `${source.from_track ?? 'untriaged'} → ${source.to_track}`,
    reason: source.reason,
    workflow: source.workflow_name ?? 'none: no Workflow can run for it',
  }
}

/** The Gate a Run waits at, to ask, or null for a Run that is not At a Gate. */
export function gateDock(run: {
  state: string
  gate: {
    step_key: string
    message: string
    answers: string[]
    effects?: { answer: string; effect: string | null }[]
    track?: string | null
    workflow_name?: string
    workflow_gate_count?: number
    delegations?: DelegationSource[]
    track_change?: TrackChangeSource | null
    resolutions?: components['schemas']['ResolutionsRead'] | null
  } | null
}): GateDock | null {
  if (run.state !== 'at_gate' || !run.gate) return null
  return {
    stepKey: run.gate.step_key,
    message: run.gate.message,
    answers: run.gate.answers,
    effects: run.gate.effects ?? [],
    about:
      run.gate.workflow_name === undefined
        ? null
        : {
            track: run.gate.track ?? null,
            workflow: run.gate.workflow_name,
            gateCount: run.gate.workflow_gate_count ?? 0,
          },
    trackChange: run.gate.track_change ? trackChangeView(run.gate.track_change) : null,
    resolutions: run.gate.resolutions ?? null,
    delegations: (run.gate.delegations ?? []).map((d) => ({
      heading:
        `Your Answer begins a Child Run of ${d.workflow_name} on each of the ` +
        `${d.items.length} Child Tasks below, which cdeck makes as follows.`,
      items: d.items,
      problem: d.problem,
    })),
  }
}

/**
 * What an Answer sends: the answer picked from those the Gate offers, and the note trimmed, or
 * null if left empty. Or what is wrong, in words.
 */
export function answerToSend(
  picked: string | null,
  note: string,
  offered: string[],
): { answer: string; note: string | null; error?: undefined } | { error: string } {
  if (picked === null || !offered.includes(picked)) return { error: 'Pick one of the answers.' }
  return { answer: picked, note: note.trim() || null }
}
