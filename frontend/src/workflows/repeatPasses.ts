/** A Repeat step's Steps on the Run page, grouped by Pass (ADR-0063). */
// The `.ts` extension lets node's test runner load this file.
import { outlineRows, type OutlineSource } from './stepLines.ts'

type PassSource = {
  key: string
  type?: string
  state: string
  pass_number?: number | null
  skip_reason?: string | null
  max_passes?: number | null
  replaced?: boolean
}

/** A Step of the Pass the Run has recorded (`index` into the Run's Steps), or one it has not. */
export type PassEntry =
  | { kind: 'step'; index: number }
  | { kind: 'to-come'; key: string; type: string; label: 'to come' | 'not reached' }

/** One Pass: its heading, whether it is shown open, and its Steps in order. */
export type PassGroup = { number: number; heading: string; open: boolean; entries: PassEntry[] }

/** The outline of the Step with this key, wherever it stands in the Workflow. */
function findOutline(outline: OutlineSource[], key: string): OutlineSource | null {
  for (const step of outline) {
    if (step.key === key) return step
    for (const branch of step.branches) {
      const found = findOutline(branch.steps, key)
      if (found) return found
    }
  }
  return null
}

/**
 * The Passes of the Repeat step at `repeatIndex`, oldest first, the latest open. A Pass holds the
 * Steps recorded in it; a Step that came to be Skipped without a reason (one a Condition passed
 * by) is left out, and one an early `until` match Skipped is shown with its reason. What the latest
 * Pass has not reached is listed after them as to come, or as not reached once the Run has ended.
 */
export function passGroups(
  steps: PassSource[],
  repeatIndex: number,
  outline: OutlineSource[],
): PassGroup[] {
  const repeat = steps[repeatIndex]
  const body = findOutline(outline, repeat.key)?.branches[0]?.steps ?? []
  const bodyRows = outlineRows(body).filter((row) => row.branch === undefined)
  const keys = new Set(bodyRows.map((row) => row.key))
  const inBody = steps
    .map((step, index) => ({ step, index }))
    .filter(({ step }) => step.pass_number != null && keys.has(step.key))
    // A Repeat that a Retry ran again has Passes of its own.
    .filter(({ step }) => !!step.replaced === !!repeat.replaced)
  const numbers = [...new Set(inBody.map(({ step }) => step.pass_number as number))].sort(
    (a, b) => a - b,
  )
  const latest = numbers.at(-1)
  const max = repeat.max_passes
  return numbers.map((number) => {
    const recorded = inBody.filter(({ step }) => step.pass_number === number)
    const entries: PassEntry[] = recorded
      .filter(({ step }) => step.state !== 'skipped' || !!step.skip_reason)
      .map(({ index }) => ({ kind: 'step', index }))
    if (number === latest) {
      const reached = new Set(recorded.map(({ step }) => step.key))
      const label = repeat.state === 'running' || repeat.state === 'waiting' ? 'to come' : 'not reached'
      for (const row of bodyRows) {
        if (!reached.has(row.key)) entries.push({ kind: 'to-come', key: row.key, type: row.type, label })
      }
    }
    return {
      number,
      heading: max == null ? `Pass ${number}` : `Pass ${number} of ${max}`,
      open: number === latest,
      entries,
    }
  })
}


type DockSource = PassSource & { type?: string }

/**
 * Which Pass a Gate or Asking Step the Run waits at is in, as "Pass n of max", so that one asked
 * again in a later Pass is not taken for the Pass before; null for a Step outside a Repeat.
 */
export function waitingPass(steps: DockSource[], stepKey: string): string | null {
  const waiting = steps.findLast((s) => s.key === stepKey && s.pass_number != null)
  if (!waiting) return null
  const repeat = steps.findLast((s) => s.type === 'repeat' && s.max_passes != null)
  return repeat?.max_passes == null
    ? `Pass ${waiting.pass_number}`
    : `Pass ${waiting.pass_number} of ${repeat.max_passes}`
}
