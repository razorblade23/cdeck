/**
 * What a Gate shows, evidence first: what the Run wants, what each Answer will do, the evidence
 * (folded by default), then the Answers, which the page pins at the bottom with the note.
 */
import type { GateDock } from './runView.ts'

/** One fold of evidence: lines of text, and the items of a list where there is one. */
export type GateFold = {
  title: string
  lines: string[]
  items?: { title: string; body: string }[]
  /** Why a list can't be written, where it can't. */
  problem?: string | null
  /** Whether it shows open; the evidence is folded unless it is all there is to read. */
  open: boolean
  /** Whether it offers the link to the Project's Track picks. */
  trackPicks?: boolean
}

/** The parts of the sheet, in the order they are shown. */
export type GateSheet = {
  wants: string
  effects: { answer: string; effect: string }[]
  evidence: GateFold[]
  answers: string[]
}

const gates = (count: number) => `${count} ${count === 1 ? 'Gate' : 'Gates'}`

export function gateSheet(dock: GateDock): GateSheet {
  const evidence: GateFold[] = []
  if (dock.about) {
    evidence.push({
      title: 'The Run',
      lines: [
        `Track: ${dock.about.track ?? 'untriaged'}`,
        `Workflow: ${dock.about.workflow}, ${gates(dock.about.gateCount)}`,
      ],
      open: false,
      trackPicks: true,
    })
  }
  if (dock.trackChange) {
    evidence.push(
      { title: 'Reason, from the Agent', lines: [dock.trackChange.reason], open: false },
      { title: 'Workflow that would run', lines: [dock.trackChange.workflow], open: false },
    )
  }
  for (const delegation of dock.delegations) {
    evidence.push({
      title: 'Child Tasks to create',
      lines: delegation.items.map((item) => item.title),
      items: delegation.items,
      problem: delegation.problem,
      open: false,
    })
  }
  return {
    wants: dock.trackChange ? `Change the Track: ${dock.trackChange.change}?` : dock.message,
    effects: dock.effects.flatMap(({ answer, effect }) => (effect ? [{ answer, effect }] : [])),
    evidence,
    answers: dock.answers,
  }
}
