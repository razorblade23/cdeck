/** The findings a Gate lists, and what you mark on each (ADR-0075). */
import type { components } from '../api/schema'

export type GateFindings = components['schemas']['GateFindingsRead']
type State = 'rejected' | 'deferred'
/** What you marked, by the finding's `key`. */
export type Marks = Partial<Record<string, State>>

/** The two marks of a finding, as their buttons read. */
export const MARKS: { state: State; label: string }[] = [
  { state: 'rejected', label: 'Wrong' },
  { state: 'deferred', label: 'Defer' },
]

export type GateFindingItem = {
  key: string
  number: number
  title: string
  /** The step that found it, and where. */
  facts: string
  problem: string
  /** Its trigger, path and outcome, each where it has one. */
  wrong: string[]
  mark: State | null
}

export type GateFindingsView = {
  items: GateFindingItem[]
  /** What your Answer does to what you leave unmarked; null where nothing is listed. */
  hint: string | null
}

type Listed = GateFindings['listed'][number]

const keyOf = (finding: Listed) => `${finding.step_key}#${finding.number}`

const DOES: Record<State, string> = { rejected: 'rejects it', deferred: 'defers it' }

const joined = (words: string[]) =>
  words.length > 1 ? `${words.slice(0, -1).join(', ')} and ${words.at(-1)}` : words.join('')

function hint(answers: GateFindings['answers']): string {
  const counts = answers.flatMap((a) => (a.state ? [`${a.answer} ${DOES[a.state]}`] : []))
  const not = answers.filter((a) => !a.state).map((a) => a.answer)
  const unmarked = `Your Answer counts for each finding you don’t mark: ${joined(counts)}.`
  if (not.length === 0) return unmarked
  return `${unmarked} With ${joined(not)}, marks don’t count and the findings stay open.`
}

export function gateFindingsView(findings: GateFindings, marks: Marks): GateFindingsView {
  const items = findings.listed.map((finding) => ({
    key: keyOf(finding),
    number: finding.number,
    title: finding.title,
    facts: [finding.step_key, finding.where].filter(Boolean).join(' · '),
    problem: finding.problem,
    wrong: (
      [
        ['Trigger', finding.trigger],
        ['Path', finding.path],
        ['Outcome', finding.outcome],
      ] as const
    ).flatMap(([label, said]) => (said.trim() ? [`${label}: ${said}`] : [])),
    mark: marks[keyOf(finding)] ?? null,
  }))
  return { items, hint: items.length > 0 ? hint(findings.answers) : null }
}

/** The marks after a press: pressing the mark a finding has takes it off. */
export function pressed(marks: Marks, key: string, state: State): Marks {
  return { ...marks, [key]: marks[key] === state ? undefined : state }
}

/** The marks as an Answer sends them: those of the findings the Gate lists. */
export function marksToSend(findings: GateFindings | null, marks: Marks) {
  return (findings?.listed ?? []).flatMap((finding) => {
    const state = marks[keyOf(finding)]
    return state ? [{ step_key: finding.step_key, number: finding.number, state }] : []
  })
}
