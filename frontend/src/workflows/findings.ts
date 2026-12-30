import type { components } from '../api/schema'
import { findingTaskLink, type FindingTaskLink } from './findingTask.ts'

export type StepFindings = components['schemas']['StepFindingsRead']
export type Finding = components['schemas']['RunFindingRead']

/** One finding as its row on the Run page says it. */
export type FindingRow = {
  number: number
  title: string
  /** Its grade where it has one worth saying, its state, and where it is. */
  facts: string[]
  problem: string
  /** Why it was rejected or deferred; null for any other. */
  reason: string | null
  task: FindingTaskLink | null
}

/** The findings of one step, in the order they are shown. */
export type StepFindingsView = {
  key: string
  pass: string | null
  open: FindingRow[]
  deferred: FindingRow[]
  /** The rejected ones, then the fixed ones: folded, under `settledLabel`. */
  settled: FindingRow[]
  settledLabel: string | null
  /** Said in place of the rows of a list that holds nothing. */
  empty: string | null
}

export type FindingsSection = {
  /** How many are open, over all steps. */
  open: number
  empty: string | null
  steps: StepFindingsView[]
}

const GRADES: Record<Finding['grade'], string | null> = {
  blocking: 'Blocking',
  tidy_up: 'Tidy-up',
  other: null,
}

const STATES: Record<Finding['state'], string> = {
  open: 'Open',
  deferred: 'Deferred',
  rejected: 'Rejected',
  fixed: 'Fixed',
}

function row(finding: Finding): FindingRow {
  const explained = finding.state === 'rejected' || finding.state === 'deferred'
  return {
    number: finding.number,
    title: finding.title,
    facts: [
      GRADES[finding.grade],
      finding.not_fixed ? 'Not fixed' : STATES[finding.state],
      finding.overruled ? 'Overruled by you' : null,
      finding.where,
    ].filter(
      (fact): fact is string => !!fact,
    ),
    problem: finding.problem,
    reason: explained ? finding.reason : null,
    task: findingTaskLink(finding),
  }
}

function stepView(list: StepFindings): StepFindingsView {
  const inState = (state: Finding['state']) =>
    list.findings.filter((finding) => finding.state === state).map(row)
  const rejected = inState('rejected')
  const fixed = inState('fixed')
  const counts = [
    rejected.length > 0 && `${rejected.length} rejected`,
    fixed.length > 0 && `${fixed.length} fixed`,
  ].filter(Boolean)
  return {
    key: list.step_key,
    pass: list.pass_number === null ? null : `Pass ${list.pass_number}`,
    open: inState('open'),
    deferred: inState('deferred'),
    settled: [...rejected, ...fixed],
    settledLabel: counts.join(', ') || null,
    empty: list.findings.length === 0 ? 'No findings.' : null,
  }
}

/**
 * The section **Findings** of the Run page: each step's latest list on its own, never merged. Null
 * for a Run whose Workflow has no step with `findings`, which shows no section.
 */
export function findingsSection(found: StepFindings[] | null | undefined): FindingsSection | null {
  if (!found) return null
  const steps = found.map(stepView)
  return {
    open: steps.reduce((sum, step) => sum + step.open.length, 0),
    empty: steps.length === 0 ? 'No findings yet.' : null,
    steps,
  }
}
