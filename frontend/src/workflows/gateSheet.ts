/**
 * What a Gate shows, evidence first: what the Run wants, what each Answer will do, the evidence
 * (folded by default), then the Answers, which the page pins at the bottom with the note.
 */
import type { components } from '../api/schema'
import type { RunStep } from './api'
import { combineLine } from './stepLines.ts'
import type { GateDock } from './gateDock.ts'

type ResolutionsRead = components['schemas']['ResolutionsRead']
type Difference = components['schemas']['DifferenceRead']

/** One fold of evidence: lines of text, and the items of a list where there is one. */
export type GateFold = {
  title: string
  lines: string[]
  items?: { title: string; body: string }[]
  /** Why a list can't be written, where it can't. */
  problem?: string | null
  /** Whether it shows open; the evidence is folded unless it is all there is to read. */
  open: boolean
  /** Whether it offers the link to the Project's Tracks. */
  trackPicks?: boolean
}

export type DiffLine = { kind: 'added' | 'removed' | 'hunk' | 'context'; text: string }

/** How a file differs from one side of the Conflict, or from how git merged it. */
export type DifferenceView = {
  /** Compared with what, with the lines added and removed where all of them are here. */
  heading: string
  /** What the lines alone don't say, such as that the file was deleted; null where nothing. */
  note: string | null
  /** None where there is nothing to open. */
  lines: DiffLine[]
  /** That it was cut, and by how much; null for a whole one. */
  cut: string | null
}

export type ResolutionView = {
  key: string
  heading: string
  sides: { label: string; branch: string; children: string[] }[]
  files: { path: string; reason: string; differences: DifferenceView[] }[]
  /** The files that were in no Conflict and that the Agent changed all the same. */
  otherFiles: { path: string; difference: DifferenceView }[]
  /** Of a Merge step, how the Resolution was tested; null where the step's result doesn't say. */
  tested: string | null
}

export type ResolutionsView = {
  /** What the Gate asks, in place of its message, which holds the reasons as plain text. */
  wants: string
  /** That the branch is not where cdeck left it, or that this can't be told; else null. */
  moved: string | null
  resolutions: ResolutionView[]
}

/** The parts of the sheet, in the order they are shown. */
export type GateSheet = {
  wants: string
  /** Whether `wants` is the Gate's own message, to render, not a text cdeck wrote in its place. */
  wantsIsMessage: boolean
  /** The Conflicts an Agent resolved, at the Gate cdeck adds after the Combine step; else null. */
  conflicts: ResolutionsView | null
  /** The suggestion of Triage's, at the Gate cdeck adds for it; else null. */
  suggestion: GateDock['suggestion']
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
      {
        title: 'The Assessment',
        lines: [`Before: ${dock.trackChange.before}`, `After: ${dock.trackChange.after}`],
        // What changed is what you judge the move on.
        open: true,
      },
      { title: 'The rule that matched', lines: [dock.trackChange.rule], open: false },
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
  const conflicts = dock.resolutions ? conflictsView(dock.resolutions, true) : null
  // What cdeck asks in place of the Gate's message, at the Gates it adds itself.
  const ownWords =
    dock.suggestion?.question ??
    conflicts?.wants ??
    (dock.trackChange ? `Change the Track: ${dock.trackChange.change}?` : null)
  return {
    wants: ownWords ?? dock.message,
    wantsIsMessage: ownWords === null,
    conflicts,
    suggestion: dock.suggestion,
    // An Answer with a button of other words is named by those.
    effects: dock.effects.flatMap(({ answer, effect }) =>
      effect ? [{ answer: dock.suggestion?.labels[answer] ?? answer, effect }] : [],
    ),
    evidence,
    answers: dock.answers,
  }
}

const short = (commit: string) => commit.slice(0, 8)

const count = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`

function diffLine(text: string): DiffLine {
  const kinds = { '+': 'added', '-': 'removed', ' ': 'context' } as const
  // Whatever else git writes: where a hunk is, a changed file mode, a missing last line end.
  return { kind: kinds[text[0] as keyof typeof kinds] ?? 'hunk', text }
}

/** `than` says what it is compared with, and `notes` what each change but the plain one means. */
function differenceView(
  difference: Difference,
  than: string,
  notes: { added: string; deleted: string; same: string; absent: string },
): DifferenceView {
  const { change, binary, text, lines_left_out: leftOut } = difference
  const lines = text === '' ? [] : text.split('\n').map(diffLine)
  const of = (kind: DiffLine['kind']) => lines.filter((line) => line.kind === kind).length
  const said = [
    ...(change === 'changed' ? [] : [notes[change]]),
    ...(binary ? ['It is a binary file, so there are no lines to show.'] : []),
  ]
  return {
    heading:
      lines.length === 0 || leftOut > 0 ? than : `${than}: +${of('added')} −${of('removed')}`,
    note: said.join(' ') || null,
    lines,
    cut: leftOut > 0 ? `Too long to show whole: ${count(leftOut, 'line')} left out here.` : null,
  }
}

const against = (difference: Difference, branch: string) =>
  differenceView(difference, `Compared with ${branch}`, {
    added: `${branch} doesn’t have this file.`,
    deleted: 'The Agent’s result doesn’t have this file.',
    same: `The same as on ${branch}.`,
    absent: `Neither ${branch} nor the Agent’s result has this file.`,
  })

const byTheAgent = (difference: Difference) =>
  differenceView(difference, 'What the Agent changed', {
    added: 'The Agent added this file.',
    deleted: 'The Agent deleted this file.',
    same: 'Nothing differs.',
    absent: 'Nothing differs.',
  })

function movedText(
  found: ResolutionsRead,
  branch: string,
  waiting: boolean,
): string | null {
  const { left_at: leftAt, tip, moved } = found
  if (!waiting) {
    if (!moved) return null
    return tip === null
      ? `${branch} was gone when this Gate ended.`
      : `${branch} had moved when this Gate ended: cdeck left it at ${short(leftAt)}, and it was at ${short(tip)}.`
  }
  if (moved === null) return `cdeck can’t tell whether ${branch} has moved since it left it.`
  if (!moved) return null
  if (tip === null) return `${branch} is gone, so go will be refused.`
  return (
    `${branch} has moved since cdeck left it at ${short(leftAt)}: it is at ${short(tip)} now. ` +
    'go takes the branch as it is, which the differences below don’t show.'
  )
}

type ResolvedSource = Pick<RunStep, 'state' | 'resolutions'> &
  Partial<Pick<RunStep, 'type' | 'output'>>

/** What the Step shows of the Conflicts an Agent resolved; null for any Step that has none. */
export function resolutionsView(step: ResolvedSource | undefined): ResolutionsView | null {
  const found = step?.resolutions
  if (!step || !found) return null
  return conflictsView(found, step.state === 'waiting', (commit) => testedLine(step, commit))
}

/**
 * A Merge step, and the step that resolves a Conflict when you ask, test a Resolution (ADR-0068),
 * and say in their result how it did.
 */
function testedLine({ type, state, output }: ResolvedSource, commit: string): string | null {
  const resolved = type === 'merge' || type === 'resolve' ? output?.resolved : null
  if (!Array.isArray(resolved)) return null
  const entry: { tested?: string | null } | undefined = resolved.find(
    (one: { merge_commit?: string }) => one.merge_commit === commit,
  )
  if (!entry) return null
  if (entry.tested === 'verify') return 'Tested: the Verify commands passed on it.'
  if (entry.tested === 'checks') return 'Tested: a GitHub check passed on it.'
  return state === 'running'
    ? 'Not tested yet.'
    : 'Not tested: neither the Verify commands nor a GitHub check passed on it.'
}

function conflictsView(
  found: ResolutionsRead,
  waiting: boolean,
  tested: (commit: string) => string | null = () => null,
): ResolutionsView | null {
  if (found.resolutions.length === 0) return null
  const branch = found.resolutions[0].onto.branch
  return {
    wants:
      `Keep how an Agent resolved ${count(found.resolutions.length, 'Conflict')} on ${branch}? ` +
      'Review the code as you would a stranger’s Pull request. To correct it, open a Session on ' +
      'this Task, commit there, end the Session, then answer go.',
    moved: movedText(found, branch, waiting),
    resolutions: found.resolutions.map((resolution) => ({
      key: resolution.merge_commit,
      heading: `Commit ${short(resolution.merge_commit)}`,
      sides: [
        { label: 'Merged', ...resolution.merged },
        { label: 'onto', ...resolution.onto },
      ].map((side) => ({ ...side, children: side.children.map(combineLine) })),
      files: resolution.files.map((file) => ({
        path: file.path,
        reason: file.reason,
        differences: [
          against(file.against_merged, resolution.merged.branch),
          against(file.against_onto, resolution.onto.branch),
        ],
      })),
      otherFiles: resolution.other_files.map((difference) => ({
        path: difference.path,
        difference: byTheAgent(difference),
      })),
      tested: tested(resolution.merge_commit),
    })),
  }
}

/**
 * What the Step's place in the timeline shows: all but a Gate that waits, which the sheet has.
 */
export const resolutionsAfterGate = (step: ResolvedSource): ResolutionsView | null =>
  step.state === 'waiting' ? null : resolutionsView(step)
